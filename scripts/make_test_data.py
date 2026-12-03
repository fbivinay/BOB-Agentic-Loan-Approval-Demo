"""Build the folder "test data": two customers for every kind, one with proper documents and one with a planted problem.

    backend/.venv/Scripts/python scripts/make_test_data.py

Layout: Existing customers / New customers, then With CIBIL / Without CIBIL, then one folder per kind of income (salaried private,
government, PSU, self-employed business and professional, pensioner, other income), and in each a folder per customer. Customers come
from the bank's data (data/out), so their name, date of birth, PAN, income and CIBIL score match the bank's and the credit records. Every
document is drawn here as a born-digital PDF (scripts/test_documents.py), the "Documents with a problem" set with one value changed.
"""

import csv
import shutil
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "out"
DEST = ROOT / "test data"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "backend"))
import test_documents as td  # noqa: E402

from app import bank_statement, credit_profile  # noqa: E402
from app.db import connect  # noqa: E402

JOB = {"SALARIED_PRIVATE": "Salaried (private)", "SALARIED_GOVT": "Salaried (government)", "SALARIED_PSU": "Salaried (PSU)",
       "SELF_EMPLOYED_BUSINESS": "Self-employed (business)", "SELF_EMPLOYED_PROFESSIONAL": "Self-employed (professional)", "PENSIONER": "Pensioner"}
REL = {"ETB": "Existing customers", "NTB": "New customers"}
SCORE = {"yes": "With CIBIL", "none": "Without CIBIL"}
JOB_FOLDER = {"SALARIED_PRIVATE": "1 Salaried private", "SALARIED_GOVT": "2 Salaried government", "SALARIED_PSU": "3 Salaried PSU",
              "SELF_EMPLOYED_BUSINESS": "4 Self-employed business", "SELF_EMPLOYED_PROFESSIONAL": "5 Self-employed professional", "PENSIONER": "6 Pensioner"}
OTHER = "7 Other income"
PROBLEMS = ["NAME_VARIANT", "INCOME_MISMATCH", "DOB_MISMATCH", "PAN_TYPO"]
PROBLEM_TEXT = {"NAME_VARIANT": "the name on the PAN card is misspelt", "INCOME_MISMATCH": "the income on the {doc} is 35% higher than the truth",
                "DOB_MISMATCH": "the date of birth on the Aadhaar differs", "PAN_TYPO": "the PAN on the PAN card has a typo"}
AMOUNT, TENURE = 300000, 36
TODAY = date.today()


def months_back(n: int) -> list[date]:
    y, m, out = TODAY.year, TODAY.month, []
    for _ in range(n):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        out.append(date(y, m, 1))
    return sorted(out)


def signed_form(c: dict, e: dict, rel: str, amount: int, tenure: int) -> bytes:
    """A filled and signed personal loan application form: the applicant's details, the loan asked for, the declaration and a signature."""
    import io
    from datetime import date as _date

    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=A4)
    w, h = A4
    pdf.setFont("Helvetica-Bold", 15)
    pdf.drawString(50, h - 60, "Personal Loan Application Form")
    pdf.setFont("Helvetica", 8)
    pdf.drawString(50, h - 74, "Bank of Baroda (demo) - sample form for testing")
    y = h - 110

    def section(title):
        nonlocal y
        pdf.setFont("Helvetica-Bold", 11)
        pdf.drawString(50, y, title)
        pdf.line(50, y - 4, w - 50, y - 4)
        y -= 22

    def row(label, value):
        nonlocal y
        pdf.setFont("Helvetica", 10)
        pdf.drawString(60, y, f"{label}:")
        pdf.drawString(230, y, str(value or "-"))
        y -= 18

    section("1. Applicant")
    row("Applicant name", c["full_name"])
    row("Date of birth", c["date_of_birth"])
    row("PAN", c["pan"])
    row("Mobile", c["mobile"])
    row("Email", c["email"] or "-")
    row("Address", f"{c['address_line']}, {c['city']}, {c['state']} {c['pincode']}")
    row("Customer ID", c["customer_id"] if rel == "ETB" else "New to bank")
    y -= 6
    section("2. Employment")
    row("Employment", JOB.get(e.get("employment_type"), e.get("employment_type")))
    row("Employer / business", e.get("employer_name") or "-")
    row("Designation", e.get("designation") or "-")
    y -= 6
    section("3. Loan")
    row("Loan amount applied for", amount)
    row("Tenure requested", f"{tenure} months")
    row("Purpose", "Personal use")
    y -= 6
    section("4. Declaration")
    pdf.setFont("Helvetica", 9)
    for line in ("I declare that the information given in this form is true and complete, and I authorise the bank to verify it, including",
                 "a credit bureau check. I have read the terms of the loan."):
        pdf.drawString(60, y, line)
        y -= 14
    y -= 10
    row("Signed", "yes")
    row("Place", c["city"])
    row("Date", _date.today().strftime("%d %b %Y"))
    # the signature: the applicant's name in a hand-like slant over the line
    pdf.setFont("Times-BoldItalic", 20)
    pdf.drawString(330, y - 6, c["full_name"])
    pdf.line(320, y - 12, w - 60, y - 12)
    pdf.setFont("Helvetica", 8)
    pdf.drawString(320, y - 24, f"Signature: {c['full_name']}")
    pdf.save()
    return buf.getvalue()


def misspell(name: str) -> str:
    first, *rest = name.split()
    i = max(1, len(first) // 2)
    return " ".join([first[:i] + first[i + 1:], *rest])  # one letter dropped from the first name


def typo(pan: str) -> str:
    return pan[:-1] + ("A" if pan[-1] != "A" else "B")


def invented_pensioners() -> list[dict]:
    """New-to-bank pensioners with a CIBIL score: the bank's data has none, so two people whose PAN has a score in the credit records."""
    out, n = [], 0
    for name, gender, dob, city in (("Sarojini Hegde", "F", "1961-03-14", "Udupi"), ("Ramesh Kamath", "M", "1959-08-22", "Mangaluru")):
        while True:
            n += 1
            pan = f"SYNP9{n:06d}P"
            p = credit_profile.simulate(pan, TODAY.replace(day=1))
            if p["bureau_score"] and p["bureau_score"] >= 680:
                break
        out.append({"customer_id": pan, "bank_relationship": "NTB", "full_name": name, "date_of_birth": dob, "gender": gender,
                    "mobile": f"98450{n:05d}"[-10:], "email": "", "pan": pan, "aadhaar_last4": f"{n * 37 % 10000:04d}", "address_line": "12, Temple Road",
                    "city": city, "state": "Karnataka", "pincode": "576101", "residency_status": "RESIDENT", "score": str(p["bureau_score"]),
                    "employment": {"employment_type": "PENSIONER", "employer_name": "Government of Karnataka (retired)", "designation": "Retired",
                                   "declared_monthly_net": "42000"}})
    return out


def documents(folder: Path, c: dict, e: dict, rel: str, problem: str | None, paid_here: bool) -> tuple[list[str], str]:
    """Writes the customer's documents; returns the files to upload at the enquiry (income proof) and the planted problem as text."""
    job = e["employment_type"]
    net = Decimal(e.get("declared_monthly_net") or "30000").quantize(Decimal("1"))
    high = (net * Decimal("1.35")).quantize(Decimal("1"))
    name, dob, pan = c["full_name"], c["date_of_birth"], c["pan"]
    addr = f"{c['address_line']}, {c['city']}, {c['state']} {c['pincode']}"
    father = f"{name.split()[-1]} (father)"
    (folder / "PAN card.pdf").write_bytes(td.pan_card(misspell(name) if problem == "NAME_VARIANT" else name, father, dob,
                                                      typo(pan) if problem == "PAN_TYPO" else pan))
    shifted = f"{int(dob[:4]) - 2}{dob[4:]}"
    (folder / "Aadhaar (masked).pdf").write_bytes(td.aadhaar(name, shifted if problem == "DOB_MISMATCH" else dob, c.get("gender") or "",
                                                             c.get("aadhaar_last4") or "0000", addr))
    (folder / "Application form (signed).pdf").write_bytes(signed_form(c, e, rel, AMOUNT, TENURE))
    six, income_files, doc = months_back(6), [], ""
    bank = "Bank of Baroda" if paid_here else "Canara Bank"
    account = f"{'ACC' if paid_here else 'CNRB'}-{abs(hash(c['customer_id'])) % 10**8:08d}"
    if job.startswith("SALARIED"):
        employer = e.get("employer_name") or "Employer"
        for m in months_back(3):
            f = f"Salary slip {m:%Y-%m}.pdf"
            (folder / f).write_bytes(td.salary_slip(name, employer, e.get("designation") or "Staff", m, high if problem == "INCOME_MISMATCH" else net))
            income_files.append(f)
        doc = "salary slips"
        (folder / "Bank statement (6 months).pdf").write_bytes(td.bank_statement(name, bank, account, six, net, f"NEFT/SALARY/{employer.upper()}", c["customer_id"]))
        income_files.append("Bank statement (6 months).pdf")
    elif job.startswith("SELF_EMPLOYED"):
        kind = "BUSINESS" if job.endswith("BUSINESS") else "PROFESSIONAL"
        yearly = net * 12 * Decimal("1.15")
        for ay, factor in (("2025-26", Decimal("0.92")), ("2026-27", Decimal(1))):
            gross = (yearly * factor * (Decimal("1.35") if problem == "INCOME_MISMATCH" else 1)).quantize(Decimal("1"))
            f = f"ITR FY {int(ay[:4]) - 1}-{ay[2:4]}.pdf"  # named by the year the income was earned
            (folder / f).write_bytes(td.itr(name, pan, ay, gross, kind))
            income_files.append(f)
        doc = "income tax returns"
        (folder / "Bank statement (6 months).pdf").write_bytes(td.bank_statement(name, bank, account, six, net, "", c["customer_id"], business=True))
        income_files.append("Bank statement (6 months).pdf")
        biz = e.get("employer_name") or f"{name.split()[-1]} Enterprises"
        if kind == "BUSINESS":  # a registered business: Udyam registration with its GSTIN
            (folder / "Business proof (registration).pdf").write_bytes(td.certificate("Udyam Registration Certificate", [
                ("Name of enterprise", biz), ("Udyam registration number", f"UDYAM-KR-03-{abs(hash(biz)) % 10**7:07d}"),
                ("GSTIN", f"29{pan[:10]}1Z{abs(hash(pan)) % 10}"), ("Proprietor", name), ("Address", addr[:55])]))
        else:  # a professional: registration with their council or institute
            (folder / "Business proof (professional registration).pdf").write_bytes(td.certificate("Certificate of Practice", [
                ("Name", name), ("Profession", e.get("designation") or "Consultant"), ("Registration number", f"REG/KA/{abs(hash(name)) % 10**6:06d}"),
                ("Practice", biz), ("Address", addr[:55])]))
    else:
        (folder / "Pension payment order.pdf").write_bytes(td.certificate("Pension Payment Order", [
            ("Pensioner", name), ("PPO number", f"PPO-{abs(hash(c['customer_id'])) % 10**8:08d}"),
            ("Monthly pension (Rs)", f"{high if problem == 'INCOME_MISMATCH' else net:,}"), ("Paying bank", bank)]))
        doc = "pension payment order"
        (folder / "Bank statement (6 months).pdf").write_bytes(td.bank_statement(name, bank, account, six, net, "PENSION CREDIT PPO", c["customer_id"]))
        income_files.append("Bank statement (6 months).pdf")
    return income_files, (PROBLEM_TEXT[problem].format(doc=doc) if problem else "")


def readme(folder: Path, c: dict, e: dict, rel: str, score: str, files: list[str], problem_text: str, st: dict | None) -> None:
    job = e["employment_type"]
    how = ([f"Search the customer ID: **{c['customer_id']}** (type the last digits, e.g. {int(c['customer_id'][-4:])})"] if rel == "ETB" else [
        "Click 'Not a customer? Register a new applicant' and enter:", "", "| Field | Value |", "|---|---|", f"| PAN | {c['pan']} |",
        f"| Full name | {c['full_name']} |", f"| Date of birth | {c['date_of_birth']} |", f"| Gender | {c.get('gender') or 'Not stated'} |",
        f"| Mobile | {c['mobile']} |", f"| Email | {c.get('email') or '(leave empty)'} |", f"| Residency | Resident |", f"| Employment | {JOB[job]} |"])
    salary = []
    if rel == "ETB" and st is not None:
        salary = [f"Salary paid into this Bank of Baroda account: **Yes** - {st['payer']}, about {st['average']:,} a month. Tick it, enter a declared "
                  f"income (try {st['average']:,} to see it match, or {int(st['average'] * 14 // 10):,} to see it differ) and check it.", ""] if st["average"] else [
                  "Salary paid into this Bank of Baroda account: **No** - leave the tick off (ticking it shows that no salary is paid into this bank).", ""]
    rest = ["signed application form", "PAN card", "Aadhaar"] + (["business proof (registration certificate)"] if job.startswith("SELF") else ["pension payment order"] if job == "PENSIONER" else [])
    (folder / "README.md").write_text("\n".join([
        f"# {c['full_name']}", "", f"{REL[rel][:-1]} · {JOB[job]} · {e.get('employer_name') or ''}", "",
        "## 1. Who is asking", "", *how, "", "## 2. Loan", "", f"Amount **{AMOUNT}**, tenure **{TENURE}** months (as on the signed application form).", "",
        "## 3. CIBIL score check", "", f"Expected score: **{score}**" + (" - below 650, so not eligible" if score.isdigit() and int(score) < 650 else ""), "",
        "## 4. Income proof", "", *salary, "Upload: " + ", ".join(files) + ".", "",
        "## Application (after converting)", "", "Upload the rest against the checklist: " + ", ".join(rest) + ".", "",
        *([f"## Planted problem", "", f"- {problem_text}", ""] if problem_text else ["## Documents", "", "All proper: every value matches the bank's records.", ""]),
        f"Monthly income on record: {int(float(e.get('declared_monthly_net') or 0)):,}", ""]), encoding="utf-8")


def main() -> int:
    load = lambda ds, n: list(csv.DictReader(open(OUT / ds / f"{n}.csv", encoding="utf-8")))  # noqa: E731
    cust = {r["customer_id"]: r for r in load("lh_raw", "customers")}
    emp = {r["customer_id"]: r for r in load("lh_raw", "employment") if r["is_current"] == "true"}
    bureau = {r["customer_id"]: r for r in load("lh_raw", "bureau_profiles")}
    if DEST.exists():
        shutil.rmtree(DEST, ignore_errors=True)  # a file open in a viewer stays; everything else is rebuilt
    index, n_problem, conn = [], 0, connect()
    for rel in REL:
        for sc in SCORE:
            base = DEST / REL[rel] / SCORE[sc]
            (base / OTHER).mkdir(parents=True, exist_ok=True)
            (base / OTHER / "README.md").write_text(
                "# Other income\n\nThe app has six employment types, so there is no separate customer here. Someone living on other income (rent, "
                "freelance work, agriculture, interest) is registered as Self-employed (professional) and proves the income with income tax returns "
                "for the last 2 years or a 6-month bank statement: use the folder 5 Self-employed professional.\n", encoding="utf-8")
            for job, jf in JOB_FOLDER.items():
                (base / jf).mkdir(parents=True, exist_ok=True)
                pool = [cid for cid in sorted(cust) if cust[cid]["bank_relationship"] == rel and emp.get(cid, {}).get("employment_type") == job
                        and (bool(bureau.get(cid, {}).get("score")) == (sc == "yes")) and (sc == "none" or int(bureau[cid]["score"]) >= 650)]
                people = [cust[cid] | {"score": bureau.get(cid, {}).get("score") or "", "employment": emp[cid]} for cid in pool[:2]]
                if len(people) < 2 and rel == "NTB" and job == "PENSIONER" and sc == "yes":
                    people = invented_pensioners()
                if len(people) < 2:
                    (base / jf / "README.md").write_text(f"# {JOB[job]}\n\nThe bank's data has no existing customer of this kind with a CIBIL score: "
                                                         "an existing customer must be in the bank's records, so none can be made up.\n", encoding="utf-8")
                    print(f"  none: {REL[rel]} / {SCORE[sc]} / {JOB[job]}")
                    continue
                for c, problem in ((people[0], None), (people[1], PROBLEMS[n_problem % len(PROBLEMS)])):
                    n_problem += problem is not None
                    e = c["employment"]
                    st = bank_statement.summary(bank_statement.last_months(conn, c["customer_id"], TODAY)) if rel == "ETB" else None
                    paid_here = bool(st and st["average"])
                    label = "Proper documents" if problem is None else "Documents with a problem"
                    folder = base / jf / f"{label} - {c['full_name']} {c['customer_id'] if rel == 'ETB' else c['pan']}"
                    folder.mkdir(parents=True, exist_ok=True)
                    files, problem_text = documents(folder, c, e, rel, problem, paid_here)
                    score = c["score"] or "-1 (no credit history)"
                    readme(folder, c, e, rel, score, files, problem_text, st)
                    index.append(f"| {REL[rel]} | {SCORE[sc]} | {JOB[job]} | {label} | {score} | {c['customer_id'] if rel == 'ETB' else c['pan']} | {c['full_name']} |"
                                 + (f" {problem_text} |" if problem_text else " |"))
    conn.close()
    (DEST / "README.md").write_text("\n".join([
        "# Test data", "", "Existing customers and New customers; inside each, With CIBIL and Without CIBIL; inside those, one folder per kind of income, "
        "and in each two customers: one with proper documents and one with a planted problem. Each customer's README says how to start the "
        "enquiry, the CIBIL score to expect and which files to upload where.", "",
        "| Customer | CIBIL | Job | Documents | Score | Search by / PAN | Name | Problem |", "|---|---|---|---|---|---|---|---|", *index, ""]), encoding="utf-8")
    print(f"wrote {len(index)} customers to {DEST}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
