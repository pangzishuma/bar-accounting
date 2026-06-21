"""
accounting.py — 轻量复式记账引擎

设计参考 pyluca（datasignstech/pyluca）但全部自包含，无外部依赖。
核心：
  - 科目体系（Chart of Accounts）：从数据库的 BankAccount / Category 动态生成
  - 分录规则（Journal Rules）：每笔业务 → 一对借贷分录
  - Ledger：汇总分录计算各科目余额
  - 试算平衡表 + 资产负债表
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional, Tuple


# ─── 科目类型与余额方向 ────────────────────────────────────────────────────

BALANCE_DIRECTION: Dict[str, str] = {
    "ASSET": "DEBIT",
    "EXPENSE": "DEBIT",
    "LIABILITY": "CREDIT",
    "EQUITY": "CREDIT",
    "INCOME": "CREDIT",
}


def compute_balance(dr_total: float, cr_total: float, account_type: str) -> float:
    """根据科目类型计算余额（DEBIT 科目：借-贷，CREDIT 科目：贷-借）。"""
    side = BALANCE_DIRECTION.get(account_type, "DEBIT")
    return (dr_total - cr_total) if side == "DEBIT" else (cr_total - dr_total)


# ─── 科目表配置 ─────────────────────────────────────────────────────────────

ACCOUNT_CODE_PREFIX = {
    "bank": "BANK",
    "income": "INC",
    "expense": "EXP",
}

ACCT_RECEIVABLE = "ACCT_RECEIVABLE"
ACCT_PAYABLE = "ACCT_PAYABLE"
ACCT_OPENING = "ACCT_OPENING_BALANCE"


def build_chart(
    bank_accounts: List[Any],
    income_categories: List[Any],
    expense_categories: List[Any],
) -> Dict[str, Dict[str, str]]:
    """从数据库记录构建完整的科目表。"""
    accounts: Dict[str, Dict[str, str]] = {}

    for ba in bank_accounts:
        code = f"{ACCOUNT_CODE_PREFIX['bank']}_{ba.id}"
        accounts[code] = {"type": "ASSET", "name": ba.name}

    for cat in income_categories:
        code = f"{ACCOUNT_CODE_PREFIX['income']}_{cat.id}"
        accounts[code] = {"type": "INCOME", "name": cat.name}

    for cat in expense_categories:
        code = f"{ACCOUNT_CODE_PREFIX['expense']}_{cat.id}"
        accounts[code] = {"type": "EXPENSE", "name": cat.name}

    accounts[ACCT_RECEIVABLE] = {"type": "ASSET", "name": "应收账款"}
    accounts[ACCT_PAYABLE] = {"type": "LIABILITY", "name": "应付账款"}
    accounts[ACCT_OPENING] = {"type": "EQUITY", "name": "期初余额"}

    return accounts


def get_account_type(chart: Dict[str, Dict[str, str]], account_code: str) -> str:
    entry = chart.get(account_code)
    return entry["type"] if entry else "ASSET"


# ─── 分录生成规则 ───────────────────────────────────────────────────────────


def journal_for_income(trans, bank_account, category) -> List[Tuple[str, float, float]]:
    """收入：借 银行账户，贷 收入科目"""
    code_bank = f"{ACCOUNT_CODE_PREFIX['bank']}_{bank_account.id}"
    code_inc = f"{ACCOUNT_CODE_PREFIX['income']}_{category.id}"
    return [
        (code_bank, trans.amount, 0.0),
        (code_inc, 0.0, trans.amount),
    ]


def journal_for_expense(trans, bank_account, category) -> List[Tuple[str, float, float]]:
    """支出：借 费用科目，贷 银行账户"""
    code_exp = f"{ACCOUNT_CODE_PREFIX['expense']}_{category.id}"
    code_bank = f"{ACCOUNT_CODE_PREFIX['bank']}_{bank_account.id}"
    return [
        (code_exp, trans.amount, 0.0),
        (code_bank, 0.0, trans.amount),
    ]


def journal_for_transfer(trans, from_account, to_account) -> List[Tuple[str, float, float]]:
    """转账：借 目标账户，贷 来源账户"""
    code_from = f"{ACCOUNT_CODE_PREFIX['bank']}_{from_account.id}"
    code_to = f"{ACCOUNT_CODE_PREFIX['bank']}_{to_account.id}"
    return [
        (code_to, trans.amount, 0.0),
        (code_from, 0.0, trans.amount),
    ]


def journal_for_repayment(repayment, bank_account) -> List[Tuple[str, float, float]]:
    """还款：借 银行账户，贷 应收账款"""
    code_bank = f"{ACCOUNT_CODE_PREFIX['bank']}_{bank_account.id}"
    return [
        (code_bank, repayment.amount, 0.0),
        (ACCT_RECEIVABLE, 0.0, repayment.amount),
    ]


def journal_for_receivable(receivable, income_category) -> List[Tuple[str, float, float]]:
    """挂账（赊销）：借 应收账款，贷 收入科目"""
    code_inc = f"{ACCOUNT_CODE_PREFIX['income']}_{income_category.id}"
    return [
        (ACCT_RECEIVABLE, receivable.amount, 0.0),
        (code_inc, 0.0, receivable.amount),
    ]


# ─── Ledger ─────────────────────────────────────────────────────────────────


class Ledger:
    """基于分录列表的余额计算引擎。"""

    def __init__(self, journal_rows: List[Dict[str, Any]]):
        self._rows = journal_rows
        self._totals = self._aggregate()

    def _aggregate(self) -> Dict[str, Tuple[float, float, str]]:
        totals: Dict[str, List[float]] = {}
        types: Dict[str, str] = {}
        for r in self._rows:
            code = r["account_code"]
            totals.setdefault(code, [0.0, 0.0])
            totals[code][0] += r["dr_amount"]
            totals[code][1] += r["cr_amount"]
            if "account_type" in r and r["account_type"]:
                types[code] = r["account_type"]
        return {
            code: (totals[code][0], totals[code][1], types.get(code, "ASSET"))
            for code in totals
        }

    def get_balance(self, account_code: str) -> float:
        if account_code not in self._totals:
            return 0.0
        dr, cr, acct_type = self._totals[account_code]
        return compute_balance(dr, cr, acct_type)

    def get_all_balances(self) -> Dict[str, float]:
        return {code: self.get_balance(code) for code in self._totals}

    def get_trial_balance(self) -> List[Dict[str, Any]]:
        """生成试算平衡表。"""
        result = []
        for code in sorted(self._totals):
            dr, cr, acct_type = self._totals[code]
            bal = compute_balance(dr, cr, acct_type)
            result.append({
                "account_code": code,
                "account_type": acct_type,
                "dr_total": round(dr, 2),
                "cr_total": round(cr, 2),
                "balance": round(bal, 2),
            })
        return result

    def get_balance_sheet(self, chart: Dict[str, Dict[str, str]]) -> Dict[str, Any]:
        """生成资产负债表（按科目类型分组）。"""
        sections: Dict[str, list] = {
            "assets": [],
            "liabilities": [],
            "equity": [],
            "income": [],
            "expenses": [],
        }

        for code in sorted(self._totals):
            dr, cr, acct_type = self._totals[code]
            bal = round(compute_balance(dr, cr, acct_type), 2)
            name = chart.get(code, {}).get("name", code)

            entry = {"code": code, "name": name, "balance": bal}

            if acct_type == "ASSET":
                sections["assets"].append(entry)
            elif acct_type == "LIABILITY":
                sections["liabilities"].append(entry)
            elif acct_type == "EQUITY":
                sections["equity"].append(entry)
            elif acct_type == "INCOME":
                sections["income"].append(entry)
            elif acct_type == "EXPENSE":
                sections["expenses"].append(entry)

        totals = {}
        for sec_name, items in sections.items():
            totals[sec_name] = round(sum(it["balance"] for it in items), 2)

        net_income = totals["income"] - totals["expenses"]
        totals["net_income"] = round(net_income, 2)
        totals["check"] = round(
            totals["assets"] - totals["liabilities"]
            - totals["equity"] - net_income,
            2,
        )

        return {
            "sections": sections,
            "totals": totals,
        }
