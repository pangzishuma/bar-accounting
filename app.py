from flask import Flask, render_template, request, redirect, url_for, jsonify, flash
from datetime import date, datetime, timedelta
import os

from models import db, BankAccount, Category, Supplier, Transaction, Customer, Receivable, Repayment, JournalEntry
import accounting

app = Flask(__name__)
app.config['SECRET_KEY'] = 'bar-accounting-secret-key-2026'
# 数据库配置：生产使用 DATABASE_URL，本地使用 SQLite
if 'DATABASE_URL' in os.environ:
    app.config['SQLALCHEMY_DATABASE_URI'] = os.environ['DATABASE_URL'].replace('postgres://', 'postgresql://', 1)
else:
    app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(os.path.dirname(__file__), 'bar_accounting.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db.init_app(app)

# 自动建表（Gunicorn 生产环境也需要）
with app.app_context():
    db.create_all()


# ─── Helpers ────────────────────────────────────────────────────────────────

def update_account_balance(account_id):
    """Recalculate account balance using the double-entry Ledger."""
    account = BankAccount.query.get(account_id)
    if not account:
        return
    code = f"{accounting.ACCOUNT_CODE_PREFIX['bank']}_{account.id}"
    rows = JournalEntry.query.with_entities(
        JournalEntry.account_code,
        JournalEntry.dr_amount,
        JournalEntry.cr_amount,
    ).all()
    ledger = accounting.Ledger([
        {"account_code": r.account_code, "dr_amount": r.dr_amount,
         "cr_amount": r.cr_amount, "account_type": "ASSET"}
        for r in rows
    ])
    account.balance = round(ledger.get_balance(code), 2)
    db.session.commit()


def seed_default_data():
    """Seed default categories and accounts if empty."""
    if Category.query.count() == 0:
        default_income = ['美团到账', '大众点评', '微信转账', '现金收款']
        default_expense = ['小吃/食材', '酒水进货', '水电燃气', '房租', '人工', '营销推广', '杂项']
        for i, name in enumerate(default_income):
            db.session.add(Category(name=name, trans_type='income', sort_order=i))
        for i, name in enumerate(default_expense):
            db.session.add(Category(name=name, trans_type='expense', sort_order=i))
        db.session.commit()

    if BankAccount.query.count() == 0:
        db.session.add(BankAccount(name='备用金现金', account_type='cash', balance=0.0))
        db.session.add(BankAccount(name='微信零钱', account_type='mobile', balance=0.0))
        db.session.add(BankAccount(name='建设银行', bank_name='建设银行', card_no='8888', account_type='bank', balance=0.0))
        db.session.commit()


# ─── Routes ─────────────────────────────────────────────────────────────────

@app.route('/')
def dashboard():
    today = date.today()
    today_income = db.session.query(db.func.coalesce(db.func.sum(Transaction.amount), 0))\
        .filter(Transaction.date == today, Transaction.trans_type == 'income').scalar()
    today_expense = db.session.query(db.func.coalesce(db.func.sum(Transaction.amount), 0))\
        .filter(Transaction.date == today, Transaction.trans_type == 'expense').scalar()
    
    # Income by category today
    income_by_cat = db.session.query(
        Category.name, db.func.coalesce(db.func.sum(Transaction.amount), 0)
    ).join(Transaction, Transaction.category_id == Category.id)\
     .filter(Transaction.date == today, Transaction.trans_type == 'income')\
     .group_by(Category.name).all()

    # Expense by category today
    expense_by_cat = db.session.query(
        Category.name, db.func.coalesce(db.func.sum(Transaction.amount), 0)
    ).join(Transaction, Transaction.category_id == Category.id)\
     .filter(Transaction.date == today, Transaction.trans_type == 'expense')\
     .group_by(Category.name).all()

    accounts = BankAccount.query.filter_by(is_active=True).all()
    
    # Pending receivables
    pending_receivables = Receivable.query.filter(Receivable.status.in_(['pending', 'partial'])).all()
    total_receivable = sum(r.remaining for r in pending_receivables)

    # Recent transactions for dashboard
    recent = Transaction.query.order_by(Transaction.created_at.desc()).limit(8).all()

    # Last 7 days trend
    dates_7 = [(date.today() - timedelta(days=i)) for i in range(6, -1, -1)]
    trend_income = []
    trend_expense = []
    for d in dates_7:
        inc = db.session.query(db.func.coalesce(db.func.sum(Transaction.amount), 0))\
            .filter(Transaction.date == d, Transaction.trans_type == 'income').scalar()
        exp = db.session.query(db.func.coalesce(db.func.sum(Transaction.amount), 0))\
            .filter(Transaction.date == d, Transaction.trans_type == 'expense').scalar()
        trend_income.append(float(inc))
        trend_expense.append(float(exp))

    return render_template('dashboard.html',
        today_income=today_income,
        today_expense=today_expense,
        net=today_income - today_expense,
        income_by_cat=income_by_cat,
        expense_by_cat=expense_by_cat,
        accounts=accounts,
        pending_receivables=pending_receivables,
        total_receivable=total_receivable,
        recent=recent,
        trend_labels=[d.strftime('%m/%d') for d in dates_7],
        trend_income=trend_income,
        trend_expense=trend_expense
    )


# ─── Transactions ───────────────────────────────────────────────────────────

@app.route('/transactions')
def transactions():
    page = request.args.get('page', 1, type=int)
    ttype = request.args.get('type', '')
    cat_id = request.args.get('category', 0, type=int)
    date_from = request.args.get('date_from', '')
    date_to = request.args.get('date_to', '')
    
    q = Transaction.query
    if ttype:
        q = q.filter(Transaction.trans_type == ttype)
    if cat_id:
        q = q.filter(Transaction.category_id == cat_id)
    if date_from:
        q = q.filter(Transaction.date >= date.fromisoformat(date_from))
    if date_to:
        q = q.filter(Transaction.date <= date.fromisoformat(date_to))
    
    q = q.order_by(Transaction.date.desc(), Transaction.created_at.desc())
    pagination = q.paginate(page=page, per_page=20, error_out=False)
    
    categories = Category.query.filter_by(is_active=True).order_by(Category.trans_type, Category.sort_order).all()
    
    return render_template('transactions.html',
        transactions=pagination.items,
        pagination=pagination,
        categories=categories,
        ttype=ttype, cat_id=cat_id, date_from=date_from, date_to=date_to
    )


@app.route('/transactions/new', methods=['GET', 'POST'])
def transaction_new():
    if request.method == 'POST':
        ttype = request.form['trans_type']
        try:
            trans_date = date.fromisoformat(request.form['date'])
        except (KeyError, ValueError):
            trans_date = date.today()
        
        cat_id = int(request.form['category_id'])
        amount = float(request.form['amount'])
        bank_acct_id = request.form.get('bank_account_id', type=int)
        supplier_id = request.form.get('supplier_id', type=int)
        customer_name = request.form.get('customer_name', '')
        description = request.form.get('description', '')

        if amount <= 0:
            flash('金额必须大于0', 'danger')
            return redirect(url_for('transaction_new'))

        t = Transaction(
            date=trans_date, trans_type=ttype, category_id=cat_id,
            amount=amount, bank_account_id=bank_acct_id,
            supplier_id=supplier_id, customer_name=customer_name,
            description=description
        )
        db.session.add(t)
        db.session.commit()

        sync_journal_for_transaction(t)
        if bank_acct_id:
            update_account_balance(bank_acct_id)

        # If it's a 挂账 type income, also create a receivable record
        cat = Category.query.get(cat_id)
        if ttype == 'income' and cat and '挂账' in cat.name:
            if customer_name:
                receivable = Receivable(
                    customer_name=customer_name,
                    amount=amount,
                    repaid_amount=0,
                    status='pending',
                    notes=description
                )
                db.session.add(receivable)
                db.session.commit()

        flash('记账成功！', 'success')
        return redirect(url_for('transactions'), code=303)

    categories = Category.query.filter_by(is_active=True).order_by(Category.trans_type, Category.sort_order).all()
    accounts = BankAccount.query.filter_by(is_active=True).all()
    suppliers = Supplier.query.order_by(Supplier.name).all()
    return render_template('transaction_form.html',
        categories=categories, accounts=accounts, suppliers=suppliers, transaction=None, today=date.today().isoformat()
    )


@app.route('/transactions/<int:id>/edit', methods=['GET', 'POST'])
def transaction_edit(id):
    t = Transaction.query.get_or_404(id)
    old_account_id = t.bank_account_id
    
    if request.method == 'POST':
        t.date = date.fromisoformat(request.form['date'])
        t.trans_type = request.form['trans_type']
        t.category_id = int(request.form['category_id'])
        t.amount = float(request.form['amount'])
        t.bank_account_id = request.form.get('bank_account_id', type=int)
        t.supplier_id = request.form.get('supplier_id', type=int)
        t.customer_name = request.form.get('customer_name', '')
        t.description = request.form.get('description', '')

        db.session.commit()

        sync_journal_for_transaction(t)
        if old_account_id:
            update_account_balance(old_account_id)
        if t.bank_account_id and t.bank_account_id != old_account_id:
            update_account_balance(t.bank_account_id)

        flash('修改成功！', 'success')
        return redirect(url_for('transactions'), code=303)

    categories = Category.query.filter_by(is_active=True).order_by(Category.trans_type, Category.sort_order).all()
    accounts = BankAccount.query.filter_by(is_active=True).all()
    suppliers = Supplier.query.order_by(Supplier.name).all()
    return render_template('transaction_form.html',
        categories=categories, accounts=accounts, suppliers=suppliers, transaction=t
    )


@app.route('/transactions/<int:id>/delete', methods=['POST'])
def transaction_delete(id):
    t = Transaction.query.get_or_404(id)
    acct_id = t.bank_account_id
    delete_journal_for_transaction(id)
    db.session.delete(t)
    db.session.commit()
    if acct_id:
        update_account_balance(acct_id)
    flash('已删除', 'success')
    return redirect(url_for('transactions'), code=303)


# ─── Bank Accounts ──────────────────────────────────────────────────────────

@app.route('/accounts')
def accounts():
    accounts = BankAccount.query.filter_by(is_active=True).order_by(BankAccount.account_type, BankAccount.name).all()
    return render_template('accounts.html', accounts=accounts)


@app.route('/accounts/new', methods=['POST'])
def account_new():
    name = request.form['name']
    bank_name = request.form.get('bank_name', '')
    card_no = request.form.get('card_no', '')
    acct_type = request.form.get('account_type', 'bank')
    balance = float(request.form.get('balance', 0))
    
    a = BankAccount(name=name, bank_name=bank_name, card_no=card_no,
                    account_type=acct_type, balance=balance)
    db.session.add(a)
    db.session.commit()
    flash('账户添加成功', 'success')
    return redirect(url_for('accounts'))


@app.route('/accounts/<int:id>/edit', methods=['POST'])
def account_edit(id):
    a = BankAccount.query.get_or_404(id)
    a.name = request.form['name']
    a.bank_name = request.form.get('bank_name', '')
    a.card_no = request.form.get('card_no', '')
    a.account_type = request.form.get('account_type', 'bank')
    db.session.commit()
    flash('账户已更新', 'success')
    return redirect(url_for('accounts'))


@app.route('/accounts/<int:id>/delete', methods=['POST'])
def account_delete(id):
    a = BankAccount.query.get_or_404(id)
    if a.transactions.count() > 0:
        flash('该账户下有交易记录，无法删除', 'danger')
        return redirect(url_for('accounts'))
    db.session.delete(a)
    db.session.commit()
    flash('账户已删除', 'success')
    return redirect(url_for('accounts'))


# ─── Categories ─────────────────────────────────────────────────────────────

@app.route('/categories')
def categories():
    income_cats = Category.query.filter_by(trans_type='income', is_active=True).order_by(Category.sort_order).all()
    expense_cats = Category.query.filter_by(trans_type='expense', is_active=True).order_by(Category.sort_order).all()
    return render_template('categories.html', income_cats=income_cats, expense_cats=expense_cats)


@app.route('/categories/new', methods=['POST'])
def category_new():
    name = request.form['name']
    trans_type = request.form['trans_type']
    c = Category(name=name, trans_type=trans_type)
    db.session.add(c)
    db.session.commit()
    flash('分类添加成功', 'success')
    return redirect(url_for('categories'))


@app.route('/categories/<int:id>/edit', methods=['POST'])
def category_edit(id):
    c = Category.query.get_or_404(id)
    c.name = request.form['name']
    db.session.commit()
    flash('分类已更新', 'success')
    return redirect(url_for('categories'))


@app.route('/categories/<int:id>/delete', methods=['POST'])
def category_delete(id):
    c = Category.query.get_or_404(id)
    if c.transactions.count() > 0:
        flash('该分类下有交易记录，不能删除。建议改为停用。', 'danger')
        return redirect(url_for('categories'))
    db.session.delete(c)
    db.session.commit()
    flash('分类已删除', 'success')
    return redirect(url_for('categories'))


# ─── Suppliers ──────────────────────────────────────────────────────────────

@app.route('/suppliers')
def suppliers():
    suppliers = Supplier.query.order_by(Supplier.name).all()
    return render_template('suppliers.html', suppliers=suppliers)


@app.route('/suppliers/new', methods=['POST'])
def supplier_new():
    s = Supplier(
        name=request.form['name'],
        category=request.form.get('category', ''),
        phone=request.form.get('phone', ''),
        contact_person=request.form.get('contact_person', ''),
        notes=request.form.get('notes', '')
    )
    db.session.add(s)
    db.session.commit()
    flash('供应商添加成功', 'success')
    return redirect(url_for('suppliers'))


@app.route('/suppliers/<int:id>/edit', methods=['POST'])
def supplier_edit(id):
    s = Supplier.query.get_or_404(id)
    s.name = request.form['name']
    s.category = request.form.get('category', '')
    s.phone = request.form.get('phone', '')
    s.contact_person = request.form.get('contact_person', '')
    s.notes = request.form.get('notes', '')
    db.session.commit()
    flash('供应商已更新', 'success')
    return redirect(url_for('suppliers'))


@app.route('/suppliers/<int:id>/delete', methods=['POST'])
def supplier_delete(id):
    s = Supplier.query.get_or_404(id)
    if s.transactions.count() > 0:
        flash('该供应商有关联交易，无法删除', 'danger')
        return redirect(url_for('suppliers'))
    db.session.delete(s)
    db.session.commit()
    flash('供应商已删除', 'success')
    return redirect(url_for('suppliers'))



# ─── Receivables ────────────────────────────────────────────────────────────

@app.route('/receivables')
def receivables():
    status_filter = request.args.get('status', '')
    q = Receivable.query
    if status_filter:
        q = q.filter(Receivable.status == status_filter)
    receivables = q.order_by(Receivable.created_at.desc()).all()
    total_pending = sum(r.remaining for r in Receivable.query.filter(Receivable.status.in_(['pending', 'partial'])).all())
    accounts = BankAccount.query.filter_by(is_active=True).all()
    return render_template('receivables.html', receivables=receivables,
        total_pending=total_pending, status_filter=status_filter,
        accounts=accounts, today=date.today().isoformat())
@app.route('/receivables/new', methods=['POST'])
def receivable_new():
    customer_name = request.form['customer_name']
    amount = float(request.form['amount'])
    notes = request.form.get('notes', '')
    due_date_str = request.form.get('due_date', '')

    r = Receivable(
        customer_name=customer_name,
        amount=amount,
        repaid_amount=0,
        status='pending',
        notes=notes,
        due_date=date.fromisoformat(due_date_str) if due_date_str else None
    )
    db.session.add(r)
    db.session.commit()
    flash('挂账记录已添加', 'success')
    return redirect(url_for('receivables'))


@app.route('/receivables/<int:id>/repay', methods=['POST'])
def receivable_repay(id):
    r = Receivable.query.get_or_404(id)
    repay_amount = float(request.form['amount'])
    bank_acct_id = request.form.get('bank_account_id', type=int)
    repay_date_str = request.form.get('date', '')

    if repay_amount <= 0 or repay_amount > r.remaining:
        flash('还款金额无效', 'danger')
        return redirect(url_for('receivables'))

    repay = Repayment(
        receivable_id=r.id,
        amount=repay_amount,
        bank_account_id=bank_acct_id,
        date=date.fromisoformat(repay_date_str) if repay_date_str else date.today()
    )
    db.session.add(repay)
    r.repaid_amount += repay_amount
    if r.repaid_amount >= r.amount:
        r.status = 'paid'
    else:
        r.status = 'partial'
    db.session.commit()

    sync_journal_for_repayment(repay)
    if bank_acct_id:
        update_account_balance(bank_acct_id)

    flash('还款登记成功', 'success')
    return redirect(url_for('receivables'))


@app.route('/receivables/<int:id>/delete', methods=['POST'])
def receivable_delete(id):
    r = Receivable.query.get_or_404(id)
    db.session.delete(r)
    db.session.commit()
    flash('已删除', 'success')
    return redirect(url_for('receivables'))




# ─── Transfers ────────────────────────────────────────────────────────────

@app.route('/transfer', methods=['GET', 'POST'])
def transfer():
    if request.method == 'POST':
        source_id = int(request.form['from_account_id'])
        dest_id = int(request.form['to_account_id'])
        amount = float(request.form['amount'])
        trans_date = date.fromisoformat(request.form['date']) if request.form.get('date') else date.today()
        description = request.form.get('description', '')

        if source_id == dest_id:
            flash('转出和转入账户不能相同', 'danger')
            return redirect(url_for('transfer'))
        if amount <= 0:
            flash('金额必须大于0', 'danger')
            return redirect(url_for('transfer'))

        source = BankAccount.query.get(source_id)
        dest = BankAccount.query.get(dest_id)
        if not source or not dest:
            flash('账户不存在', 'danger')
            return redirect(url_for('transfer'))

        t = Transaction(
            date=trans_date,
            trans_type='transfer',
            amount=amount,
            bank_account_id=source_id,
            to_account_id=dest_id,
            description=description
        )
        db.session.add(t)
        db.session.commit()

        sync_journal_for_transfer_txn(t, source, dest)
        update_account_balance(source_id)
        update_account_balance(dest_id)

        flash(f'成功从 {source.name} 转账 ¥{amount:.2f} 到 {dest.name}', 'success')
        return redirect(url_for('transactions'), code=303)

    accounts = BankAccount.query.filter_by(is_active=True).all()
    return render_template('transfer_form.html', accounts=accounts, today=date.today().isoformat())

# ─── Reports ────────────────────────────────────────────────────────────────

@app.route('/reports')
def reports():
    year = request.args.get('year', date.today().year, type=int)
    month = request.args.get('month', date.today().month, type=int)
    
    start_date = date(year, month, 1)
    if month == 12:
        end_date = date(year + 1, 1, 1)
    else:
        end_date = date(year, month + 1, 1)

    # Monthly income by category
    income_by_cat = db.session.query(
        Category.name, db.func.coalesce(db.func.sum(Transaction.amount), 0)
    ).join(Transaction, Transaction.category_id == Category.id)\
     .filter(Transaction.date >= start_date, Transaction.date < end_date,
             Transaction.trans_type == 'income')\
     .group_by(Category.name).order_by(db.func.sum(Transaction.amount).desc()).all()

    # Monthly expense by category
    expense_by_cat = db.session.query(
        Category.name, db.func.coalesce(db.func.sum(Transaction.amount), 0)
    ).join(Transaction, Transaction.category_id == Category.id)\
     .filter(Transaction.date >= start_date, Transaction.date < end_date,
             Transaction.trans_type == 'expense')\
     .group_by(Category.name).order_by(db.func.sum(Transaction.amount).desc()).all()

    total_income = sum(v for _, v in income_by_cat)
    total_expense = sum(v for _, v in expense_by_cat)

    # Daily breakdown for the month
    days_in_month = (end_date - start_date).days
    daily_data = []
    for i in range(days_in_month):
        d = start_date + timedelta(days=i)
        inc = db.session.query(db.func.coalesce(db.func.sum(Transaction.amount), 0))\
            .filter(Transaction.date == d, Transaction.trans_type == 'income').scalar()
        exp = db.session.query(db.func.coalesce(db.func.sum(Transaction.amount), 0))\
            .filter(Transaction.date == d, Transaction.trans_type == 'expense').scalar()
        daily_data.append({'date': d.strftime('%m/%d'), 'income': float(inc), 'expense': float(exp)})

    accounts = BankAccount.query.filter_by(is_active=True).all()

    return render_template('reports.html',
        year=year, month=month,
        income_by_cat=income_by_cat, expense_by_cat=expense_by_cat,
        total_income=total_income, total_expense=total_expense,
        net=total_income - total_expense,
        daily_data=daily_data,
        accounts=accounts
    )


# ─── API (for dynamic updates) ─────────────────────────────────────────────

@app.route('/api/dashboard/summary')
def api_dashboard_summary():
    today = date.today()
    today_income = db.session.query(db.func.coalesce(db.func.sum(Transaction.amount), 0))\
        .filter(Transaction.date == today, Transaction.trans_type == 'income').scalar()
    today_expense = db.session.query(db.func.coalesce(db.func.sum(Transaction.amount), 0))\
        .filter(Transaction.date == today, Transaction.trans_type == 'expense').scalar()
    accounts = BankAccount.query.filter_by(is_active=True).all()
    total_cash = sum(a.balance for a in accounts if a.account_type in ('cash', 'mobile'))
    total_bank = sum(a.balance for a in accounts if a.account_type == 'bank')
    pending = sum(r.remaining for r in Receivable.query.filter(Receivable.status.in_(['pending', 'partial'])).all())
    return jsonify({
        'today_income': float(today_income),
        'today_expense': float(today_expense),
        'net': float(today_income - today_expense),
        'total_cash': total_cash,
        'total_bank': total_bank,
        'pending_receivable': pending
    })


@app.route('/api/accounts')
def api_accounts():
    accounts = BankAccount.query.filter_by(is_active=True).all()
    return jsonify([a.to_dict() for a in accounts])


@app.route('/sw.js')
def service_worker():
    import os
    sw_path = os.path.join(app.static_folder, 'sw.js')
    with open(sw_path, 'r') as f:
        return f.read(), 200, {'Content-Type': 'application/javascript', 'Service-Worker-Allowed': '/'}



# ─── API V1 (for Mini Program) ─────────────────────────────────────────────────
# JSON responses for WeChat Mini Program frontend

# After request handler for CORS
@app.after_request
def add_cors_headers(response):
    response.headers['Access-Control-Allow-Origin'] = '*'
    response.headers['Access-Control-Allow-Headers'] = 'Content-Type,Authorization'
    response.headers['Access-Control-Allow-Methods'] = 'GET,POST,PUT,DELETE,OPTIONS'
    return response


def json_error(msg, code=400):
    return jsonify({'error': msg}), code


# ─── Dashboard ────────────────────────────────────────────────────────────────

@app.route('/api/dashboard')
def api_dashboard():
    today = date.today()
    today_income = db.session.query(db.func.coalesce(db.func.sum(Transaction.amount), 0))\
        .filter(Transaction.date == today, Transaction.trans_type == 'income').scalar()
    today_expense = db.session.query(db.func.coalesce(db.func.sum(Transaction.amount), 0))\
        .filter(Transaction.date == today, Transaction.trans_type == 'expense').scalar()

    income_by_cat = db.session.query(
        Category.name, db.func.coalesce(db.func.sum(Transaction.amount), 0)
    ).join(Transaction, Transaction.category_id == Category.id)\
     .filter(Transaction.date == today, Transaction.trans_type == 'income')\
     .group_by(Category.name).all()

    expense_by_cat = db.session.query(
        Category.name, db.func.coalesce(db.func.sum(Transaction.amount), 0)
    ).join(Transaction, Transaction.category_id == Category.id)\
     .filter(Transaction.date == today, Transaction.trans_type == 'expense')\
     .group_by(Category.name).all()

    accounts = BankAccount.query.filter_by(is_active=True).all()
    pending = Receivable.query.filter(Receivable.status.in_(['pending', 'partial'])).all()
    total_receivable = sum(r.remaining for r in pending)

    dates_7 = [(date.today() - timedelta(days=i)) for i in range(6, -1, -1)]
    trend = []
    for d in dates_7:
        inc = db.session.query(db.func.coalesce(db.func.sum(Transaction.amount), 0))\
            .filter(Transaction.date == d, Transaction.trans_type == 'income').scalar()
        exp = db.session.query(db.func.coalesce(db.func.sum(Transaction.amount), 0))\
            .filter(Transaction.date == d, Transaction.trans_type == 'expense').scalar()
        trend.append({'date': d.isoformat(), 'income': float(inc), 'expense': float(exp)})

    recent = Transaction.query.order_by(Transaction.created_at.desc()).limit(10).all()

    return jsonify({
        'today_income': float(today_income),
        'today_expense': float(today_expense),
        'net': float(today_income - today_expense),
        'total_receivable': float(total_receivable),
        'income_by_category': [{'name': n, 'amount': float(a)} for n, a in income_by_cat],
        'expense_by_category': [{'name': n, 'amount': float(a)} for n, a in expense_by_cat],
        'accounts': [a.to_dict() for a in accounts],
        'trend': trend,
        'recent': [t.to_dict() for t in recent]
    })


# ─── Transactions ──────────────────────────────────────────────────────────────

@app.route('/api/transactions', methods=['GET'])
def api_transactions():
    ttype = request.args.get('type', '')
    cat_id = request.args.get('category', 0, type=int)
    date_from = request.args.get('date_from', '')
    date_to = request.args.get('date_to', '')
    page = request.args.get('page', 1, type=int)
    limit = request.args.get('limit', 20, type=int)

    q = Transaction.query
    if ttype:
        q = q.filter(Transaction.trans_type == ttype)
    if cat_id:
        q = q.filter(Transaction.category_id == cat_id)
    if date_from:
        q = q.filter(Transaction.date >= date.fromisoformat(date_from))
    if date_to:
        q = q.filter(Transaction.date <= date.fromisoformat(date_to))
    q = q.order_by(Transaction.date.desc(), Transaction.created_at.desc())

    total = q.count()
    items = q.offset((page-1)*limit).limit(limit).all()

    return jsonify({
        'items': [t.to_dict() for t in items],
        'page': page,
        'limit': limit,
        'total': total,
        'pages': (total + limit - 1) // limit if total > 0 else 1
    })


@app.route('/api/transactions', methods=['POST'])
def api_transaction_create():
    data = request.get_json(force=True)
    try:
        ttype = data['trans_type']
        cat_id = int(data['category_id'])
        amount = float(data['amount'])
    except (KeyError, ValueError, TypeError):
        return json_error('参数不完整')

    trans_date = date.fromisoformat(data.get('date', date.today().isoformat()))
    bank_acct_id = data.get('bank_account_id')
    supplier_id = data.get('supplier_id')
    customer_name = data.get('customer_name', '')
    description = data.get('description', '')

    if amount <= 0:
        return json_error('金额必须大于0')
    # Server-side balance check for expenses
    if ttype == 'expense' and bank_acct_id:
        acct = BankAccount.query.get(bank_acct_id)
        if acct and acct.balance < amount:
            return json_error(f'账户余额不足 ({acct.name}: ¥{acct.balance:.2f})')

    t = Transaction(
        date=trans_date, trans_type=ttype, category_id=cat_id,
        amount=amount, bank_account_id=bank_acct_id,
        supplier_id=supplier_id, customer_name=customer_name,
        description=description
    )
    db.session.add(t)
    db.session.commit()

    sync_journal_for_transaction(t)
    if bank_acct_id:
        update_account_balance(bank_acct_id)

    # If credit sale, also create receivable
    cat = Category.query.get(cat_id)
    if ttype == 'income' and cat and '挂账' in cat.name and customer_name:
        r = Receivable(customer_name=customer_name, amount=amount, notes=description)
        db.session.add(r)
        db.session.commit()

    return jsonify({'id': t.id, 'message': '记账成功'}), 201


@app.route('/api/transactions/<int:id>', methods=['PUT'])
def api_transaction_update(id):
    t = Transaction.query.get_or_404(id)
    old_acct = t.bank_account_id
    data = request.get_json(force=True)

    t.date = date.fromisoformat(data.get('date', t.date.isoformat()))
    t.trans_type = data.get('trans_type', t.trans_type)
    t.category_id = int(data.get('category_id', t.category_id))
    t.amount = float(data.get('amount', t.amount))
    t.bank_account_id = data.get('bank_account_id', t.bank_account_id)
    t.supplier_id = data.get('supplier_id', t.supplier_id)
    t.customer_name = data.get('customer_name', t.customer_name)
    t.description = data.get('description', t.description)
    db.session.commit()

    sync_journal_for_transaction(t)
    if old_acct:
        update_account_balance(old_acct)
    if t.bank_account_id and t.bank_account_id != old_acct:
        update_account_balance(t.bank_account_id)

    return jsonify({'message': '修改成功'})


@app.route('/api/transactions/<int:id>', methods=['DELETE'])
def api_transaction_delete(id):
    t = Transaction.query.get_or_404(id)
    acct_id = t.bank_account_id
    delete_journal_for_transaction(id)
    db.session.delete(t)
    db.session.commit()
    if acct_id:
        update_account_balance(acct_id)
    return jsonify({'message': '已删除'})


# ─── Accounts ──────────────────────────────────────────────────────────────────

@app.route('/api/accounts', methods=['GET'])
def api_accounts_list():
    accounts = BankAccount.query.filter_by(is_active=True).order_by(BankAccount.account_type, BankAccount.name).all()
    return jsonify([a.to_dict() for a in accounts])


@app.route('/api/accounts', methods=['POST'])
def api_account_create():
    data = request.get_json(force=True)
    name = data.get('name', '').strip()
    if not name:
        return json_error('账户名称不能为空')
    init_balance = float(data.get('balance', 0))
    a = BankAccount(
        name=name,
        bank_name=data.get('bank_name', ''),
        card_no=data.get('card_no', ''),
        account_type=data.get('account_type', 'bank'),
        balance=init_balance
    )
    db.session.add(a)
    db.session.commit()
    # Create opening balance journal entry
    if init_balance > 0:
        code_bank = f"{accounting.ACCOUNT_CODE_PREFIX['bank']}_{a.id}"
        today = date.today()
        db.session.add(JournalEntry(account_code=code_bank, dr_amount=init_balance, cr_amount=0.0, entry_date=today, narration=f'期初余额: {name}'))
        db.session.add(JournalEntry(account_code=accounting.ACCT_OPENING, dr_amount=0.0, cr_amount=init_balance, entry_date=today, narration=f'期初余额: {name}'))
        db.session.commit()
        update_account_balance(a.id)
    return jsonify(a.to_dict()), 201


@app.route('/api/accounts/<int:id>', methods=['PUT'])
def api_account_update(id):
    a = BankAccount.query.get_or_404(id)
    data = request.get_json(force=True)
    a.name = data.get('name', a.name)
    a.bank_name = data.get('bank_name', a.bank_name)
    a.card_no = data.get('card_no', a.card_no)
    a.account_type = data.get('account_type', a.account_type)
    db.session.commit()
    return jsonify(a.to_dict())


@app.route('/api/accounts/<int:id>', methods=['DELETE'])
def api_account_delete(id):
    a = BankAccount.query.get_or_404(id)
    for t in Transaction.query.filter_by(bank_account_id=id).all():
        t.bank_account_id = None
    for t in Transaction.query.filter_by(to_account_id=id).all():
        t.to_account_id = None
    db.session.delete(a)
    db.session.commit()
    return jsonify({'message': '已删除'})


# ─── Categories ────────────────────────────────────────────────────────────────

@app.route('/api/categories', methods=['GET'])
def api_categories():
    cats = Category.query.filter_by(is_active=True).order_by(Category.trans_type, Category.sort_order).all()
    return jsonify([c.to_dict() for c in cats])


@app.route('/api/categories', methods=['POST'])
def api_category_create():
    data = request.get_json(force=True)
    name = data.get('name', '').strip()
    if not name:
        return json_error('分类名称不能为空')
    c = Category(name=name, trans_type=data.get('trans_type', 'expense'))
    db.session.add(c)
    db.session.commit()
    return jsonify(c.to_dict()), 201


@app.route('/api/categories/<int:id>', methods=['PUT'])
def api_category_update(id):
    c = Category.query.get_or_404(id)
    data = request.get_json(force=True)
    c.name = data.get('name', c.name)
    db.session.commit()
    return jsonify(c.to_dict())


@app.route('/api/categories/<int:id>', methods=['DELETE'])
def api_category_delete(id):
    c = Category.query.get_or_404(id)
    for t in Transaction.query.filter_by(category_id=id).all():
        t.category_id = None
    db.session.delete(c)
    db.session.commit()
    return jsonify({'message': '已删除'})


# ─── Suppliers ─────────────────────────────────────────────────────────────────

@app.route('/api/suppliers', methods=['GET'])
def api_suppliers():
    suppliers = Supplier.query.order_by(Supplier.name).all()
    return jsonify([s.to_dict() for s in suppliers])


@app.route('/api/suppliers', methods=['POST'])
def api_supplier_create():
    data = request.get_json(force=True)
    name = data.get('name', '').strip()
    if not name:
        return json_error('供应商名称不能为空')
    s = Supplier(
        name=name,
        category=data.get('category', ''),
        phone=data.get('phone', ''),
        contact_person=data.get('contact_person', ''),
        notes=data.get('notes', '')
    )
    db.session.add(s)
    db.session.commit()
    return jsonify(s.to_dict()), 201


@app.route('/api/suppliers/<int:id>', methods=['PUT'])
def api_supplier_update(id):
    s = Supplier.query.get_or_404(id)
    data = request.get_json(force=True)
    s.name = data.get('name', s.name)
    s.category = data.get('category', s.category)
    s.phone = data.get('phone', s.phone)
    s.contact_person = data.get('contact_person', s.contact_person)
    s.notes = data.get('notes', s.notes)
    db.session.commit()
    return jsonify(s.to_dict())


@app.route('/api/suppliers/<int:id>', methods=['DELETE'])
def api_supplier_delete(id):
    s = Supplier.query.get_or_404(id)
    for t in Transaction.query.filter_by(supplier_id=id).all():
        t.supplier_id = None
    db.session.delete(s)
    db.session.commit()
    return jsonify({'message': '已删除'})


# ─── Receivables ───────────────────────────────────────────────────────────────

@app.route('/api/receivables', methods=['GET'])
def api_receivables():
    status_filter = request.args.get('status', '')
    q = Receivable.query
    if status_filter:
        q = q.filter(Receivable.status == status_filter)
    items = q.order_by(Receivable.created_at.desc()).all()
    total_pending = sum(r.remaining for r in Receivable.query.filter(Receivable.status.in_(['pending', 'partial'])).all())
    return jsonify({
        'items': [{
            'id': r.id, 'customer_name': r.customer_name, 'amount': r.amount,
            'repaid_amount': r.repaid_amount, 'remaining': r.remaining,
            'status': r.status, 'notes': r.notes,
            'due_date': r.due_date.isoformat() if r.due_date else None,
            'created_at': r.created_at.isoformat() if r.created_at else None
        } for r in items],
        'total_pending': float(total_pending)
    })


@app.route('/api/receivables', methods=['POST'])
def api_receivable_create():
    data = request.get_json(force=True)
    customer_name = data.get('customer_name', '').strip()
    if not customer_name:
        return json_error('客户姓名不能为空')
    amount = float(data.get('amount', 0))
    if amount <= 0:
        return json_error('金额必须大于0')
    due_date = date.fromisoformat(data['due_date']) if data.get('due_date') else None
    r = Receivable(
        customer_name=customer_name, amount=amount,
        notes=data.get('notes', ''), due_date=due_date
    )
    db.session.add(r)
    db.session.commit()
    return jsonify({'id': r.id, 'message': '挂账已添加'}), 201


@app.route('/api/receivables/<int:id>/repay', methods=['POST'])
def api_receivable_repay(id):
    r = Receivable.query.get_or_404(id)
    data = request.get_json(force=True)
    repay_amount = float(data.get('amount', 0))
    bank_acct_id = data.get('bank_account_id')

    if repay_amount <= 0 or repay_amount > r.remaining:
        return json_error('还款金额无效')

    repay_date = date.fromisoformat(data.get('date', date.today().isoformat()))
    repay = Repayment(
        receivable_id=r.id, amount=repay_amount,
        bank_account_id=bank_acct_id, date=repay_date
    )
    db.session.add(repay)
    r.repaid_amount += repay_amount
    r.status = 'paid' if r.repaid_amount >= r.amount else 'partial'
    db.session.commit()

    sync_journal_for_repayment(repay)
    if bank_acct_id:
        update_account_balance(bank_acct_id)

    return jsonify({'message': '还款登记成功'})


@app.route('/api/receivables/<int:id>', methods=['DELETE'])
def api_receivable_delete(id):
    r = Receivable.query.get_or_404(id)
    db.session.delete(r)
    db.session.commit()
    return jsonify({'message': '已删除'})


# ─── Transfer ──────────────────────────────────────────────────────────────────

@app.route('/api/transfer', methods=['POST'])
def api_transfer():
    data = request.get_json(force=True)
    source_id = data.get('from_account_id')
    dest_id = data.get('to_account_id')
    amount = float(data.get('amount', 0))

    if not source_id or not dest_id:
        return json_error('请选择转出和转入账户')
    if source_id == dest_id:
        return json_error('转出和转入账户不能相同')
    if amount <= 0:
        return json_error('金额必须大于0')

    source = db.session.get(BankAccount, source_id)
    if source and source.balance < amount:
        return json_error(f'转出账户余额不足 ({source.name}: ¥{source.balance:.2f})')
    dest = db.session.get(BankAccount, dest_id)
    if not source or not dest:
        return json_error('账户不存在')

    trans_date = date.fromisoformat(data.get('date', date.today().isoformat()))
    t = Transaction(
        date=trans_date, trans_type='transfer',
        amount=amount, bank_account_id=source_id,
        to_account_id=dest_id,
        description=data.get('description', '')
    )
    db.session.add(t)
    db.session.commit()

    sync_journal_for_transfer_txn(t, source, dest)
    update_account_balance(source_id)
    update_account_balance(dest_id)

    return jsonify({'message': f'成功从 {source.name} 转账 ¥{amount:.2f} 到 {dest.name}'})


# ─── Reports ───────────────────────────────────────────────────────────────────

@app.route('/api/reports')
def api_reports():
    year = request.args.get('year', date.today().year, type=int)
    month = request.args.get('month', date.today().month, type=int)
    start_date = date(year, month, 1)
    if month == 12:
        end_date = date(year + 1, 1, 1)
    else:
        end_date = date(year, month + 1, 1)

    income_by_cat = db.session.query(
        Category.name, db.func.coalesce(db.func.sum(Transaction.amount), 0)
    ).join(Transaction, Transaction.category_id == Category.id)\
     .filter(Transaction.date >= start_date, Transaction.date < end_date,
             Transaction.trans_type == 'income')\
     .group_by(Category.name).order_by(db.func.sum(Transaction.amount).desc()).all()

    expense_by_cat = db.session.query(
        Category.name, db.func.coalesce(db.func.sum(Transaction.amount), 0)
    ).join(Transaction, Transaction.category_id == Category.id)\
     .filter(Transaction.date >= start_date, Transaction.date < end_date,
             Transaction.trans_type == 'expense')\
     .group_by(Category.name).order_by(db.func.sum(Transaction.amount).desc()).all()

    total_income = sum(v for _, v in income_by_cat)
    total_expense = sum(v for _, v in expense_by_cat)

    days_in_month = (end_date - start_date).days
    daily = []
    for i in range(days_in_month):
        d = start_date + timedelta(days=i)
        inc = db.session.query(db.func.coalesce(db.func.sum(Transaction.amount), 0))\
            .filter(Transaction.date == d, Transaction.trans_type == 'income').scalar()
        exp = db.session.query(db.func.coalesce(db.func.sum(Transaction.amount), 0))\
            .filter(Transaction.date == d, Transaction.trans_type == 'expense').scalar()
        daily.append({'date': d.isoformat(), 'income': float(inc), 'expense': float(exp)})

    accounts = BankAccount.query.filter_by(is_active=True).all()

    return jsonify({
        'year': year, 'month': month,
        'total_income': float(total_income),
        'total_expense': float(total_expense),
        'net': float(total_income - total_expense),
        'income_by_category': [{'name': n, 'amount': float(a)} for n, a in income_by_cat],
        'expense_by_category': [{'name': n, 'amount': float(a)} for n, a in expense_by_cat],
        'daily': daily,
        'accounts': [a.to_dict() for a in accounts]
    })


# ─── Categories ───────────────────────────────────────────────────
# ─── Main ───────────────────────────────────────────────────────────────────

# ─── 复式记账 Helpers ────────────────────────────────────────────────────────


def _get_chart():
    """从当前数据库动态构建科目表。"""
    from models import BankAccount, Category
    banks = BankAccount.query.filter_by(is_active=True).all()
    incomes = Category.query.filter_by(trans_type='income', is_active=True).all()
    expenses = Category.query.filter_by(trans_type='expense', is_active=True).all()
    return accounting.build_chart(banks, incomes, expenses)


def sync_journal_for_transaction(trans):
    """为一条 Transaction 创建或更新对应分录（JournalEntry）。
    先删除旧分录再重新插入。"""
    JournalEntry.query.filter_by(transaction_id=trans.id).delete()
    bank_account = BankAccount.query.get(trans.bank_account_id)
    category = Category.query.get(trans.category_id)
    if not bank_account or not category:
        db.session.commit()
        return

    if trans.trans_type == 'income':
        pairs = accounting.journal_for_income(trans, bank_account, category)
    elif trans.trans_type == 'expense':
        pairs = accounting.journal_for_expense(trans, bank_account, category)
    else:
        db.session.commit()
        return

    desc = trans.description or (category.name if category else '')
    for acct_code, dr, cr in pairs:
        db.session.add(JournalEntry(
            transaction_id=trans.id,
            account_code=acct_code,
            dr_amount=dr,
            cr_amount=cr,
            entry_date=trans.date,
            narration=desc,
        ))
    db.session.commit()


def sync_journal_for_repayment(repay):
    """为还款创建对应分录。"""
    bank_account = BankAccount.query.get(repay.bank_account_id)
    if not bank_account:
        return
    JournalEntry.query.filter_by(transaction_id=-repay.id).delete()
    pairs = accounting.journal_for_repayment(repay, bank_account)
    for acct_code, dr, cr in pairs:
        db.session.add(JournalEntry(
            transaction_id=-repay.id,
            account_code=acct_code,
            dr_amount=dr,
            cr_amount=cr,
            entry_date=repay.date,
            narration=f'还款: {repay.receivable.customer_name if repay.receivable else ""}',
        ))
    db.session.commit()



def sync_journal_for_transfer_txn(trans, from_account, to_account):
    """为转账创建对应分录：借 目标账户，贷 来源账户"""
    JournalEntry.query.filter_by(transaction_id=trans.id).delete()
    pairs = accounting.journal_for_transfer(trans, from_account, to_account)
    for acct_code, dr, cr in pairs:
        db.session.add(JournalEntry(
            transaction_id=trans.id,
            account_code=acct_code,
            dr_amount=dr,
            cr_amount=cr,
            entry_date=trans.date,
            narration=trans.description or f'转账: {from_account.name} → {to_account.name}',
        ))
    db.session.commit()


def delete_journal_for_transaction(trans_id):
    JournalEntry.query.filter_by(transaction_id=trans_id).delete()
    db.session.commit()


def get_ledger():
    """构建包含 account_type 的 Ledger 实例。"""
    chart = _get_chart()
    rows = JournalEntry.query.all()
    return accounting.Ledger([{
        "account_code": r.account_code,
        "dr_amount": r.dr_amount,
        "cr_amount": r.cr_amount,
        "account_type": accounting.get_account_type(chart, r.account_code),
    } for r in rows])


# ─── Accounting API ─────────────────────────────────────────────────────────


@app.route('/api/accounting/chart')
def api_accounting_chart():
    """返回当前科目表。"""
    chart = _get_chart()
    return jsonify(chart)


@app.route('/api/accounting/journal-entries')
def api_accounting_journal():
    """返回所有分录（可按日期筛选）。"""
    q = JournalEntry.query
    date_from = request.args.get('date_from')
    date_to = request.args.get('date_to')
    if date_from:
        q = q.filter(JournalEntry.entry_date >= date.fromisoformat(date_from))
    if date_to:
        q = q.filter(JournalEntry.entry_date <= date.fromisoformat(date_to))
    rows = q.order_by(JournalEntry.entry_date, JournalEntry.id).all()
    chart = _get_chart()
    return jsonify([{
        'id': r.id,
        'account_code': r.account_code,
        'account_name': chart.get(r.account_code, {}).get('name', r.account_code),
        'dr_amount': r.dr_amount,
        'cr_amount': r.cr_amount,
        'entry_date': r.entry_date.isoformat(),
        'narration': r.narration,
    } for r in rows])


@app.route('/api/accounting/trial-balance')
def api_trial_balance():
    """试算平衡表。"""
    ledger = get_ledger()
    tb = ledger.get_trial_balance()
    chart = _get_chart()
    for item in tb:
        item['account_name'] = chart.get(item['account_code'], {}).get('name', item['account_code'])
    total_dr = sum(item['dr_total'] for item in tb)
    total_cr = sum(item['cr_total'] for item in tb)
    return jsonify({
        'items': tb,
        'total_dr': round(total_dr, 2),
        'total_cr': round(total_cr, 2),
        'balanced': round(total_dr, 2) == round(total_cr, 2),
    })


@app.route('/api/accounting/balance-sheet')
def api_balance_sheet():
    """资产负债表（按科目类型分组）。"""
    ledger = get_ledger()
    chart = _get_chart()
    bs = ledger.get_balance_sheet(chart)
    return jsonify(bs)



@app.route('/api/accounting/migrate', methods=['POST'])
def api_accounting_migrate():
    """为已有交易回填分录（幂等：会先清空再重建）。"""
    JournalEntry.query.delete()

    count = 0
    # 1. Income / Expense transactions
    for t in Transaction.query.filter(Transaction.trans_type.in_(['income', 'expense'])).all():
        try:
            sync_journal_for_transaction(t)
            count += 1
        except Exception:
            pass

    # 2. Transfers
    for t in Transaction.query.filter_by(trans_type='transfer').all():
        try:
            source = BankAccount.query.get(t.bank_account_id)
            dest = BankAccount.query.get(t.to_account_id)
            if source and dest:
                sync_journal_for_transfer_txn(t, source, dest)
                count += 1
        except Exception:
            pass

    # 3. Repayments
    for r in Repayment.query.all():
        try:
            sync_journal_for_repayment(r)
            count += 1
        except Exception:
            pass

    # 4. Rebuild account balances
    for ba in BankAccount.query.all():
        update_account_balance(ba.id)

    return jsonify({'message': f'迁移完成，共处理 {count} 条记录', 'count': count})


@app.route('/api/reset-all', methods=['POST'])
def api_reset_all():
    """清空所有业务数据，重置账户余额为 0（保留分类、账户结构）。"""
    try:
        # 1. 删除分录
        JournalEntry.query.delete()
        # 2. 删除还款
        Repayment.query.delete()
        # 3. 删除挂账
        Receivable.query.delete()
        # 4. 删除流水
        Transaction.query.delete()
        # 5. 账户余额归零
        for a in BankAccount.query.all():
            a.balance = 0.0
        db.session.commit()
        return jsonify({
            'message': '系统初始化完成，所有经营数据已清空，账户余额归零',
            'counts': {}
        })
    except Exception as e:
        db.session.rollback()
        return json_error(f'初始化失败: {str(e)}')


# ─── Main ───────────────────────────────────────────────────────────────────

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        seed_default_data()
    port = int(os.environ.get("PORT", 5001))
    app.run(host="0.0.0.0", port=port)
