"""Born-digital test documents for one customer: PAN card, masked Aadhaar, salary slips, income tax returns, bank statement, business proof,
pension payment order and the signed application form. Each is a one-page PDF with the values printed as text, so the AI reads it from the
PDF's own text layer. A "problem" changes one value on one document, as a real file might: a misspelt name, another date of birth, a PAN
typo, or an income higher than the truth.
"""

import io
import random
from datetime import date
from decimal import Decimal

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

W, H = A4


def _card(title: str, subtitle: str, rows: list[tuple[str, str]], note: str = "") -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFillColor(colors.HexColor("#f4f1ea"))
    c.roundRect(60, H - 330, W - 120, 250, 12, fill=1, stroke=1)
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(80, H - 112, title)
    c.setFont("Helvetica", 9)
    c.drawString(80, H - 128, subtitle)
    y = H - 165
    for label, value in rows:
        c.setFont("Helvetica", 10)
        c.drawString(80, y, f"{label}:")
        c.setFont("Helvetica-Bold", 11)
        c.drawString(220, y, value)
        y -= 24
    if note:
        c.setFont("Helvetica", 7)
        c.drawString(80, H - 318, note)
    c.save()
    return buf.getvalue()


def pan_card(name: str, father: str, dob: str, pan: str) -> bytes:
    return _card("INCOME TAX DEPARTMENT", "Permanent Account Number Card (sample for testing)",
                 [("Name", name.upper()), ("Father's name", father.upper()), ("Date of birth", dob), ("Permanent Account Number", pan)])


def aadhaar(name: str, dob: str, gender: str, last4: str, address: str) -> bytes:
    return _card("Aadhaar (masked)", "Unique Identification Authority of India (sample for testing)",
                 [("Name", name), ("Date of birth", dob), ("Gender", {"M": "Male", "F": "Female"}.get(gender, "Other")),
                  ("Aadhaar number", f"XXXX XXXX {last4}"), ("Address", address[:60])])


def _doc(title: str, head: list[str], tables: list[tuple[str | None, list[list[str]], list[int]]]) -> bytes:
    buf, st = io.BytesIO(), getSampleStyleSheet()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=40, rightMargin=40, topMargin=40, bottomMargin=40, title=title)
    parts = [Paragraph(f"<b>{title}</b>", st["Title"]), *[Paragraph(h, st["Normal"]) for h in head], Spacer(1, 10)]
    for caption, rows, widths in tables:
        if caption:
            parts.append(Paragraph(f"<b>{caption}</b>", st["Heading4"]))
        t = Table(rows, colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), "Helvetica", 9), ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 9),
                               ("ALIGN", (-1, 0), (-1, -1), "RIGHT"), ("LINEBELOW", (0, 0), (-1, 0), 0.6, colors.black),
                               ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f4f4f5")])]))
        parts += [t, Spacer(1, 10)]
    doc.build(parts)
    return buf.getvalue()


def money(v) -> str:
    return f"{Decimal(v):,.2f}"


def salary_slip(name: str, employer: str, designation: str, month: date, net: Decimal) -> bytes:
    gross = (net * Decimal("1.18")).quantize(Decimal("1"))
    pf, tax = (gross * Decimal("0.06")).quantize(Decimal("1")), gross - net - (gross * Decimal("0.06")).quantize(Decimal("1"))
    return _doc(f"{employer} - Salary slip", [f"Employee name: {name}", f"Designation: {designation}", f"Pay month: {month:%Y-%m}"], [
        (None, [["Earnings", "Amount"], ["Basic and allowances", money(gross)], ["Gross pay", money(gross)]], [300, 150]),
        (None, [["Deductions", "Amount"], ["Provident fund", money(pf)], ["Income tax (TDS)", money(tax)], ["Total deductions", money(gross - net)]], [300, 150]),
        (None, [["", "Amount"], ["Net pay", money(net)]], [300, 150])])


def itr(name: str, pan: str, ay: str, gross_total: Decimal, kind: str) -> bytes:
    fy = f"{int(ay[:4]) - 1}-{ay[2:4]}"  # the financial year the income was earned in: AY 2026-27 is the income of FY 2025-26
    return _doc("Income Tax Return - Acknowledgement (ITR-V)", [f"Financial year: {fy}", f"Assessment year: {ay}", f"Name: {name}", f"PAN: {pan}",
                                                                 f"Form: {'ITR-3' if kind == 'BUSINESS' else 'ITR-4' if kind == 'PROFESSIONAL' else 'ITR-1'}"], [
        (None, [["Computation of income", "Amount"], [f"Income from {'business or profession' if kind in ('BUSINESS', 'PROFESSIONAL') else 'salary or pension'}",
                                                       money(gross_total)], ["Gross total income", money(gross_total)],
                [f"Deductions under Chapter VI-A", money(min(Decimal(150000), gross_total * Decimal("0.1")))]], [330, 150])])


def bank_statement(name: str, bank: str, account: str, months: list[date], monthly: Decimal, payer: str, seed: str, business: bool = False) -> bytes:
    r = random.Random(seed)
    bal, rows, income_total, count = Decimal(r.randint(15, 90) * 1000), [["Date", "Narration", "Credit", "Debit", "Balance"]], Decimal(0), 0
    for m in months:
        lines = []
        if business:
            parts = r.randint(3, 6)
            amounts = [(monthly * Decimal(str(w))).quantize(Decimal("1")) for w in [r.uniform(0.6, 1.4) / parts for _ in range(parts)]]
            lines += [(m.replace(day=r.randint(2, 27)), f"UPI/NEFT receipt from customer {r.randint(100, 999)}", a, Decimal(0)) for a in amounts]
            income_total += sum(amounts)
            count += parts
        else:
            amt = (monthly * Decimal(str(1 + r.uniform(-0.02, 0.02)))).quantize(Decimal("100"))
            lines.append((m.replace(day=1), payer, amt, Decimal(0)))
            income_total += amt
            count += 1
        for _ in range(r.randint(4, 7)):
            lines.append((m.replace(day=r.randint(2, 28)), r.choice(["UPI/Grocery", "NEFT/Rent", "POS/Fuel", "UPI/Electricity bill", "ATM withdrawal"]),
                          Decimal(0), Decimal(r.randint(5, 60) * 100)))
        for d, n, cr, dr in sorted(lines):
            bal += cr - dr
            rows.append([f"{d:%d %b %Y}", n, money(cr) if cr else "", money(dr) if dr else "", money(bal)])
    period = f"{months[0]:%Y-%m} to {months[-1]:%Y-%m}"
    summary = [["Summary", "Amount"], ["Statement period", period], [f"{'Business receipts' if business else 'Salary / pension credits'} (count)", str(count)],
               [f"{'Business receipts' if business else 'Salary / pension credits'} (total)", money(income_total)]]
    return _doc(f"{bank} - Account statement", [f"Account holder: {name}", f"Account number: {account}", f"Statement period: {period}"],
                [(None, rows, [70, 210, 75, 75, 85]), ("Summary", summary, [300, 150])])


def certificate(title: str, rows: list[tuple[str, str]]) -> bytes:
    return _card(title, "Sample certificate for testing", rows)
