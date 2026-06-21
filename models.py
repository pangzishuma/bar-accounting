from flask_sqlalchemy import SQLAlchemy
from datetime import datetime, date

db = SQLAlchemy()


class JournalEntry(db.Model):
    __tablename__ = 'journal_entries'
    id = db.Column(db.Integer, primary_key=True)
    transaction_id = db.Column(db.Integer, db.ForeignKey('transactions.id', ondelete='SET NULL'), nullable=True)
    account_code = db.Column(db.String(50), nullable=False)
    dr_amount = db.Column(db.Float, default=0.0)
    cr_amount = db.Column(db.Float, default=0.0)
    entry_date = db.Column(db.Date, nullable=False)
    narration = db.Column(db.Text, default='')
    created_at = db.Column(db.DateTime, default=datetime.now)


class BankAccount(db.Model):
    __tablename__ = 'bank_accounts'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    bank_name = db.Column(db.String(100))
    card_no = db.Column(db.String(50))
    balance = db.Column(db.Float, default=0.0)
    account_type = db.Column(db.String(20), default='bank')  # bank, cash, mobile
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.now)

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'bank_name': self.bank_name,
            'card_no': self.card_no,
            'balance': self.balance,
            'account_type': self.account_type,
            'is_active': self.is_active
        }


class Category(db.Model):
    __tablename__ = 'categories'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    trans_type = db.Column(db.String(10), nullable=False)  # income, expense
    sort_order = db.Column(db.Integer, default=0)
    is_active = db.Column(db.Boolean, default=True)

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'trans_type': self.trans_type,
            'sort_order': self.sort_order,
            'is_active': self.is_active
        }


class Supplier(db.Model):
    __tablename__ = 'suppliers'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    category = db.Column(db.String(50))
    phone = db.Column(db.String(20))
    contact_person = db.Column(db.String(50))
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.now)

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'category': self.category,
            'phone': self.phone,
            'contact_person': self.contact_person,
            'notes': self.notes
        }


class Transaction(db.Model):
    __tablename__ = 'transactions'
    id = db.Column(db.Integer, primary_key=True)
    date = db.Column(db.Date, nullable=False, default=date.today)
    trans_type = db.Column(db.String(10), nullable=False)  # income, expense
    category_id = db.Column(db.Integer, db.ForeignKey('categories.id'), nullable=True)
    amount = db.Column(db.Float, nullable=False)
    bank_account_id = db.Column(db.Integer, db.ForeignKey('bank_accounts.id'))
    supplier_id = db.Column(db.Integer, db.ForeignKey('suppliers.id'), nullable=True)
    to_account_id = db.Column(db.Integer, db.ForeignKey('bank_accounts.id'), nullable=True)
    customer_name = db.Column(db.String(100))
    description = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.now)

    category = db.relationship('Category', backref='transactions')
    bank_account = db.relationship('BankAccount', foreign_keys=[bank_account_id], backref='transactions')
    supplier = db.relationship('Supplier', backref='transactions')
    to_account = db.relationship('BankAccount', foreign_keys=[to_account_id], backref='transfers_in')

    def to_dict(self):
        return {
            'id': self.id,
            'date': self.date.isoformat() if self.date else None,
            'trans_type': self.trans_type,
            'category_id': self.category_id,
            'category_name': self.category.name if self.category else '',
            'amount': self.amount,
            'bank_account_id': self.bank_account_id,
            'bank_account_name': self.bank_account.name if self.bank_account else '',
            'supplier_id': self.supplier_id,
            'supplier_name': self.supplier.name if self.supplier else '',
            'supplier_name': self.supplier.name if self.supplier else '',
            'to_account_id': self.to_account_id,
            'to_account_name': self.to_account.name if self.to_account else '',
            'customer_name': self.customer_name,
            'description': self.description
        }


class Customer(db.Model):
    __tablename__ = 'customers'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(20))
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.now)


class Receivable(db.Model):
    __tablename__ = 'receivables'
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('customers.id'))
    customer_name = db.Column(db.String(100))
    amount = db.Column(db.Float, nullable=False)
    repaid_amount = db.Column(db.Float, default=0.0)
    status = db.Column(db.String(20), default='pending')  # pending, partial, paid
    notes = db.Column(db.Text)
    due_date = db.Column(db.Date)
    created_at = db.Column(db.DateTime, default=datetime.now)

    customer = db.relationship('Customer', backref='receivables')
    repayments = db.relationship('Repayment', backref='receivable', lazy='dynamic')

    @property
    def remaining(self):
        return self.amount - self.repaid_amount


class Repayment(db.Model):
    __tablename__ = 'repayments'
    id = db.Column(db.Integer, primary_key=True)
    receivable_id = db.Column(db.Integer, db.ForeignKey('receivables.id'))
    amount = db.Column(db.Float, nullable=False)
    bank_account_id = db.Column(db.Integer, db.ForeignKey('bank_accounts.id'))
    date = db.Column(db.Date, nullable=False, default=date.today)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.now)
