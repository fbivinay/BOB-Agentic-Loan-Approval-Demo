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
    rows = conn.execute("SELECT s.*, t.largest_credit, t.total_credits FROM bank_account_statements s LEFT JOIN LATERAL ("
                        "  SELECT max(credit) AS largest_credit, sum(credit) AS total_credits FROM bank_account_transactions t"
                        "  WHERE t.customer_id = s.customer_id AND t.txn_date >= s.month AND t.txn_date < s.month + interval '1 month') t ON true "
                        "WHERE s.customer_id = %s AND s.month < date_trunc('month', %s::date) ORDER BY s.month DESC LIMIT %s", (customer_id, today, n)).fetchall()
    return list(reversed(rows))


def summary(rows: list[dict]) -> dict:
    paid = [r for r in rows if r["salary_credits"] and r["salary_credits"] > 0]
    total = sum((r["salary_credits"] for r in paid), Decimal(0))
    payer = Counter(r["salary_from"] for r in paid if r["salary_from"]).most_common(1)
    return {"months": len(rows), "months_with_income": len(paid), "average": (total / len(paid)).quantize(Decimal("1")) if paid else None,
            "payer": payer[0][0] if payer else None,
            "emi_per_month": (sum((r["emi_debits"] for r in rows), Decimal(0)) / len(rows)).quantize(Decimal("1")) if rows else None,
            "by_month": [{"month": r["month"].isoformat(), "income": str(r["salary_credits"]), "credits": r["salary_credit_count"],
                          "largest_credit": str(r["largest_credit"]) if r.get("largest_credit") is not None else None,
                          "total_credits": str(r["total_credits"]) if r.get("total_credits") is not None else None} for r in rows]}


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


def transactions(conn, customer_id: str, today: date, n: int = MONTHS) -> list[dict]:
    """Every line of the n complete months before today, in date order."""
    return conn.execute("SELECT * FROM bank_account_transactions WHERE customer_id = %s AND txn_date < date_trunc('month', %s::date) "
                        "AND txn_date >= date_trunc('month', %s::date) - make_interval(months => %s) ORDER BY seq", (customer_id, today, today, n)).fetchall()


def pdf(customer: dict, lines: list[dict], s: dict) -> bytes:
    """The account statement as a PDF, for checking by hand: every line with its running balance, and the monthly income credits."""
    import io

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buf, st = io.BytesIO(), getSampleStyleSheet()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=36, rightMargin=36, topMargin=36, bottomMargin=36, title="Account statement")
    first, last = (lines[0]["txn_date"], lines[-1]["txn_date"]) if lines else (None, None)
    head = [Paragraph("<b>Bank of Baroda (demo)</b> - Account statement", st["Title"]),
            Paragraph(f"{customer.get('full_name', '')} &nbsp;·&nbsp; Customer ID {customer['customer_id']} &nbsp;·&nbsp; Account "
                      f"{lines[0]['account_id'] if lines else '-'}", st["Normal"]),
            Paragraph(f"Period {first:%d %b %Y} to {last:%d %b %Y}" if lines else "No transactions in the period", st["Normal"]), Spacer(1, 10)]
    money = lambda v: f"{v:,.2f}" if v else ""  # noqa: E731
    rows = [["Date", "Narration", "Credit", "Debit", "Balance"]] + [
        [f"{t['txn_date']:%d %b %Y}", t["narration"][:48], money(t["credit"]), money(t["debit"]), f"{t['balance']:,.2f}"] for t in lines]
    table = Table(rows, colWidths=[62, 250, 70, 70, 75], repeatRows=1)
    table.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), "Helvetica", 8), ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8),
                               ("ALIGN", (2, 0), (-1, -1), "RIGHT"), ("LINEBELOW", (0, 0), (-1, 0), 0.6, colors.black),
                               ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f4f4f5")])]))
    summary_rows = [["Month", "Salary / pension / business credits", "Largest credit", "All credits"]] + [
        [m["month"][:7], money(Decimal(m["income"])) or "none", money(Decimal(m["largest_credit"] or 0)), money(Decimal(m["total_credits"] or 0))]
        for m in s["by_month"]]
    summary = Table(summary_rows, colWidths=[62, 190, 120, 120])
    summary.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), "Helvetica", 8), ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8),
                                 ("ALIGN", (1, 0), (-1, -1), "RIGHT"), ("LINEBELOW", (0, 0), (-1, 0), 0.6, colors.black)]))
    doc.build([*head, table, Spacer(1, 14), Paragraph("<b>Monthly summary</b>", st["Heading4"]), summary])
    return buf.getvalue()
