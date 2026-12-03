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

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator

from app.auth import Staff, require_any_permission, require_permission
from app.db import get_conn, staff_tx
from app.lakehouse import get_lakehouse
from app.policy import indicative, ruleset

router = APIRouter(tags=["enquiries"])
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
    declared_net_income: Decimal = Field(gt=0, le=Decimal("100000000"), max_digits=12, decimal_places=2)


class EnquiryCreate(BaseModel):
    customer_id: str | None = Field(default=None, pattern=r"^BOB-C\d{4}$")
    applicant: NewApplicant | None = None
    declared_net_income: Decimal | None = Field(default=None, gt=0, le=Decimal("100000000"), max_digits=12, decimal_places=2)
    declared_credit_history: HISTORY = "UNKNOWN"
    other_lender_emi: Decimal = Field(default=Decimal(0), ge=0, le=Decimal("10000000"), max_digits=12, decimal_places=2)
    requested_amount: Decimal = Field(gt=0, le=Decimal("10000000"), max_digits=12, decimal_places=2)
    requested_tenure_months: int = Field(ge=1, le=360)
    documents_available: list[str] = Field(default_factory=list, max_length=20)
    income_credited_here: bool = Field(default=False, description="existing customer only: staff confirm the income is credited to this Bank of Baroda account")

    @model_validator(mode="after")
    def one_person(self):
        if (self.customer_id is None) == (self.applicant is None):
            raise ValueError("give either customer_id (existing customer) or applicant (new customer), not both")
        return self


class EnquiryUpdate(BaseModel):
    expected_version: int
    declared_net_income: Decimal | None = Field(default=None, gt=0, le=Decimal("100000000"), max_digits=12, decimal_places=2)
    declared_credit_history: HISTORY | None = None
    other_lender_emi: Decimal | None = Field(default=None, ge=0, le=Decimal("10000000"), max_digits=12, decimal_places=2)
    requested_amount: Decimal | None = Field(default=None, gt=0, le=Decimal("10000000"), max_digits=12, decimal_places=2)
    requested_tenure_months: int | None = Field(default=None, ge=1, le=360)
    documents_available: list[str] | None = Field(default=None, max_length=20)
    income_credited_here: bool | None = None


class Convert(BaseModel):
    expected_version: int
    confirm: Literal[True]


class Recheck(BaseModel):
    expected_version: int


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
            "checked_on": today.isoformat()}


def credit_for(conn, lakehouse, today: date, row: dict) -> dict | None:
    """The credit check for a saved applicant: an existing customer by customer ID, anyone else by PAN and date of birth."""
    if row["bank_relationship"] == "ETB" and row.get("customer_id"):
        return credit_check(conn, lakehouse, today, customer_id=row["customer_id"])
    return credit_check(conn, lakehouse, today, pan=row.get("pan"), date_of_birth=row.get("date_of_birth"))


def known_codes(rs) -> set[str]:
    return {d["code"] for d in rs.param("documents.required", "ETB_EST").value}


def compute(rs, applicant: dict, inputs: dict, today: date) -> dict:
    f = inputs.get("bank_facts") or {}
    unknown = set(inputs["documents_available"]) - known_codes(rs)
    if unknown:
        raise HTTPException(422, f"unknown document codes: {sorted(unknown)}")
    est = indicative.estimate(rs, indicative.EnquiryInput(
        bank_relationship=applicant["bank_relationship"], declared_credit_history=inputs["declared_credit_history"],
        date_of_birth=applicant["date_of_birth"], employment_type=applicant["employment_type"], declared_net_income=Decimal(inputs["declared_net_income"]),
        other_lender_emi=Decimal(inputs["other_lender_emi"]), requested_amount=Decimal(inputs["requested_amount"]), requested_tenure_months=int(inputs["requested_tenure_months"]),
        as_of=today, bob_emi_total=Decimal(f["bob_emi_total"]) if f else None, observed_income=Decimal(f["observed_income"]) if f.get("observed_income") else None,
        observed_income_months=f.get("observed_income_months"), kyc_current=bool(f.get("kyc_current")),
        income_at_bob=applicant["bank_relationship"] == "ETB" and bool(inputs.get("income_credited_here")),
        is_staff=bool(applicant["is_staff"]), is_nri=applicant["residency_status"] == "NRI", documents_available=frozenset(inputs["documents_available"]),
        credit=inputs.get("credit")))
    est["inputs"] = inputs
    return est


def load(conn, enquiry_id: UUID) -> dict:
    row = conn.execute("SELECT e.*, a.customer_id, a.bank_relationship, a.full_name, a.date_of_birth, a.mobile, a.pan, a.employment_type, a.is_staff, a.residency_status "
                       "FROM enquiries e JOIN applicants a ON a.id = e.applicant_id WHERE e.id = %s", (enquiry_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Enquiry not found")
    return row


def view(row: dict) -> dict:
    return {"id": str(row["id"]), "reference": row["reference"], "status": row["status"], "version": row["version"],
            "applicant": {"customer_id": row["customer_id"], "relationship": row["bank_relationship"], "full_name": row["full_name"], "mobile": row["mobile"],
                          "employment_type": row["employment_type"]},
            "requested_amount": str(row["requested_amount"]), "requested_tenure_months": row["requested_tenure_months"],
            "indicative": row["indicative"], "documents": row["docs_checklist"],
            "converted_application_id": str(row["converted_application_id"]) if row["converted_application_id"] else None,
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
        income = body.declared_net_income or Decimal(str(c["declared_net_income"]))
        facts = bank_facts(c)
    else:
        a = body.applicant
        applicant = {"bank_relationship": "NTB", "date_of_birth": a.date_of_birth, "employment_type": a.employment_type, "is_staff": False,
                     "residency_status": a.residency_status}
        income, facts = a.declared_net_income, None
        if body.income_credited_here:
            raise HTTPException(422, "A new-to-bank customer has no Bank of Baroda account for the income to be credited to")
    if applicant["date_of_birth"] >= today:
        raise HTTPException(422, "date of birth must be in the past")
    # the credit score, once everything else is accepted (a check is recorded for the PAN)
    credit = (credit_check(conn, lakehouse, today, customer_id=body.customer_id) if body.customer_id
              else credit_check(conn, lakehouse, today, pan=body.applicant.pan, date_of_birth=body.applicant.date_of_birth))
    inputs = {"declared_net_income": str(income), "declared_credit_history": body.declared_credit_history, "other_lender_emi": str(body.other_lender_emi),
              "requested_amount": str(body.requested_amount), "requested_tenure_months": body.requested_tenure_months,
              "documents_available": sorted(set(body.documents_available)), "bank_facts": facts, "income_credited_here": body.income_credited_here, "credit": credit}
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
                 c["employment_type"], income, body.other_lender_emi, body.declared_credit_history, staff.user_id, c.get("address_line"), c.get("city"), c.get("state"), c.get("pincode"))).fetchone()["id"]
        else:
            a = body.applicant
            aid = conn.execute(
                "INSERT INTO applicants (bank_relationship, full_name, date_of_birth, gender, mobile, email, pan, residency_status, employment_type, declared_monthly_net, "
                "existing_monthly_emi, declared_credit_history, created_by) VALUES ('NTB', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                (a.full_name.strip(), a.date_of_birth, a.gender, a.mobile, a.email, a.pan, a.residency_status, a.employment_type, income, body.other_lender_emi,
                 body.declared_credit_history, staff.user_id)).fetchone()["id"]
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
        listed = conn.execute("SELECT e.*, a.customer_id, a.bank_relationship, a.full_name, a.date_of_birth, a.mobile, a.pan, a.employment_type, a.is_staff, "
                              "a.residency_status" + where + " ORDER BY e.updated_at DESC LIMIT %s", [*params, LIST_LIMIT])
        counts = {r["status"]: r["n"] for r in by_status.fetchall()}
        rows = listed.fetchall()
    return {"counts": counts, "enquiries": [view(r) for r in rows]}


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
    for k in ("declared_net_income", "declared_credit_history", "other_lender_emi", "requested_amount", "requested_tenure_months"):
        v = getattr(body, k)
        if v is not None:
            inputs[k] = str(v) if isinstance(v, Decimal) else v
    if body.documents_available is not None:
        inputs["documents_available"] = sorted(set(body.documents_available))
    else:  # a code retired by a later rule set (e.g. the one-year ITR) is dropped, not refused
        inputs["documents_available"] = sorted(set(inputs["documents_available"]) & known_codes(rs))
    if inputs.get("credit") is None:  # never checked (saved before the check) or the check failed: try again now
        inputs["credit"] = credit_for(conn, lakehouse, today, row)
    if body.income_credited_here is not None:
        if body.income_credited_here and row["bank_relationship"] != "ETB":
            raise HTTPException(422, "A new-to-bank customer has no Bank of Baroda account for the income to be credited to")
        inputs["income_credited_here"] = body.income_credited_here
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
    inputs = dict(row["indicative"]["inputs"]) | {"credit": credit}
    inputs["documents_available"] = sorted(set(inputs["documents_available"]) & known_codes(rs))
    est = compute(rs, row, inputs, today)
    with staff_tx(conn, staff.user_id, staff.role):
        done = conn.execute("UPDATE enquiries SET indicative = %s, docs_checklist = %s, version = version + 1, updated_at = now() "
                            "WHERE id = %s AND version = %s AND status = 'DRAFT' RETURNING id",
                            (json.dumps(est), json.dumps(est["documents"]), enquiry_id, body.expected_version)).fetchone()
        if done is None:
            raise HTTPException(409, "The enquiry changed since you opened it. Reload it and try again.")
    return view(load(conn, enquiry_id))


@router.post("/enquiries/{enquiry_id}/convert", status_code=201)
def convert_enquiry(enquiry_id: UUID, body: Convert, staff: Staff = Depends(require_permission("application.intake")), conn=Depends(get_conn)):
    """The customer has chosen to apply formally. Creates the application (INTAKE) and its requested terms; nothing else starts."""
    with staff_tx(conn, staff.user_id, staff.role):
        row = conn.execute("SELECT * FROM enquiries WHERE id = %s FOR UPDATE", (enquiry_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Enquiry not found")
        if row["status"] != "DRAFT":
            raise HTTPException(409, f"This enquiry is already {row['status']}")
        if row["version"] != body.expected_version:
            raise HTTPException(409, "The enquiry changed since you opened it. Reload it and try again.")
        ind = row["indicative"]
        rate_bp = int(round(Decimal(ind["rate_range_percent"][1]) * 100))  # requested at the top of the indicative range, confirmed at assessment
        inp = ind["inputs"]  # the draft's declared figures are frozen onto the application
        app = conn.execute("INSERT INTO applications (enquiry_id, applicant_id, requested_amount, requested_tenure_months, declared_monthly_net, existing_monthly_emi, "
                           "declared_credit_history, income_credited_here, created_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id, reference, status, version",
                           (enquiry_id, row["applicant_id"], row["requested_amount"], row["requested_tenure_months"], Decimal(inp["declared_net_income"]),
                            Decimal(inp["other_lender_emi"]), inp["declared_credit_history"], bool(inp.get("income_credited_here")), staff.user_id)).fetchone()
        conn.execute("INSERT INTO application_terms (application_id, kind, amount, rate_bp, tenure_months, created_by) VALUES (%s, 'REQUESTED', %s, %s, %s, %s)",
                     (app["id"], row["requested_amount"], rate_bp, row["requested_tenure_months"], staff.user_id))
        conn.execute("UPDATE enquiries SET status = 'CONVERTED', converted_application_id = %s, version = version + 1, updated_at = now() WHERE id = %s", (app["id"], enquiry_id))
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
