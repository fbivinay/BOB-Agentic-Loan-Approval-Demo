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


def statement(cid: str, emp: dict, account: dict, emi: Decimal, months: list[date], here: bool) -> tuple[list[tuple], list[tuple]]:
    """(monthly totals, transaction lines) for one customer. Income paid here: the salary on the 1st (or the pension, or several business
    receipts); everyone: a few transfers in, card and UPI spending, the EMI on the 5th. The running balance never goes below 500."""
    net = Decimal(emp.get("declared_monthly_net") or "30000")
    kind, payer = emp.get("employment_type", "SALARIED_PRIVATE"), emp.get("employer_name") or "Employer"
    r = rng(cid, "statement")
    balance = Decimal(account.get("avg_balance_6m") or "20000")
    months_out, lines, seq = [], [], 0
    shops = ["UPI/Grocery mart", "UPI/Pharmacy", "POS/Fuel station", "UPI/Electricity bill", "NEFT/Rent", "POS/Restaurant", "UPI/Mobile recharge",
             "ATM withdrawal", "UPI/Online shopping", "NEFT/School fees"]

    def add(day: date, narration: str, txn_kind: str, credit=Decimal(0), debit=Decimal(0)):
        nonlocal balance, seq
        debit = min(debit, max(Decimal(0), balance + credit - 500))  # never below the minimum balance
        balance += credit - debit
        seq += 1
        lines.append((cid, account["account_id"], seq, day, narration, txn_kind, credit, debit, balance))
        return debit

    for m in months:
        days = (date(m.year + (m.month == 12), m.month % 12 + 1, 1) - m).days
        income, count, payer_name = Decimal(0), 0, None
        if here and kind.startswith("SELF_EMPLOYED"):
            total = (net * Decimal(str(r.uniform(0.7, 1.3)))).quantize(Decimal("100"))
            count = r.randint(3, 8)
            parts = sorted(r.random() for _ in range(count - 1))
            cuts = [Decimal(0), *[(total * Decimal(str(p))).quantize(Decimal("1")) for p in parts], total]
            payer_name = "Business receipts (UPI / NEFT)"
            for i in range(count):
                add(m.replace(day=r.randint(1, days)), f"UPI/NEFT receipt from customer {r.randint(100, 999)}", "BUSINESS", credit=cuts[i + 1] - cuts[i])
            income = total
        elif here:
            income, count = (net * Decimal(str(1 + r.uniform(-0.02, 0.02)))).quantize(Decimal("100")), 1
            payer_name = "Pension (PPO)" if kind == "PENSIONER" else f"Salary - {payer}"
            add(m.replace(day=1), "PENSION CREDIT PPO" if kind == "PENSIONER" else f"NEFT/SALARY/{payer.upper()}", "PENSION" if kind == "PENSIONER" else "SALARY",
                credit=income)
        others = Decimal(0)
        for _ in range(r.randint(1, 3) if here else r.randint(2, 5)):
            amt = Decimal(r.choice([1500, 2500, 4000, 5000, 7500, 10000, 12000, 15000, 20000, 25000]))
            others += amt
            add(m.replace(day=r.randint(2, days)), f"IMPS/Transfer from {r.choice(['family', 'friend', 'own account', 'refund'])}", "TRANSFER_IN", credit=amt)
        emi_paid = add(m.replace(day=min(5, days)), "EMI/BANK OF BARODA LOAN", "EMI", debit=emi) if emi else Decimal(0)
        budget = ((income + others) * Decimal(str(r.uniform(0.55, 0.9)))).quantize(Decimal("1")) - emi_paid
        spent = Decimal(0)
        for _ in range(r.randint(4, 9)):
            if budget - spent <= 0:
                break
            amt = min(budget - spent, Decimal(r.randint(3, 60) * 100))
            spent += add(m.replace(day=r.randint(2, days)), r.choice(shops), "SPEND", debit=amt)
        months_out.append((cid, account["account_id"], m, income, count, payer_name, others, emi_paid, spent, balance))
    # lines in date order, with the running balance worked out again in that order
    lines.sort(key=lambda t: (t[3], t[2]))
    bal, ordered = Decimal(account.get("avg_balance_6m") or "20000"), []
    for i, t in enumerate(lines, 1):
        bal += t[6] - t[7]
        ordered.append((*t[:2], i, *t[3:8], bal))
    return months_out, ordered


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
    rows, lines, here = [], [], 0
    for c in customers:
        cid = c["customer_id"]
        if cid not in holders:
            continue
        h = paid_here(cid, share)
        here += h
        m_rows, t_rows = statement(cid, emp.get(cid, {}), holders[cid], emis.get(cid, Decimal(0)), months, h)
        rows += m_rows
        lines += t_rows
    with connect() as conn, staff_tx(conn, actor_type="SYSTEM"):
        conn.execute("DELETE FROM bank_account_transactions")
        conn.execute("DELETE FROM bank_account_statements")
        with conn.cursor() as cur:
            with cur.copy("COPY bank_account_statements (customer_id, account_id, month, salary_credits, salary_credit_count, salary_from, other_credits, "
                          "emi_debits, other_debits, closing_balance) FROM STDIN") as cp:
                for r in rows:
                    cp.write_row(r)
            with cur.copy("COPY bank_account_transactions (customer_id, account_id, seq, txn_date, narration, kind, credit, debit, balance) FROM STDIN") as cp:
                for t in lines:
                    cp.write_row(t)
    print(f"{len(lines)} transaction lines")
    print(f"{len(rows)} statement months for {len(rows) // 12} existing customers ({months[0]:%b %Y} to {months[-1]:%b %Y}); "
          f"income paid into this bank for {here} ({here * 100 // max(1, len(rows) // 12)}%)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
