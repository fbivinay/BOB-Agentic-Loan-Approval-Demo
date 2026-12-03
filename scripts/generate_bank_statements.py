"""Write 12 months of Bank of Baroda account statements for every existing customer (bank_account_statements).

    backend/.venv/Scripts/python scripts/generate_bank_statements.py [--share 40]

About 40% of existing customers have their income paid into this bank: salaried people get one salary credit a month close to their net pay,
pensioners their pension, the self-employed several business receipts. Everyone else's account shows only transfers and spending: having an
account here does not mean the salary comes here. Deterministic (seeded by customer ID), so every run writes the same statements; rerunning
replaces them. Months: the 12 complete months before today.
"""

import argparse
import csv
import hashlib
import random
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "out" / "lh_raw"
sys.path.insert(0, str(ROOT / "backend"))
from app.db import connect, staff_tx  # noqa: E402


def months_before(today: date, n: int = 12) -> list[date]:
    y, m, out = today.year, today.month, []
    for _ in range(n):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        out.append(date(y, m, 1))
    return sorted(out)


def rng(cid: str, salt: str) -> random.Random:
    return random.Random(int(hashlib.sha256(f"{cid}|{salt}".encode()).hexdigest(), 16))


def paid_here(cid: str, share: int) -> bool:
    return rng(cid, "salary-here").random() * 100 < share


def statement(cid: str, emp: dict, account: dict, emi: Decimal, months: list[date], here: bool) -> list[tuple]:
    net = Decimal(emp.get("declared_monthly_net") or "30000")
    kind, payer = emp.get("employment_type", "SALARIED_PRIVATE"), emp.get("employer_name") or "Employer"
    r = rng(cid, "statement")
    balance = Decimal(account.get("avg_balance_6m") or "20000")
    rows = []
    for m in months:
        if here and kind.startswith("SELF_EMPLOYED"):
            count = r.randint(3, 9)
            salary = (net * Decimal(str(r.uniform(0.7, 1.3)))).quantize(Decimal("100"))
            payer_name = "Business receipts (UPI / NEFT)"
        elif here:
            count, salary = 1, (net * Decimal(str(1 + r.uniform(-0.02, 0.02)))).quantize(Decimal("100"))
            payer_name = "Pension (PPO)" if kind == "PENSIONER" else f"Salary - {payer}"
        else:
            count, salary, payer_name = 0, Decimal(0), None
        other = Decimal(r.randint(0, 6) * 2500 if here else r.randint(2, 12) * 2500)
        spend = ((salary + other) * Decimal(str(r.uniform(0.6, 0.95)))).quantize(Decimal("1")) - (emi if here else 0)
        spend = max(Decimal(0), spend)
        balance = max(Decimal(500), balance + salary + other - spend - emi)
        rows.append((cid, account["account_id"], m, salary, count, payer_name, other, emi, spend, balance))
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--share", type=int, default=40, help="percent of existing customers whose income is paid into this bank")
    share = ap.parse_args().share
    load = lambda name: list(csv.DictReader(open(RAW / f"{name}.csv", encoding="utf-8")))  # noqa: E731
    customers = [c for c in load("customers") if c["bank_relationship"] == "ETB"]
    emp = {e["customer_id"]: e for e in load("employment") if e["is_current"] == "true"}
    accounts = {a["account_id"]: a for a in load("accounts") if a["is_bob"] == "true"}
    holders = {}
    for h in load("account_holders"):
        a = accounts.get(h["account_id"])
        if a and h["holder_role"] == "PRIMARY" and (h["customer_id"] not in holders or a["account_type"] in ("SALARY", "PENSION")):
            holders[h["customer_id"]] = a
    emis = {}
    for loan in load("existing_loans"):
        if loan["status"] == "ACTIVE" and loan["repayment_account_id"] in accounts:
            emis[loan["customer_id"]] = emis.get(loan["customer_id"], Decimal(0)) + Decimal(loan["emi_amount"])
    months = months_before(date.today())
    rows, here = [], 0
    for c in customers:
        cid = c["customer_id"]
        if cid not in holders:
            continue
        h = paid_here(cid, share)
        here += h
        rows += statement(cid, emp.get(cid, {}), holders[cid], emis.get(cid, Decimal(0)), months, h)
    with connect() as conn, staff_tx(conn, actor_type="SYSTEM"):
        conn.execute("DELETE FROM bank_account_statements")
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO bank_account_statements (customer_id, account_id, month, salary_credits, salary_credit_count, salary_from, other_credits, "
                            "emi_debits, other_debits, closing_balance) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)", rows)
    print(f"{len(rows)} statement months for {len(rows) // 12} existing customers ({months[0]:%b %Y} to {months[-1]:%b %Y}); "
          f"income paid into this bank for {here} ({here * 100 // max(1, len(rows) // 12)}%)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
