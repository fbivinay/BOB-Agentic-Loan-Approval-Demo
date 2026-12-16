"""Draft / Loan Enquiry. The Loan Officer looks up an existing customer (or registers a new one), gets indicative figures and the
missing-documents list, saves the draft, comes back to it, and only on an explicit, confirmed request turns it into an application.

A draft never triggers a bureau check, document verification, AI assessment or the approval workflow: it touches only the applicants and
enquiries tables, plus the application and its requested terms at the moment of conversion.
"""

import json
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, model_validator

from app import bank_statement, income_proof, jobs, progress
from app.auth import Staff, require_any_permission, require_permission
from app.config import settings
from app.db import get_conn, staff_tx
from app.lakehouse import get_lakehouse
from app.storage import MAX_BYTES, get_storage, sniff
from app.policy import indicative, ruleset

router = APIRouter(tags=["enquiries"])
TOKEN = r"^[A-Za-z0-9-]{8,64}$"  # the page's name for one upload or conversion, to poll its live steps (app/progress.py)
PAN_LOOKUPS_PER_DAY = 100  # per member of staff: enough for a branch's day, not for harvesting the records
MAX_INCOME_DOCUMENTS = 12  # ITRs for 2 years, slips for 3 months, statements: room for all, not for a flood
EXTENSIONS_OF = {"pdf": {"pdf"}, "png": {"png"}, "jpg": {"jpg", "jpeg"}}  # a file name must match what its bytes are
SCHEME = "baroda_personal_loan"
EMPLOYMENT = Literal["SALARIED_PRIVATE", "SALARIED_GOVT", "SALARIED_PSU", "SELF_EMPLOYED_PROFESSIONAL", "SELF_EMPLOYED_BUSINESS", "PENSIONER"]
HISTORY = Literal["ESTABLISHED", "LIMITED", "NONE", "UNKNOWN"]


def get_today() -> date:
    return date.today()


class NewApplicant(BaseModel):
    full_name: str = Field(min_length=2, max_length=120, pattern=r"^[A-Za-z][A-Za-z .'-]+$")
    date_of_birth: date
    gender: Literal["M", "F", "O"] | None = None
    mobile: str = Field(pattern=r"^[6-9]\d{9}$")
    email: str | None = Field(default=None, max_length=200, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    pan: str = Field(pattern=r"^(SYNP\d{7}[A-Z]|[A-Z]{5}\d{4}[A-Z])$",
                     description="required: the credit check is the first step of an enquiry. The synthetic SYNP form, or a real PAN when testing")
    residency_status: Literal["RESIDENT", "NRI"] = "RESIDENT"
    employment_type: EMPLOYMENT


class EnquiryCreate(BaseModel):
    customer_id: str | None = Field(default=None, pattern=r"^BOB-C\d{4}$")
    applicant: NewApplicant | None = None
    # what used to be declared (income, EMIs to other lenders, credit history) is no longer asked: the CIBIL check gives the EMIs and the
    # history, and the income comes from the ITR, salary slips or bank statement at assessment
    requested_amount: Decimal = Field(gt=0, le=Decimal("10000000"), max_digits=12, decimal_places=2)
    requested_tenure_months: int = Field(ge=1, le=360)
    documents_available: list[str] = Field(default_factory=list, max_length=20)
    income_credited_here: bool = Field(default=False, description="existing customer only: staff confirm the income is credited to this Bank of Baroda account")
    declared_net_income: Decimal | None = Field(default=None, gt=0, le=Decimal("100000000"), max_digits=12, decimal_places=2,
                                                description="with the tick only: the income the customer declares, checked against this bank's statement")

    @model_validator(mode="after")
    def one_person(self):
        if (self.customer_id is None) == (self.applicant is None):
            raise ValueError("give either customer_id (existing customer) or applicant (new customer), not both")
        return self


class EnquiryUpdate(BaseModel):
    expected_version: int
    requested_amount: Decimal | None = Field(default=None, gt=0, le=Decimal("10000000"), max_digits=12, decimal_places=2)
    requested_tenure_months: int | None = Field(default=None, ge=1, le=360)
    documents_available: list[str] | None = Field(default=None, max_length=20)
    income_credited_here: bool | None = None
    declared_net_income: Decimal | None = Field(default=None, gt=0, le=Decimal("100000000"), max_digits=12, decimal_places=2)


class Convert(BaseModel):
    expected_version: int
    confirm: Literal[True]


class PassProblem(BaseModel):
    doc_id: UUID | None = Field(default=None, description="the flagged document; none for the income difference across documents")
    text: str | None = Field(default=None, max_length=500, description="the income difference being passed, as shown")
    note: str = Field(min_length=10, max_length=1000, description="what the person checked, kept with the record")


class Recheck(BaseModel):
    expected_version: int


class IncomeCheck(BaseModel):
    customer_id: str = Field(pattern=r"^BOB-C\d{4}$")
    declared_net_income: Decimal | None = Field(default=None, gt=0, le=Decimal("100000000"), max_digits=12, decimal_places=2)


class CreditPreview(BaseModel):
    """Whose CIBIL score to check on the new enquiry form: an existing customer by ID, a new one by PAN and date of birth."""
    customer_id: str | None = Field(default=None, pattern=r"^BOB-C\d{4}$")
    pan: str | None = Field(default=None, pattern=r"^(SYNP\d{7}[A-Z]|[A-Z]{5}\d{4}[A-Z])$")
    date_of_birth: date | None = None

    @model_validator(mode="after")
    def who(self):
        if not self.customer_id and not (self.pan and self.date_of_birth):
            raise ValueError("give the customer ID, or the PAN and date of birth of a new customer")
        return self


class Close(BaseModel):
    expected_version: int
    reason: str = Field(min_length=5, max_length=500)


# ---------------------------------------------------------------- helpers
def active_rule_set(conn) -> ruleset.RuleSet:
    row = conn.execute("SELECT content FROM policy_rule_sets WHERE scheme = %s AND status = 'ACTIVE'", (SCHEME,)).fetchone()
    if row is None:
        raise HTTPException(503, "No active policy rule set. A Branch Manager must activate one (scripts/activate_rule_set.py).")
    return ruleset.validate(row["content"])


def bank_facts(c: dict) -> dict:
    """What the bank's own records say, kept with the draft so it can be recomputed later without another lookup."""
    se = str(c["employment_type"]).startswith("SELF_EMPLOYED")
    observed = c.get("avg_business_receipts_6m") if se else c.get("avg_salary_credit_6m")
    months = c.get("business_receipt_months_6m") if se else c.get("salary_credit_months_6m")
    return {"bob_emi_total": str(c.get("bob_emi_total") or 0), "observed_income": None if observed is None else str(observed),
            "observed_income_months": months, "kyc_current": c.get("kyc_status") == "VERIFIED",
            "kyc_status": c.get("kyc_status"), "home_branch_name": c.get("home_branch_name"), "customer_since": str(c.get("customer_since"))}


def credit_check(conn, lakehouse, today: date, *, customer_id: str | None = None, pan: str | None = None, date_of_birth=None) -> dict | None:
    """This month's credit profile for the applicant's PAN, the same one the formal assessment will read (credit_profile: one per PAN
    per month, created on first use). None when no check can be made: a new-to-bank person without a PAN, a PAN whose bureau record
    belongs to someone with another date of birth, or the records being unreachable (the enquiry is still saved, without a score)."""
    from app import credit_profile

    try:
        record = lakehouse.credit_record(customer_id=customer_id) if customer_id else lakehouse.credit_record(pan=pan) if pan else None
        pan = pan or (record or {}).get("pan")
        if not pan:
            return None
        if record is not None and date_of_birth is not None and str(record.get("date_of_birth")) != str(date_of_birth):
            return None  # someone else's PAN: no profile is read or created for it
        p = credit_profile.get_or_create(conn, pan, today, record)
    except Exception:  # noqa: BLE001  the lakehouse or bureau stand-in is unreachable: the enquiry goes on without a score
        return None
    return {"score": p["score"], "history_status": p["history_status"], "source": p["source"], "period_start": p["period_start"],
            "checked_on": today.isoformat(), "emi_total": str((p["profile"] or {}).get("total_monthly_obligations") or 0)}


def with_statement(conn, inputs: dict, customer_id: str | None, rs, today: date) -> dict:
    """An existing customer's own statement decides what the bank sees paid in (the last 6 months), and, when the income is said to be
    credited here, the declared income is checked against it."""
    if not customer_id:
        return inputs
    s = bank_statement.summary(bank_statement.last_months(conn, customer_id, today))
    facts = (inputs.get("bank_facts") or {}) | {"observed_income": str(s["average"]) if s["average"] is not None else None,
                                                "observed_income_months": s["months_with_income"]}
    declared = Decimal(inputs["declared_net_income"]) if inputs.get("declared_net_income") else None
    tolerance = rs.param("income.evidence_tolerance_percent", "ETB_EST").value
    check = bank_statement.check(declared, s, tolerance) if inputs.get("income_credited_here") else None
    return inputs | {"bank_facts": facts, "income_check": check}


HISTORY_OF = {"ESTABLISHED": "ESTABLISHED", "THIN": "LIMITED", "NO_HISTORY": "NONE"}


def with_credit(inputs: dict, credit: dict | None) -> dict:
    """The enquiry's inputs with the credit check: the EMIs to other lenders and the credit history come from the report, not from the
    customer. An existing customer's Bank of Baroda EMIs are counted separately (bank_facts), so they are taken out of the report's total."""
    out = dict(inputs) | {"credit": credit}
    if credit is not None:
        bob = Decimal((inputs.get("bank_facts") or {}).get("bob_emi_total") or 0)
        out["other_lender_emi"] = str(max(Decimal(0), Decimal(credit.get("emi_total") or 0) - bob))
        out["declared_credit_history"] = HISTORY_OF.get(credit.get("history_status"), "UNKNOWN")
    return out


def credit_for(conn, lakehouse, today: date, row: dict) -> dict | None:
    """The credit check for a saved applicant: an existing customer by customer ID, anyone else by PAN and date of birth."""
    if row["bank_relationship"] == "ETB" and row.get("customer_id"):
        return credit_check(conn, lakehouse, today, customer_id=row["customer_id"])
    return credit_check(conn, lakehouse, today, pan=row.get("pan"), date_of_birth=row.get("date_of_birth"))


def known_codes(rs) -> set[str]:
    return {d["code"] for d in rs.param("documents.required", "ETB_EST").value}


def with_documents(inputs: dict, docs: list[dict]) -> dict:
    """The enquiry's inputs with the income its documents show, and whether they disagree (then the lower income is used)."""
    income, source = income_proof.document_income(docs)
    return dict(inputs) | {"document_income": str(income) if income is not None else None, "document_income_source": source,
                           "income_mismatch": bool(income_proof.open_mismatches(docs))}


def income_of(inputs: dict) -> Decimal | None:
    """The declared income, else the documents'; the lower of the two while the documents disagree."""
    declared, read = (Decimal(inputs.get(k) or 0) or None for k in ("declared_net_income", "document_income"))
    return min(declared, read) if declared and read and inputs.get("income_mismatch") else declared or read


def compute(rs, applicant: dict, inputs: dict, today: date) -> dict:
    est = _compute(rs, applicant, inputs, today)
    est["income_check"] = inputs.get("income_check")
    if not inputs.get("declared_net_income") and inputs.get("document_income"):
        est["notes"].insert(0, f"Income read by AI from the {inputs['document_income_source'].lower()}: {Decimal(inputs['document_income']):,.0f} a month. "
                               "It is checked against the document at the application.")
    if inputs.get("income_mismatch"):
        est["notes"].append("The income documents do not match, so the lower income is used until someone checks them.")
    return est


def _compute(rs, applicant: dict, inputs: dict, today: date) -> dict:
    f = inputs.get("bank_facts") or {}
    unknown = set(inputs["documents_available"]) - known_codes(rs)
    if unknown:
        raise HTTPException(422, f"unknown document codes: {sorted(unknown)}")
    est = indicative.estimate(rs, indicative.EnquiryInput(
        bank_relationship=applicant["bank_relationship"], declared_credit_history=inputs["declared_credit_history"],
        date_of_birth=applicant["date_of_birth"], employment_type=applicant["employment_type"], declared_net_income=income_of(inputs),
        other_lender_emi=Decimal(inputs.get("other_lender_emi") or 0), requested_amount=Decimal(inputs["requested_amount"]), requested_tenure_months=int(inputs["requested_tenure_months"]),
        as_of=today, bob_emi_total=Decimal(f["bob_emi_total"]) if f else None, observed_income=Decimal(f["observed_income"]) if f.get("observed_income") else None,
        observed_income_months=f.get("observed_income_months"), kyc_current=bool(f.get("kyc_current")),
        income_at_bob=applicant["bank_relationship"] == "ETB" and bool(inputs.get("income_credited_here")),
        is_staff=bool(applicant["is_staff"]), is_nri=applicant["residency_status"] == "NRI", documents_available=frozenset(inputs["documents_available"]),
        credit=inputs.get("credit")))
    est["inputs"] = inputs
    return est


def load(conn, enquiry_id: UUID) -> dict:
    with conn.pipeline():  # both reads in one round trip to the database: sent together, then read once the block ends
        row = conn.execute("SELECT e.*, a.customer_id, a.bank_relationship, a.full_name, a.date_of_birth, a.mobile, a.pan, a.employment_type, a.is_staff, "
                           "a.residency_status FROM enquiries e JOIN applicants a ON a.id = e.applicant_id WHERE e.id = %s", (enquiry_id,))
        # a removed document stays on record (rows are never deleted) but counts nowhere; one row per file: the same file uploaded again (e.g. to retry a reading) replaces the earlier one on screen and in the figures
        docs = conn.execute("SELECT * FROM (SELECT DISTINCT ON (sha256) * FROM enquiry_documents WHERE enquiry_id = %s "
                            "AND NOT coalesce(reading ? 'removed', false) ORDER BY sha256, uploaded_at DESC) d ORDER BY uploaded_at", (enquiry_id,))
    row = row.fetchone()
    if row is None:
        raise HTTPException(404, "Enquiry not found")
    row["income_documents"] = docs.fetchall()
    return row


def view(row: dict) -> dict:
    return {"id": str(row["id"]), "reference": row["reference"], "status": row["status"], "version": row["version"],
            "applicant": {"customer_id": row["customer_id"], "relationship": row["bank_relationship"], "full_name": row["full_name"], "mobile": row["mobile"],
                          "employment_type": row["employment_type"]},
            "requested_amount": str(row["requested_amount"]), "requested_tenure_months": row["requested_tenure_months"],
            "indicative": row["indicative"], "documents": row["docs_checklist"],
            "converted_application_id": str(row["converted_application_id"]) if row["converted_application_id"] else None,
            "income_documents": [{"id": str(d["id"]), "doc_type": d["doc_type"], "original_name": d["original_name"], "uploaded_at": d["uploaded_at"].isoformat(),
                                  "reading": d["reading"], "carried": d["carried_to_document_id"] is not None} for d in row.get("income_documents", [])],
            # every problem the documents show that no one has passed yet (each document's own, and the income across them), and those passed
            **dict(zip(("problem_items", "passed_items"), income_proof.problem_items(row.get("income_documents", [])))),
            "document_problems": [f"{p['kind']}: {p['text']}" if p["doc_id"] else p["text"]
                                  for p in income_proof.problem_items(row.get("income_documents", []))[0]],
            "missing_id": income_proof.missing_id(row.get("income_documents", []), row["employment_type"]),
            "created_at": row["created_at"].isoformat(), "updated_at": row["updated_at"].isoformat()}


# ---------------------------------------------------------------- endpoints
@router.get("/customers/search")
def search_customers(q: str = Query(min_length=3, max_length=60), staff: Staff = Depends(require_permission("enquiry.manage")), lakehouse=Depends(get_lakehouse)):
    from app.lakehouse import classify

    try:
        classify(q)  # only a malformed search term is the caller's problem (422, with guidance)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    try:
        rows = lakehouse.search(q)
    except Exception as e:  # noqa: BLE001  the lakehouse is unreachable or misconfigured: say so plainly, without internal detail
        raise HTTPException(503, f"Bank records are unavailable right now ({type(e).__name__}); try again shortly") from None
    return {"query": q, "results": [{k: (str(v) if isinstance(v, (date, Decimal)) else v) for k, v in r.items()} for r in rows]}


@router.get("/customers/pan")
def pan_lookup(pan: str = Query(pattern=r"^(SYNP\d{7}[A-Z]|[A-Z]{5}\d{4}[A-Z])$"), staff: Staff = Depends(require_permission("enquiry.manage")),
               lakehouse=Depends(get_lakehouse), conn=Depends(get_conn)):
    """A new applicant's details from the PAN records (as a PAN verification and the credit records would give them), to fill the form.
    Someone who already banks here is found by customer ID instead. Every lookup is audited, and each member of staff has a daily limit."""
    with staff_tx(conn, staff.user_id, staff.role):
        if not conn.execute("SELECT take_budget(%s, %s) AS ok", (f"pan_lookup:staff:{staff.user_id}", PAN_LOOKUPS_PER_DAY)).fetchone()["ok"]:
            raise HTTPException(429, f"The daily limit of {PAN_LOOKUPS_PER_DAY} PAN lookups has been reached; enter the details by hand")
        conn.execute("SELECT audit_write('STAFF', %s, %s, 'PAN_LOOKUP', 'applicants', %s, NULL, NULL, NULL, NULL)", (staff.user_id, staff.role, pan))
    try:
        r = lakehouse.credit_record(pan=pan)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"The PAN records are unavailable right now ({type(e).__name__}); enter the details by hand") from None
    if r is None:
        raise HTTPException(404, "No record for this PAN: enter the details by hand")
    if r.get("bank_relationship") == "ETB":
        return {"existing_customer_id": r["customer_id"]}
    return {k: (str(r[k]) if r.get(k) is not None else None) for k in ("full_name", "date_of_birth", "gender", "mobile", "email", "residency_status", "employment_type")}


@router.get("/customers/suggest")
def suggest_customers(q: str = Query(min_length=2, max_length=20), staff: Staff = Depends(require_permission("enquiry.manage")),
                      lakehouse=Depends(get_lakehouse)):
    """Existing customers whose customer ID begins with what has been typed, for suggestions while typing (two characters or more)."""
    try:
        rows = lakehouse.suggest(q)
    except Exception as e:  # noqa: BLE001  the lakehouse is unreachable or misconfigured: say so plainly, without internal detail
        raise HTTPException(503, f"Bank records are unavailable right now ({type(e).__name__}); try again shortly") from None
    return {"query": q, "results": [{k: (str(v) if isinstance(v, (date, Decimal)) else v) for k, v in r.items()} for r in rows]}


@router.post("/enquiries/income-check")
def check_declared_income(body: IncomeCheck, staff: Staff = Depends(require_permission("enquiry.manage")), conn=Depends(get_conn),
                          today: date = Depends(get_today)):
    """Section 4, salary credited here: the declared monthly income against the last 6 months of this bank's statement."""
    rs = active_rule_set(conn)
    s = bank_statement.summary(bank_statement.last_months(conn, body.customer_id, today))
    return bank_statement.check(body.declared_net_income, s, rs.param("income.evidence_tolerance_percent", "ETB_EST").value)


@router.get("/enquiries/statement.pdf")
def statement_pdf(customer_id: str = Query(pattern=r"^BOB-C\d{4}$"), staff: Staff = Depends(require_permission("enquiry.manage")),
                  conn=Depends(get_conn), lakehouse=Depends(get_lakehouse), today: date = Depends(get_today)):
    """The last 6 months of an existing customer's Bank of Baroda account statement as a PDF, to check the income by hand."""
    from fastapi.responses import Response

    lines = bank_statement.transactions(conn, customer_id, today)
    if not lines:
        raise HTTPException(404, "No statement is on record for this customer's account")
    c = lakehouse.customer(customer_id) or {"customer_id": customer_id}
    with staff_tx(conn, staff.user_id, staff.role):  # who opened which customer's statement, and when
        conn.execute("SELECT audit_write('STAFF', %s, %s, 'STATEMENT_VIEWED', 'bank_account_statements', %s, NULL, NULL, NULL, NULL)",
                     (staff.user_id, staff.role, customer_id))
    data = bank_statement.pdf(c, lines, bank_statement.summary(bank_statement.last_months(conn, customer_id, today)))
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="statement-{customer_id}.pdf"'})


@router.post("/enquiries/credit-check")
def preview_credit(body: CreditPreview, staff: Staff = Depends(require_permission("enquiry.manage")), conn=Depends(get_conn),
                   lakehouse=Depends(get_lakehouse), today: date = Depends(get_today)):
    """Section 3 of a new enquiry: the CIBIL score, the rate for each score band and the EMIs already paid. The same monthly credit profile
    the saved enquiry and the formal assessment read, so the figures never differ."""
    rs = active_rule_set(conn)
    if body.customer_id:
        credit = credit_check(conn, lakehouse, today, customer_id=body.customer_id)
    else:
        if body.date_of_birth >= today:
            raise HTTPException(422, "date of birth must be in the past")
        credit = credit_check(conn, lakehouse, today, pan=body.pan, date_of_birth=body.date_of_birth)
    if credit is None:
        raise HTTPException(503, "The CIBIL score could not be checked: the credit records are unavailable or the PAN does not match them. Try again shortly.")
    probe = indicative.EnquiryInput(bank_relationship="ETB" if body.customer_id else "NTB", declared_credit_history="UNKNOWN", date_of_birth=today,
                                    employment_type="SALARIED_PRIVATE", declared_net_income=None, other_lender_emi=Decimal(0), requested_amount=Decimal(1),
                                    requested_tenure_months=12, as_of=today, credit=credit)
    return {"credit": {**credit, "score": -1 if credit["score"] is None else credit["score"]}, "rate_table": indicative.rate_table(rs, probe),
            "foir_limit_percent": rs.foir_no_score(indicative.segment(probe))[0] if credit["score"] is None else rs.param("foir.max_percent", indicative.segment(probe)).value}


@router.post("/enquiries", status_code=201)
def create_enquiry(body: EnquiryCreate, staff: Staff = Depends(require_permission("enquiry.manage")), conn=Depends(get_conn), lakehouse=Depends(get_lakehouse),
                   today: date = Depends(get_today)):
    rs = active_rule_set(conn)
    if body.customer_id:
        c = lakehouse.customer(body.customer_id)
        if c is None:
            raise HTTPException(404, "No existing customer with that ID. A new-to-bank person is registered as a new applicant.")
        applicant = {"bank_relationship": "ETB", "date_of_birth": c["date_of_birth"], "employment_type": c["employment_type"], "is_staff": bool(c["is_staff"]),
                     "residency_status": c["residency_status"]}
        facts = bank_facts(c)
    else:
        a = body.applicant
        applicant = {"bank_relationship": "NTB", "date_of_birth": a.date_of_birth, "employment_type": a.employment_type, "is_staff": False,
                     "residency_status": a.residency_status}
        facts = None
        if body.income_credited_here:
            raise HTTPException(422, "A new-to-bank customer has no Bank of Baroda account for the income to be credited to")
    if applicant["date_of_birth"] >= today:
        raise HTTPException(422, "date of birth must be in the past")
    # the credit score, once everything else is accepted (a check is recorded for the PAN)
    credit = (credit_check(conn, lakehouse, today, customer_id=body.customer_id) if body.customer_id
              else credit_check(conn, lakehouse, today, pan=body.applicant.pan, date_of_birth=body.applicant.date_of_birth))
    if body.declared_net_income is not None and not body.income_credited_here:
        raise HTTPException(422, "A declared income is taken only when the salary is credited to this Bank of Baroda account (it is checked against its statement)")
    inputs = with_credit({"declared_net_income": str(body.declared_net_income) if body.declared_net_income else None, "declared_credit_history": "UNKNOWN",
                          "other_lender_emi": "0",
                          "requested_amount": str(body.requested_amount), "requested_tenure_months": body.requested_tenure_months,
                          "documents_available": sorted(set(body.documents_available)), "bank_facts": facts,
                          "income_credited_here": body.income_credited_here}, credit)
    inputs = with_statement(conn, inputs, body.customer_id, rs, today)
    est = compute(rs, applicant, inputs, today)
    with staff_tx(conn, staff.user_id, staff.role):
        if body.customer_id:
            aid = conn.execute(
                "INSERT INTO applicants (customer_id, bank_relationship, full_name, date_of_birth, gender, mobile, email, pan, residency_status, is_staff, employment_type, "
                "declared_monthly_net, existing_monthly_emi, declared_credit_history, created_by, address_line, city, state, pincode) "
                "VALUES (%s, 'ETB', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                # an existing applicant record is reused as is: a draft never changes shared data that another application may depend on
                "ON CONFLICT (customer_id) DO UPDATE SET customer_id = EXCLUDED.customer_id RETURNING id",
                (c["customer_id"], c["full_name"], c["date_of_birth"], c["gender"], c["mobile"], c["email"], c["pan"], c["residency_status"], bool(c["is_staff"]),
                 c["employment_type"], None, Decimal(inputs["other_lender_emi"]), inputs["declared_credit_history"], staff.user_id, c.get("address_line"), c.get("city"),
                 c.get("state"), c.get("pincode"))).fetchone()["id"]
        else:
            a = body.applicant
            aid = conn.execute(
                "INSERT INTO applicants (bank_relationship, full_name, date_of_birth, gender, mobile, email, pan, residency_status, employment_type, declared_monthly_net, "
                "existing_monthly_emi, declared_credit_history, created_by) VALUES ('NTB', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                (a.full_name.strip(), a.date_of_birth, a.gender, a.mobile, a.email, a.pan, a.residency_status, a.employment_type, None,
                 Decimal(inputs["other_lender_emi"]), inputs["declared_credit_history"], staff.user_id)).fetchone()["id"]
        eid = conn.execute("INSERT INTO enquiries (applicant_id, requested_amount, requested_tenure_months, indicative, docs_checklist, created_by) "
                           "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                           (aid, body.requested_amount, body.requested_tenure_months, json.dumps(est), json.dumps(est["documents"]), staff.user_id)).fetchone()["id"]
    return view(load(conn, eid))


LIST_LIMIT = 500  # rows a list returns (most recently updated first); the figures come from exact counts, never from the rows


def in_period(column: str, since: datetime | None, until: datetime | None) -> tuple[str, list]:
    """The list's time filter as SQL: `since` inclusive, `until` exclusive. Applied before counting, so figures follow the filter."""
    sql, params = "", []
    if since:
        sql, params = sql + f" AND {column} >= %s", params + [since]
    if until:
        sql, params = sql + f" AND {column} < %s", params + [until]
    return sql, params

@router.get("/enquiries")
def list_enquiries(status: Literal["DRAFT", "CONVERTED", "CLOSED"] | None = None, q: str | None = Query(default=None, max_length=60),
                   since: datetime | None = None, until: datetime | None = None,
                   staff: Staff = Depends(require_any_permission("enquiry.manage", "enquiry.view")), conn=Depends(get_conn)):
    # `counts`: every status's exact total for the same search (whatever the status filter), so a figure never says "50+"
    where, params = " FROM enquiries e JOIN applicants a ON a.id = e.applicant_id WHERE true", []
    if q:
        s = q.strip()
        if re.fullmatch(r"(?i)ENQ-\d{4}-\d{6}", s):
            where += " AND e.reference = %s"
            params.append(s.upper())
        elif re.fullmatch(r"[6-9]\d{9}", s):
            where += " AND a.mobile = %s"
            params.append(s)
        else:
            where += " AND (a.full_name ILIKE %s OR a.customer_id = %s)"
            params += [f"%{s}%", s.upper()]
    period, period_params = in_period("e.updated_at", since, until)
    where, params = where + period, params + period_params
    with conn.pipeline():  # both queries in one round trip
        by_status = conn.execute("SELECT e.status, count(*) AS n" + where + " GROUP BY 1", params)
        if status:
            where += " AND e.status = %s"
            params = [*params, status]
        # only what a list shows: the indicative figures and the checklist (most of an enquiry's size) are read when one is opened
        listed = conn.execute("SELECT e.id, e.reference, e.status, e.version, e.requested_amount, e.requested_tenure_months, e.converted_application_id, "
                              "e.created_at, e.updated_at, a.customer_id, a.bank_relationship, a.full_name, a.mobile, a.employment_type"
                              + where + " ORDER BY e.updated_at DESC LIMIT %s", [*params, LIST_LIMIT])
    counts = {r["status"]: r["n"] for r in by_status.fetchall()}  # read after the block: inside it, each read waits for its own round trip
    return {"counts": counts, "enquiries": [list_view(r) for r in listed.fetchall()]}


def list_view(row: dict) -> dict:
    return {"id": str(row["id"]), "reference": row["reference"], "status": row["status"], "version": row["version"],
            "applicant": {"customer_id": row["customer_id"], "relationship": row["bank_relationship"], "full_name": row["full_name"], "mobile": row["mobile"],
                          "employment_type": row["employment_type"]},
            "requested_amount": str(row["requested_amount"]), "requested_tenure_months": row["requested_tenure_months"],
            "converted_application_id": str(row["converted_application_id"]) if row["converted_application_id"] else None,
            "created_at": row["created_at"].isoformat(), "updated_at": row["updated_at"].isoformat()}


@router.get("/enquiries/{enquiry_id}")
def get_enquiry(enquiry_id: UUID, staff: Staff = Depends(require_any_permission("enquiry.manage", "enquiry.view")), conn=Depends(get_conn)):
    return view(load(conn, enquiry_id))


@router.patch("/enquiries/{enquiry_id}")
def update_enquiry(enquiry_id: UUID, body: EnquiryUpdate, staff: Staff = Depends(require_permission("enquiry.manage")), conn=Depends(get_conn),
                   lakehouse=Depends(get_lakehouse), today: date = Depends(get_today)):
    rs = active_rule_set(conn)
    row = load(conn, enquiry_id)
    if row["status"] != "DRAFT":
        raise HTTPException(409, f"Only a DRAFT enquiry can be changed (this one is {row['status']})")
    inputs = dict(row["indicative"]["inputs"])
    for k in ("requested_amount", "requested_tenure_months"):
        v = getattr(body, k)
        if v is not None:
            inputs[k] = str(v) if isinstance(v, Decimal) else v
    if body.documents_available is not None:
        inputs["documents_available"] = sorted(set(body.documents_available))
    else:  # a code retired by a later rule set (e.g. the one-year ITR) is dropped, not refused
        inputs["documents_available"] = sorted(set(inputs["documents_available"]) & known_codes(rs))
    if inputs.get("credit") is None:  # never checked (saved before the check) or the check failed: try again now
        inputs = with_credit(inputs, credit_for(conn, lakehouse, today, row))
    if body.income_credited_here is not None:
        if body.income_credited_here and row["bank_relationship"] != "ETB":
            raise HTTPException(422, "A new-to-bank customer has no Bank of Baroda account for the income to be credited to")
        inputs["income_credited_here"] = body.income_credited_here
    if body.declared_net_income is not None:
        if not (inputs.get("income_credited_here") and row["bank_relationship"] == "ETB"):
            raise HTTPException(422, "A declared income is taken only when the salary is credited to this Bank of Baroda account (it is checked against its statement)")
        inputs["declared_net_income"] = str(body.declared_net_income)
    if not inputs.get("income_credited_here") and "income_check" in row["indicative"]["inputs"]:
        inputs["declared_net_income"] = None  # the declaration goes with the tick (enquiries from before the tick keep theirs)
    inputs = with_statement(conn, with_documents(inputs, row["income_documents"]), row["customer_id"] if row["bank_relationship"] == "ETB" else None, rs, today)
    est = compute(rs, row, inputs, today)
    with staff_tx(conn, staff.user_id, staff.role):
        done = conn.execute("UPDATE enquiries SET indicative = %s, docs_checklist = %s, requested_amount = %s, requested_tenure_months = %s, version = version + 1, updated_at = now() "
                            "WHERE id = %s AND version = %s AND status = 'DRAFT' RETURNING id",
                            (json.dumps(est), json.dumps(est["documents"]), Decimal(inputs["requested_amount"]), int(inputs["requested_tenure_months"]), enquiry_id,
                             body.expected_version)).fetchone()
        if done is None:
            raise HTTPException(409, "The enquiry changed since you opened it. Reload it and try again.")
    return view(load(conn, enquiry_id))


@router.post("/enquiries/{enquiry_id}/credit-check")
def recheck_credit(enquiry_id: UUID, body: Recheck, staff: Staff = Depends(require_permission("enquiry.manage")), conn=Depends(get_conn),
                   lakehouse=Depends(get_lakehouse), today: date = Depends(get_today)):
    """Checks the credit score again and works the figures out with it. Within a month it is the same score (one credit profile per PAN
    per month); in a new month it has moved a few points. Open drafts only."""
    rs = active_rule_set(conn)
    row = load(conn, enquiry_id)
    if row["status"] != "DRAFT":
        raise HTTPException(409, f"Only a DRAFT enquiry can be checked again (this one is {row['status']})")
    credit = credit_for(conn, lakehouse, today, row)
    if credit is None:
        raise HTTPException(503, "The credit score could not be checked: the credit records are unavailable or the PAN does not match them. Try again shortly.")
    inputs = with_credit(with_documents(row["indicative"]["inputs"], row["income_documents"]), credit)
    inputs["documents_available"] = sorted(set(inputs["documents_available"]) & known_codes(rs))
    est = compute(rs, row, inputs, today)
    with staff_tx(conn, staff.user_id, staff.role):
        done = conn.execute("UPDATE enquiries SET indicative = %s, docs_checklist = %s, version = version + 1, updated_at = now() "
                            "WHERE id = %s AND version = %s AND status = 'DRAFT' RETURNING id",
                            (json.dumps(est), json.dumps(est["documents"]), enquiry_id, body.expected_version)).fetchone()
        if done is None:
            raise HTTPException(409, "The enquiry changed since you opened it. Reload it and try again.")
    return view(load(conn, enquiry_id))


@router.put("/enquiries/{enquiry_id}/documents", status_code=201)
async def upload_income_proof(enquiry_id: UUID, request: Request, doc_type: Literal["ITR", "SALARY_SLIP", "BANK_STATEMENT", "PAN_CARD", "AADHAAR_MASKED", "PASSPORT", "DRIVING_LICENCE",
                                                                                          "PENSION_ORDER"],
                              file_name: str = Query(min_length=1, max_length=200), staff: Staff = Depends(require_permission("enquiry.manage")),
                              conn=Depends(get_conn), storage=Depends(get_storage), deps=Depends(jobs.get_job_deps), today: date = Depends(get_today),
                              progress_token: str | None = Query(None, alias="progress", max_length=64, pattern=TOKEN)):
    """Income proof (section 4): stored, read by the AI for its main figures, and those figures used for the enquiry's estimate. The raw
    file is the request body, as for application documents."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_BYTES:
            raise HTTPException(413, f"Files are limited to {MAX_BYTES // (1024 * 1024)} MB")
    kind = sniff(bytes(data[:16])) if data else None
    if kind is None:
        raise HTTPException(415, "Only PDF, PNG and JPEG files are accepted")
    name = file_name.strip().replace("\\", "/").rsplit("/", 1)[-1]
    if name.rsplit(".", 1)[-1].lower() not in EXTENSIONS_OF[kind[1]]:
        raise HTTPException(415, f"The file's contents are {kind[0]}, which does not match its name")
    try:
        return await run_in_threadpool(save_income_proof, conn, storage, deps, staff, enquiry_id, doc_type, name, kind, bytes(data), today, progress_token)
    except HTTPException:
        raise
    except Exception as e:
        import logging

        logging.getLogger(__name__).exception("income proof upload failed")
        # the kind of failure, never its details: enough to tell a storage, database or AI problem apart
        raise HTTPException(500, f"The file could not be saved ({type(e).__name__}). Try again; if it keeps failing, upload it in the application.") from None


INCOME_KINDS = ("BANK_STATEMENT", "SALARY_SLIP", "ITR", "PENSION_ORDER")
# what the AI reads on each kind of document (the fields in docproc.FIELDS), as shown while it reads
READ_LABEL = {
    "PAN_CARD": "Reading the PAN card with AI: name, date of birth and PAN number",
    "AADHAAR_MASKED": "Reading the Aadhaar with AI and checking the number is masked",
    "DRIVING_LICENCE": "Reading the driving licence with AI and checking no full Aadhaar number is on it",
    "PASSPORT": "Reading the passport with AI and checking no full Aadhaar number is on it",
    "BANK_STATEMENT": "Reading the bank statement with AI: account holder, period, salary credits and EMIs",
    "SALARY_SLIP": "Reading the salary slip with AI: employee, employer, month and net pay",
    "ITR": "Reading the income tax return with AI: name, PAN, assessment year and gross income",
    "PENSION_ORDER": "Reading the pension proof with AI: pensioner and monthly pension",
}
SHOWS = {"SALARY_SLIP": "Salary slips show", "ITR": "Income tax return shows", "PENSION_ORDER": "Pension proof shows"}  # income_proof.mismatches' wording


def upload_steps(doc_type: str) -> list[tuple[str, str]]:
    match = ("Matching the name, date of birth and PAN with the customer's record" if doc_type == "PAN_CARD"
             else "Matching the name and date of birth with the customer's record" if doc_type in income_proof.SECOND_ID
             else "Matching the name with the customer's record")
    compare = ("Checking it covers 6 months and agrees with the other income proof" if doc_type == "BANK_STATEMENT"
               else "Comparing the income with the bank statement" if doc_type in INCOME_KINDS else "Updating the indicative loan figures")
    return [("read", READ_LABEL[doc_type]), ("match", match), ("compare", compare), ("save", "Saving the document to the enquiry")]


def _found(r: dict) -> str:
    """What the AI found on the document, in a line."""
    if r.get("not_read"):
        return f"Could not be read: {r['not_read']}. It is read again in the application."
    bits = [r.get("name") or "no name found", r.get("period"), r.get("issuer")]
    if r.get("monthly_income"):
        bits.append(f"₹{Decimal(r['monthly_income']):,.0f} a month ({r.get('basis')})")
    return "Found: " + " · ".join(b for b in bits if b)


def _matched(r: dict) -> str:
    if r.get("not_read"):
        return "Not matched: the document could not be read"
    if r.get("problems"):
        return "; ".join(r["problems"])
    if not r.get("name"):
        return "No name found to match"
    what = ["Name", *(w for k, w in (("dob", "date of birth"), ("pan", "PAN")) if r.get(k))]
    return f"{', '.join(what[:-1])} and {what[-1]} match" if len(what) > 1 else "Name matches"


def _compared(doc_type: str, reading: dict, docs: list[dict]) -> str:
    if doc_type not in INCOME_KINDS:
        return "Indicative figures updated"
    if reading.get("not_read"):
        return "Not compared: the document could not be read"
    issues = [t for t in income_proof.cross_check(docs) if doc_type == "BANK_STATEMENT" or t.startswith(SHOWS[doc_type])]
    if issues:
        return "; ".join(issues)
    if doc_type == "BANK_STATEMENT":
        others = [d for d in docs if d["doc_type"] in SHOWS]
        return f"Covers {reading.get('months') or 'an unknown number of'} months" + ("; agrees with the other income proof" if others else "")
    return "Agrees with the bank statement" if any(d["doc_type"] == "BANK_STATEMENT" for d in docs) else "No bank statement yet to compare with"


@router.get("/enquiry-progress/{token}")
def upload_progress(token: str, staff: Staff = Depends(require_any_permission("enquiry.manage", "application.intake"))):
    """The live steps of an upload or conversion this person started (the page ticks them as they finish); null until it starts."""
    return {"steps": progress.read(token, staff.user_id)}


def save_income_proof(conn, storage, deps, staff: Staff, enquiry_id: UUID, doc_type: str, name: str, kind: tuple[str, str], data: bytes, today: date,
                      token: str | None = None) -> dict:
    import hashlib
    from uuid import uuid4

    steps = progress.Steps(token, staff.user_id, upload_steps(doc_type))
    steps.start("read")
    row = load(conn, enquiry_id)
    if row["status"] != "DRAFT":
        raise HTTPException(409, f"Income proof can be added only to a DRAFT enquiry (this one is {row['status']})")
    if len(row["income_documents"]) >= MAX_INCOME_DOCUMENTS:
        raise HTTPException(409, f"An enquiry takes at most {MAX_INCOME_DOCUMENTS} income documents")
    mime, ext = kind
    try:
        fields, how = income_proof.fields_of(conn, deps, doc_type, data, mime)
        reading = income_proof.summarise(doc_type, fields, row) | {"read_how": how}
    except income_proof.FullAadhaar as e:
        steps.fail("read", str(e))
        raise HTTPException(409, str(e)) from None  # never kept
    except income_proof.NotRead as e:
        reading = {"kind": income_proof.LABEL[doc_type], "not_read": str(e)}
    steps.done("read", _found(reading))
    steps.done("match", _matched(reading))
    steps.start("compare")
    doc_id = uuid4()
    path = f"enquiries/{enquiry_id}/{doc_id}.{ext}"
    docs = [*row["income_documents"], {"doc_type": doc_type, "reading": reading}]
    rs = active_rule_set(conn)
    inputs = with_documents(row["indicative"]["inputs"], docs)
    inputs["documents_available"] = sorted((set(inputs["documents_available"]) & known_codes(rs)) | {income_proof.REQUIREMENT[doc_type]})
    est = compute(rs, row, inputs, today)
    steps.done("compare", _compared(doc_type, reading, docs))
    steps.start("save")
    stored = False
    try:
        with staff_tx(conn, staff.user_id, staff.role):
            # the same daily upload limits as application documents, counted only for a file that is really kept
            for service, cap in (("upload", settings.upload_daily_cap), (f"upload:staff:{staff.user_id}", settings.upload_daily_cap_per_staff)):
                if not conn.execute("SELECT take_budget(%s, %s) AS ok", (service, cap)).fetchone()["ok"]:
                    raise HTTPException(429, f"The daily upload limit ({cap}{' for this account' if ':' in service else ''}) has been reached; try again tomorrow (IST)")
            # still a draft, and nobody changed it while the document was read
            done = conn.execute("UPDATE enquiries SET indicative = %s, docs_checklist = %s, version = version + 1, updated_at = now() "
                                "WHERE id = %s AND status = 'DRAFT' AND version = %s RETURNING id",
                                (json.dumps(est), json.dumps(est["documents"]), enquiry_id, row["version"])).fetchone()
            if done is None:
                raise HTTPException(409, "The enquiry changed while the document was being read. Reload it and upload again.")
            conn.execute("INSERT INTO enquiry_documents (id, enquiry_id, doc_type, original_name, mime_type, size_bytes, sha256, storage_path, reading, uploaded_by) "
                         "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)", (doc_id, enquiry_id, doc_type, name, mime, len(data), hashlib.sha256(data).hexdigest(),
                                                                             path, json.dumps(reading), staff.user_id))
            storage.put(path, data, mime)  # inside the transaction: a storage failure leaves no record pointing at nothing
            stored = True
    except Exception:
        if stored:  # stored, but the record did not commit: remove the orphan
            storage.remove(path)
        raise
    steps.done("save", "Saved")
    return view(load(conn, enquiry_id))


def save_estimate(conn, rs, row: dict, docs: list[dict], today: date, dropped: str | None = None) -> None:
    """Works the draft's estimate out again from these documents and saves it, inside the caller's transaction. `dropped`: a checklist
    code the customer no longer has a document for."""
    inputs = with_documents(row["indicative"]["inputs"], docs)
    inputs["documents_available"] = sorted((set(inputs["documents_available"]) & known_codes(rs)) - {dropped})
    est = compute(rs, row, inputs, today)
    if conn.execute("UPDATE enquiries SET indicative = %s, docs_checklist = %s, version = version + 1, updated_at = now() WHERE id = %s AND status = 'DRAFT' "
                    "AND version = %s RETURNING id", (json.dumps(est), json.dumps(est["documents"]), row["id"], row["version"])).fetchone() is None:
        raise HTTPException(409, "The enquiry changed since you opened it. Reload it and try again.")


@router.post("/enquiries/{enquiry_id}/documents/{doc_id}/remove")
def remove_document(enquiry_id: UUID, doc_id: UUID, staff: Staff = Depends(require_permission("enquiry.manage")), conn=Depends(get_conn),
                    today: date = Depends(get_today)):
    """Takes a wrong document off a draft, so a correct copy can replace it. The record and the file are kept, with who removed it and
    when; it no longer counts in the checks or the estimate and is not carried into the application."""
    from datetime import datetime, timezone

    row = load(conn, enquiry_id)
    if row["status"] != "DRAFT":
        raise HTTPException(409, f"Documents can be removed only from a DRAFT enquiry (this one is {row['status']})")
    d = next((d for d in row["income_documents"] if d["id"] == doc_id), None)
    if d is None:
        raise HTTPException(404, "No such document on this enquiry")
    rest, rs = [x for x in row["income_documents"] if x is not d], active_rule_set(conn)
    code = income_proof.REQUIREMENT[d["doc_type"]]
    stamp = {"by": str(staff.user_id), "by_name": staff.full_name, "at": datetime.now(timezone.utc).isoformat()}
    with staff_tx(conn, staff.user_id, staff.role):
        # every upload of this same file, or an earlier one would take its place
        conn.execute("UPDATE enquiry_documents SET reading = coalesce(reading, '{}'::jsonb) || jsonb_build_object('removed', %s::jsonb) WHERE enquiry_id = %s AND sha256 = %s "
                     "AND NOT coalesce(reading ? 'removed', false)", (json.dumps(stamp), enquiry_id, d["sha256"]))
        save_estimate(conn, rs, row, rest, today, None if any(income_proof.REQUIREMENT[x["doc_type"]] == code for x in rest) else code)
    return view(load(conn, enquiry_id))


@router.post("/enquiries/{enquiry_id}/problems/pass")
def pass_problem(enquiry_id: UUID, body: PassProblem, staff: Staff = Depends(require_permission("document.verify")), conn=Depends(get_conn),
                 today: date = Depends(get_today)):
    """Verify and pass at the enquiry: a person checked a flagged document (or the income difference across the documents) against the
    original and accepts it. Kept with the person's name and note; the problem no longer counts as open, and when the enquiry becomes an
    application the person's decision verifies the application's copy of that document too. Passing an income difference works the estimate
    out again, with the income as first read."""
    from datetime import datetime, timezone

    row = load(conn, enquiry_id)
    if row["status"] != "DRAFT":
        raise HTTPException(409, f"Problems can be passed only on a DRAFT enquiry (this one is {row['status']})")
    stamp = {"by": str(staff.user_id), "by_name": staff.full_name, "at": datetime.now(timezone.utc).isoformat(), "note": body.note.strip()}
    docs, rs = row["income_documents"], active_rule_set(conn)
    with staff_tx(conn, staff.user_id, staff.role):
        if body.doc_id is not None:
            d = next((d for d in docs if d["id"] == body.doc_id), None)
            if d is None or not (d["reading"] or {}).get("problems"):
                raise HTTPException(404, "No flagged document with that id on this enquiry")
            conn.execute("UPDATE enquiry_documents SET reading = reading || jsonb_build_object('accepted', %s::jsonb) WHERE id = %s",
                         (json.dumps(stamp), body.doc_id))
        else:
            if not body.text or body.text not in income_proof.cross_check(docs):
                raise HTTPException(409, "That income difference is no longer shown. Reload the enquiry.")
            # kept with the latest bank statement: a new statement (new figures) shows the difference afresh
            statement = [d for d in docs if d["doc_type"] == "BANK_STATEMENT"][-1]
            conn.execute("UPDATE enquiry_documents SET reading = jsonb_set(reading, '{accepted_checks}', coalesce(reading -> 'accepted_checks', '[]'::jsonb) || %s::jsonb) "
                         "WHERE id = %s", (json.dumps([stamp | {"text": body.text}]), statement["id"]))
            statement["reading"] = statement["reading"] | {"accepted_checks": [*statement["reading"].get("accepted_checks", []), {"text": body.text}]}
            save_estimate(conn, rs, row, docs, today)
    return view(load(conn, enquiry_id))


def carry_income_proof(conn, storage, staff: Staff, enquiry_id: UUID, app_id: UUID) -> list[str]:
    """At conversion the enquiry's documents become the application's (one copy of each file). Returns the new documents' ids."""
    from app.routers.applications import save_document

    carried, seen = [], set()
    for d in conn.execute("SELECT * FROM enquiry_documents WHERE enquiry_id = %s AND carried_to_document_id IS NULL "
                          "AND NOT coalesce(reading ? 'removed', false) ORDER BY uploaded_at DESC", (enquiry_id,)).fetchall():
        if d["sha256"] in seen:  # the same file uploaded twice: carried once
            continue
        seen.add(d["sha256"])
        ext = d["storage_path"].rsplit(".", 1)[-1]
        doc = save_document(conn, storage, staff, app_id, income_proof.REQUIREMENT[d["doc_type"]], d["doc_type"], d["original_name"], d["mime_type"], ext,
                            None, stored={"path": d["storage_path"], "sha256": d["sha256"], "size": d["size_bytes"]})  # the same file, not copied
        with staff_tx(conn, staff.user_id, staff.role):
            conn.execute("UPDATE enquiry_documents SET carried_to_document_id = %s WHERE id = %s", (doc["id"], d["id"]))
        carried.append(doc["id"])
    return carried


def after_conversion(deps, lakehouse, staff: Staff, app_id, carried: list) -> None:
    """The carried documents are read side by side, from the enquiry's AI reading (cached by file hash, so the AI is not asked again),
    and verified by the AI where clean; then the applicant's email and address are filled from the records and the ID proof read."""
    from concurrent.futures import ThreadPoolExecutor

    from app.routers.applications import autofill_details, load as load_app

    if carried:
        with ThreadPoolExecutor(max_workers=min(6, len(carried))) as pool:  # each with its own connection
            list(pool.map(lambda i: jobs.drain(deps, keys=[f"process:{i}:1"]), carried))
    conn = deps.connect()
    try:
        carry_passes(conn, app_id, carried)
        autofill_details(conn, lakehouse, load_app(conn, app_id), staff)
    finally:
        conn.close()


def carry_passes(conn, app_id, carried: list) -> None:
    """A document a person passed at the enquiry (Verify and pass) is verified in the application in that person's name, with their note,
    once the AI has read it; anything the AI raises about it is recorded and resolved as accepted. Nothing is passed on anyone else's behalf."""
    from app.auth import Staff as StaffRow
    from app.db import load_staff
    from app.ocr_store import get_ocr_store
    from app.routers.documents import Accept, accept

    for r in conn.execute("SELECT carried_to_document_id AS doc_id, reading -> 'accepted' AS a FROM enquiry_documents "
                          "WHERE carried_to_document_id = ANY(%s) AND reading ? 'accepted'", (list(carried),)).fetchall():
        doc = conn.execute("SELECT status FROM documents WHERE id = %s", (r["doc_id"],)).fetchone()
        who = load_staff(UUID(r["a"]["by"]), conn)
        if not doc or doc["status"] not in ("EXTRACTED", "NEEDS_MANUAL_REVIEW") or not who or not who["is_active"] or "document.verify" not in who["permissions"]:
            continue
        person = StaffRow(UUID(str(who["user_id"])), who["full_name"], who["email"], who["role"], frozenset(who["permissions"]))
        try:
            accept(app_id, r["doc_id"], Accept(note=f"Passed at the enquiry by {who['full_name']}: {r['a']['note']}"[:1000]), person, conn, get_ocr_store())
        except Exception:  # noqa: BLE001  left for a person in the application, as any flagged document
            import logging

            logging.getLogger(__name__).warning("could not carry the enquiry's pass for %s", r["doc_id"], exc_info=True)


@router.post("/enquiries/{enquiry_id}/convert", status_code=201)
def convert_enquiry(enquiry_id: UUID, body: Convert, background: BackgroundTasks, staff: Staff = Depends(require_permission("application.intake")),
                    conn=Depends(get_conn), storage=Depends(get_storage), deps=Depends(jobs.get_job_deps), lakehouse=Depends(get_lakehouse),
                    progress_token: str | None = Query(None, alias="progress", max_length=64, pattern=TOKEN)):
    """The customer has chosen to apply formally. Creates the application (INTAKE) and its requested terms; nothing else starts."""
    steps = progress.Steps(progress_token, staff.user_id, [("docs", "Checking the required documents are all in"),
                                                           ("problems", "Checking every problem was verified and passed"),
                                                           ("create", "Creating the application with the requested terms"),
                                                           ("move", "Moving each document into the application")])
    steps.start("docs")
    with staff_tx(conn, staff.user_id, staff.role):
        row = conn.execute("SELECT * FROM enquiries WHERE id = %s FOR UPDATE", (enquiry_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Enquiry not found")
        if row["status"] != "DRAFT":
            raise HTTPException(409, f"This enquiry is already {row['status']}")
        if row["version"] != body.expected_version:
            raise HTTPException(409, "The enquiry changed since you opened it. Reload it and try again.")
        full = load(conn, enquiry_id)
        missing = income_proof.missing_id(full["income_documents"], full["employment_type"])
        if missing:
            steps.fail("docs", f"Missing: {' and '.join(missing)}")
            raise HTTPException(409, f"Upload the required documents first: {' and '.join(missing)}.")
        steps.done("docs", f"{len(full['income_documents'])} documents in")
        steps.start("problems")
        unchecked_items, passed_items = income_proof.problem_items(full["income_documents"])
        unchecked = [p["text"] for p in unchecked_items]  # name, date of birth, PAN or income
        if unchecked:
            steps.fail("problems", f"{len(unchecked)} not passed yet")
            raise HTTPException(409, f"Check each problem and choose Verify and pass first. {'. '.join(unchecked)}.")
        steps.done("problems", f"{len(passed_items)} passed by staff" if passed_items else "No problems found")
        steps.start("create")
        ind = row["indicative"]
        rate_bp = int(round(Decimal(ind["rate_range_percent"][1]) * 100))  # requested at the top of the indicative range, confirmed at assessment
        inp = ind["inputs"]  # the draft's declared figures are frozen onto the application
        app = conn.execute("INSERT INTO applications (enquiry_id, applicant_id, requested_amount, requested_tenure_months, declared_monthly_net, existing_monthly_emi, "
                           "declared_credit_history, income_credited_here, created_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id, reference, status, version",
                           (enquiry_id, row["applicant_id"], row["requested_amount"], row["requested_tenure_months"],
                            Decimal(inp["declared_net_income"]) if inp.get("declared_net_income") else None,
                            Decimal(inp.get("other_lender_emi") or 0), inp["declared_credit_history"], bool(inp.get("income_credited_here")), staff.user_id)).fetchone()
        conn.execute("INSERT INTO application_terms (application_id, kind, amount, rate_bp, tenure_months, created_by) VALUES (%s, 'REQUESTED', %s, %s, %s, %s)",
                     (app["id"], row["requested_amount"], rate_bp, row["requested_tenure_months"], staff.user_id))
        conn.execute("UPDATE enquiries SET status = 'CONVERTED', converted_application_id = %s, version = version + 1, updated_at = now() WHERE id = %s", (app["id"], enquiry_id))
    steps.done("create", f"Application {app['reference']} created")
    steps.start("move")
    carried = carry_income_proof(conn, storage, staff, enquiry_id, app["id"])
    steps.done("move", f"{len(carried)} document{'' if len(carried) == 1 else 's'} moved; the AI verifies them in the application")
    if deps.kick:  # straight after the response: the application page shows them being read and fills in as they are verified
        background.add_task(after_conversion, deps, lakehouse, staff, app["id"], carried)
    return {"application_id": str(app["id"]), "reference": app["reference"], "status": app["status"], "version": app["version"],
            "warnings": [] if ind.get("likely_eligible") else ["The indicative check suggested the customer may not be eligible; the formal assessment will decide."]}


@router.post("/enquiries/{enquiry_id}/close")
def close_enquiry(enquiry_id: UUID, body: Close, staff: Staff = Depends(require_permission("enquiry.manage")), conn=Depends(get_conn)):
    with staff_tx(conn, staff.user_id, staff.role):
        done = conn.execute("UPDATE enquiries SET status = 'CLOSED', version = version + 1, updated_at = now(), "
                            "indicative = jsonb_set(indicative, '{closed_reason}', to_jsonb(%s::text)) WHERE id = %s AND version = %s AND status = 'DRAFT' RETURNING id",
                            (body.reason, enquiry_id, body.expected_version)).fetchone()
        if done is None:
            raise HTTPException(409, "Only an unchanged DRAFT enquiry can be closed. Reload it and try again.")
    return view(load(conn, enquiry_id))
