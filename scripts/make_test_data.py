"""Build the folder "test data": one sub-folder per kind of customer, with everything needed to run an enquiry and an application by hand.

    backend/.venv/Scripts/python scripts/make_test_data.py

Customers and documents come from the generated dataset (data/out), so every name, date of birth, PAN and income matches the bank's records
and the credit records. Covers existing and new-to-bank customers, every job type, with and without a CIBIL score, one below the minimum
score and one with deliberately mismatched documents. The application form, photograph, business proof and pension order are drawn here.
"""

import csv
import json
import shutil
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "out"
DEST = ROOT / "test data"
sys.path.insert(0, str(ROOT / "scripts"))
from seed_demo import application_form, certificate, extra_documents, photograph  # noqa: E402

sys.path.insert(0, str(ROOT / "backend"))
from datetime import date  # noqa: E402

from app import bank_statement  # noqa: E402
from app.db import connect  # noqa: E402

JOB = {"SALARIED_PRIVATE": "Salaried (private)", "SALARIED_GOVT": "Salaried (government)", "SALARIED_PSU": "Salaried (PSU)",
       "SELF_EMPLOYED_BUSINESS": "Self-employed (business)", "SELF_EMPLOYED_PROFESSIONAL": "Self-employed (professional)", "PENSIONER": "Pensioner"}
NAMES = {"PAN_CARD": "PAN card", "AADHAAR_MASKED": "Aadhaar (masked)", "SALARY_SLIP": "Salary slip", "ITR": "Income tax return", "BANK_STATEMENT": "Bank statement"}
PROBLEM = {"NAME_VARIANT": "the name is spelled differently", "INCOME_MISMATCH": "the income differs from the bank's records",
           "DOB_MISMATCH": "the date of birth differs", "PAN_TYPO": "the PAN has a typo"}
QUALITY = {"SKEWED": "tilted scan", "LOW_RES": "low-resolution scan", "SCANNED_NOISE": "noisy scan"}

# (folder, relationship, job, score: "yes" | "none" | "low", wants a planted problem)
CASES = [
    ("Existing - Salaried private - with CIBIL", "ETB", "SALARIED_PRIVATE", "yes", False),
    ("Existing - Salaried private - no CIBIL", "ETB", "SALARIED_PRIVATE", "none", False),
    ("Existing - Salaried government - with CIBIL", "ETB", "SALARIED_GOVT", "yes", False),
    ("Existing - Salaried PSU - with CIBIL", "ETB", "SALARIED_PSU", "yes", None),
    ("Existing - Self-employed business - with CIBIL", "ETB", "SELF_EMPLOYED_BUSINESS", "yes", False),
    ("Existing - Self-employed professional - no CIBIL", "ETB", "SELF_EMPLOYED_PROFESSIONAL", "none", False),
    ("Existing - Pensioner - no CIBIL", "ETB", "PENSIONER", "none", False),
    ("Existing - Salaried private - documents with problems", "ETB", "SALARIED_PRIVATE", "yes", True),
    ("New - Salaried private - with CIBIL", "NTB", "SALARIED_PRIVATE", "yes", False),
    ("New - Salaried government - no CIBIL", "NTB", "SALARIED_GOVT", "none", False),
    ("New - Salaried PSU - with CIBIL", "NTB", "SALARIED_PSU", "yes", None),
    ("New - Self-employed business - low CIBIL (not eligible)", "NTB", "SELF_EMPLOYED_BUSINESS", "low", None),
    ("New - Self-employed professional - with CIBIL", "NTB", "SELF_EMPLOYED_PROFESSIONAL", "yes", None),
    ("New - Pensioner - no CIBIL", "NTB", "PENSIONER", "none", False),
]


def rows(ds: str, name: str) -> list[dict]:
    return list(csv.DictReader(open(OUT / ds / f"{name}.csv", encoding="utf-8")))


def main() -> int:
    cust = {r["customer_id"]: r for r in rows("lh_raw", "customers")}
    emp = {r["customer_id"]: r for r in rows("lh_raw", "employment") if r["is_current"] == "true"}
    bureau = {r["customer_id"]: r for r in rows("lh_raw", "bureau_profiles")}
    docs = defaultdict(list)
    for d in rows("lh_truth", "documents_truth"):
        docs[d["customer_id"]].append(d)
    if DEST.exists():
        shutil.rmtree(DEST)
    DEST.mkdir()
    used, index = set(), []
    for n, (title, rel, job, score_kind, problem) in enumerate(CASES, 1):
        def fits(cid):
            c, b = cust[cid], bureau.get(cid, {})
            s = int(b["score"]) if b.get("score") else None
            ok_score = {"yes": s is not None and s >= 650, "none": s is None, "low": s is not None and s < 650}[score_kind]
            planted = any(d["injected_discrepancy"] != "NONE" for d in docs[cid])
            return (cid not in used and c["bank_relationship"] == rel and emp.get(cid, {}).get("employment_type") == job and ok_score
                    and (problem is None or planted == problem))
        pick = next((cid for cid in sorted(docs) if fits(cid)), None)
        if pick is None:
            print(f"  skipped (no such customer in the dataset): {title}")
            continue
        used.add(pick)
        c, e, b = cust[pick], emp[pick], bureau.get(pick, {})
        score = b.get("score") or "-1 (no credit history)"
        folder = DEST / f"{n:02d} {title}"
        folder.mkdir()
        notes = []
        for d in sorted(docs[pick], key=lambda d: d["doc_type"]):
            label = NAMES[d["doc_type"]] + (f" {d['period']}" if d["period"] else "")
            name = f"{label}{Path(d['file_name']).suffix}"
            shutil.copyfile(OUT / "documents" / d["file_name"], folder / name)
            bits = [QUALITY[d["quality"]]] if d["quality"] in QUALITY else []
            if d["injected_discrepancy"] != "NONE":
                bits.append(f"planted problem: {PROBLEM.get(d['injected_discrepancy'], d['injected_discrepancy'].lower())}")
            if bits:
                notes.append(f"- {name}: {', '.join(bits)}")
        amount = 300000
        (folder / "Application form.pdf").write_bytes(application_form(c["full_name"], amount, 36))
        (folder / "Photograph.png").write_bytes(photograph(c["full_name"]))
        full = c | {"employer_name": e.get("employer_name"), "declared_monthly_net": e.get("declared_monthly_net")}
        for req, _, fname, data, _ in extra_documents(full, pick, {"BUSINESS_PROOF", "PENSION_PROOF"} & ({"BUSINESS_PROOF"} if job.startswith("SELF") else
                                                                                                      {"PENSION_PROOF"} if job == "PENSIONER" else set()), set()):
            (folder / {"BUSINESS_PROOF": "Business proof.pdf", "PENSION_PROOF": "Pension payment order.pdf"}[req]).write_bytes(data)
        how = ([f"Search the customer ID: **{pick}** (type the last digits, e.g. {int(pick[-4:])})"] if rel == "ETB" else [
            "Click 'Not a customer? Register a new applicant' and enter:", "",
            "| Field | Value |", "|---|---|", f"| PAN | {c['pan']} |", f"| Full name | {c['full_name']} |", f"| Date of birth | {c['date_of_birth']} |",
            f"| Gender | {c['gender'] or 'Not stated'} |", f"| Mobile | {c['mobile']} |", f"| Email | {c['email'] or '(leave empty)'} |",
            f"| Residency | {'Non-resident (NRI)' if c['residency_status'] == 'NRI' else 'Resident'} |", f"| Employment | {JOB[job]} |"])
        paid_here = None
        if rel == "ETB":
            with connect() as conn:
                st = bank_statement.summary(bank_statement.last_months(conn, pick, date.today()))
            paid_here = (f"**Yes** - {st['payer']}, about {st['average']:,} a month. Tick 'Salary is credited to this Bank of Baroda account', enter a declared "
                         f"income (try {st['average']:,} to see it match, or {int(st['average'] * 14 // 10):,} to see it differ) and check it."
                         if st["average"] else "**No** - leave the tick off (ticking it shows that no salary is paid into this bank).")
        income_doc = "income tax return" if any(d["doc_type"] == "ITR" for d in docs[pick]) else "salary slip and bank statement"
        (folder / "README.md").write_text("\n".join([
            f"# {title}", "", f"**{c['full_name']}** · {JOB[job]} · {e.get('employer_name') or ''}", "",
            "## 1. Who is asking", "", *how, "",
            "## 2. Loan", "", f"Amount {amount:,}, tenure 36 months (any values work).", "",
            "## 3. CIBIL score check", "", f"Expected score: **{score}**" + (" - below 650, so not eligible" if score_kind == "low" else ""), "",
            "## 4. Income proof", "", *([f"Salary paid into this Bank of Baroda account: {paid_here}", ""] if paid_here else []),
            f"Upload the {income_doc} from this folder.", "",
            "## Application (after converting)", "", "Upload the remaining files here against the checklist: PAN card, Aadhaar, photograph, application form"
            + (", business proof" if job.startswith("SELF") else ", pension payment order" if job == "PENSIONER" else "") + ".", "",
            *(["## Things to notice", "", *notes, ""] if notes else []),
            f"Monthly income on record: {int(float(e.get('declared_monthly_net') or 0)):,}", ""]), encoding="utf-8")
        index.append(f"| {n:02d} | {'Existing' if rel == 'ETB' else 'New to bank'} | {JOB[job]} | {score} | {pick if rel == 'ETB' else c['pan']} | {c['full_name']} |")
        print(f"  {n:02d} {title}: {pick} {c['full_name']} score {score}")
    (DEST / "README.md").write_text("\n".join([
        "# Test data", "", "One folder per kind of customer. Each folder's README says how to start the enquiry, the CIBIL score to expect, "
        "and which files to upload where. Every document matches the bank's and the credit records for that person.", "",
        "| # | Customer | Job | CIBIL | Search by / PAN | Name |", "|---|---|---|---|---|---|", *index, ""]), encoding="utf-8")
    print(f"wrote {DEST}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
