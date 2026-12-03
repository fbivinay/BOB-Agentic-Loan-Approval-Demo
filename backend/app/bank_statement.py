"""The bank's own statement of an existing customer's account (bank_account_statements) and the declared-income check against it.

When staff tick "salary credited to this Bank of Baroda account", the customer's declared monthly income is compared with the income
credits of the last 6 complete months: salary, pension or business receipts. Within the rule set's tolerance it matches; outside, it
differs; with no such credits at all, the salary is not paid here and the tick is wrong. Deterministic: figures only, nothing guessed.
"""

from collections import Counter
from datetime import date
from decimal import Decimal

MONTHS = 6


def last_months(conn, customer_id: str, today: date, n: int = MONTHS) -> list[dict]:
    """The n complete months before today, oldest first."""
    rows = conn.execute("SELECT * FROM bank_account_statements WHERE customer_id = %s AND month < date_trunc('month', %s::date) "
                        "ORDER BY month DESC LIMIT %s", (customer_id, today, n)).fetchall()
    return list(reversed(rows))


def summary(rows: list[dict]) -> dict:
    paid = [r for r in rows if r["salary_credits"] and r["salary_credits"] > 0]
    total = sum((r["salary_credits"] for r in paid), Decimal(0))
    payer = Counter(r["salary_from"] for r in paid if r["salary_from"]).most_common(1)
    return {"months": len(rows), "months_with_income": len(paid), "average": (total / len(paid)).quantize(Decimal("1")) if paid else None,
            "payer": payer[0][0] if payer else None,
            "emi_per_month": (sum((r["emi_debits"] for r in rows), Decimal(0)) / len(rows)).quantize(Decimal("1")) if rows else None,
            "by_month": [{"month": r["month"].isoformat(), "income": str(r["salary_credits"]), "credits": r["salary_credit_count"]} for r in rows]}


def check(declared: Decimal | None, s: dict, tolerance_percent: int) -> dict:
    """The declared monthly income against the statement's average monthly income credits."""
    base = {"declared": str(declared) if declared is not None else None, "average": str(s["average"]) if s["average"] is not None else None,
            "months": s["months"], "months_with_income": s["months_with_income"], "payer": s["payer"], "by_month": s["by_month"],
            "tolerance_percent": tolerance_percent}
    if not s["months"]:
        return base | {"verdict": "NO_STATEMENT", "text": "No statement is on record for this customer's account."}
    if s["average"] is None:
        return base | {"verdict": "NO_INCOME", "text": f"No salary, pension or business credits in this account in the last {s['months']} months: "
                                                        "the income does not seem to be paid into this bank."}
    if declared is None:
        return base | {"verdict": "NOT_DECLARED", "text": f"Income credits average {s['average']:,.0f} a month over {s['months_with_income']} of "
                                                          f"{s['months']} months. Enter the income the customer declares to compare."}
    diff = ((declared - s["average"]) * 100 / s["average"]).quantize(Decimal("0.1"))
    ok = abs(diff) <= tolerance_percent
    source = f", from {s['payer']}" if s["payer"] else ""
    verdict = f"Within {tolerance_percent}%: it matches." if ok else f"{abs(diff)}% {'higher' if diff > 0 else 'lower'} than the statement: it differs."
    return base | {"difference_percent": str(diff), "verdict": "MATCHES" if ok else "DIFFERS",
                   "text": f"Declared {declared:,.0f} a month; the statement shows {s['average']:,.0f} a month on average "
                           f"({s['months_with_income']} of {s['months']} months{source}). {verdict}"}
