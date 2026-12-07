"""Formal application: intake, new-to-bank registration details, the document checklist, and document upload.

Intake (Loan Officer, application in INTAKE):
  * Complete the applicant's contact and KYC details. A new-to-bank applicant's identity details are entered here; an existing customer's
    identity comes from the bank's records and is not edited from a loan application.
  * Complete intake: the document checklist is worked out once from the active rule set and the bank's current records, frozen on the
    application, and the application moves to DOCS_PENDING.
Documents (Loan Officer, INTAKE / DOCS_PENDING / DISCREPANCY): uploaded through the backend into a private bucket, type checked from the
file's own bytes, hashed, never overwritten or deleted. A wrong file is withdrawn with a reason. Viewing uses a 60-second signed URL and
is recorded in the audit trail.

Nothing here verifies documents, reads them with OCR, or assesses the application: that is Phase 7 onward.
"""

import hashlib
import json
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app import jobs, kyc
from app.auth import Staff, require_permission
from app.config import settings
from app.db import get_conn, staff_tx
from app.lakehouse import get_lakehouse
from app import income_proof
from app.policy import engine, finance, indicative, ruleset
from app.routers.enquiries import LIST_LIMIT, active_rule_set, in_period, bank_facts, get_today
from app.sanction import charges, key_facts, rupees
from app.storage import MAX_BYTES, get_storage, sniff

router = APIRouter(tags=["applications"])

# which physical documents satisfy each checklist requirement
ACCEPTS = {
    "PHOTOGRAPH": {"PHOTOGRAPH"}, "PAN_CARD": {"PAN_CARD"},
    "ADDRESS_PROOF": {"AADHAAR_MASKED", "PASSPORT", "DRIVING_LICENCE"}, "SALARY_SLIPS_3M": {"SALARY_SLIP"}, "ITR_1Y": {"ITR"}, "ITR_2Y": {"ITR"},
    "BUSINESS_PROOF": {"BUSINESS_PROOF"}, "PENSION_PROOF": {"PENSION_ORDER"}, "BANK_STATEMENT_6M": {"BANK_STATEMENT"},
    "SUPPORTING": {"EMPLOYMENT_PROOF", "OTHER"},  # optional extra evidence, never on the checklist
}
UPLOAD_STATUSES = ("INTAKE", "DOCS_PENDING", "DISCREPANCY")
EXTENSIONS = {"pdf": {"pdf"}, "png": {"png"}, "jpg": {"jpg", "jpeg"}}
APP_STATUS = Literal["INTAKE", "DOCS_PENDING", "DISCREPANCY", "DOCS_VERIFIED", "AI_ASSESSED", "FORWARDED", "UNDER_REVIEW", "APPROVED", "DECLINED",
                     "RECONSIDERATION", "SANCTIONED", "DISBURSED"]


class ApplicantDetails(BaseModel):
    # contact and address: any applicant
    email: str | None = Field(default=None, max_length=200, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    address_line: str | None = Field(default=None, min_length=5, max_length=200)
    city: str | None = Field(default=None, min_length=2, max_length=60, pattern=r"^[A-Za-z][A-Za-z .-]+$")
    state: str | None = Field(default=None, min_length=2, max_length=60, pattern=r"^[A-Za-z][A-Za-z .&-]+$")
    pincode: str | None = Field(default=None, pattern=r"^[1-9]\d{5}$")
    # identity: new-to-bank applicants only
    gender: Literal["M", "F", "O"] | None = None
    pan: str | None = Field(default=None, pattern=r"^(SYNP\d{7}[A-Z]|[A-Z]{5}\d{4}[A-Z])$", description="the synthetic SYNP form, or a real PAN when testing with genuine documents")
    residency_status: Literal["RESIDENT", "NRI"] | None = None
    is_staff: bool | None = None


IDENTITY = ("gender", "pan", "residency_status", "is_staff")


class CompleteIntake(BaseModel):
    expected_version: int


class IncomeAccount(BaseModel):
    income_credited_here: bool = Field(description="staff confirm the income is credited to this Bank of Baroda account")


class Withdraw(BaseModel):
    reason: str = Field(min_length=10, max_length=500)


# ---------------------------------------------------------------- helpers
APP_SQL = ("SELECT ap.*, a.customer_id, a.bank_relationship, a.full_name, a.date_of_birth, a.gender, a.mobile, a.email, a.pan, a.residency_status, "
           "a.is_staff, a.employment_type, a.address_line, a.city, a.state, a.pincode, e.docs_checklist AS enquiry_checklist, "
           "e.reference AS enquiry_reference, e.indicative -> 'inputs' AS enquiry_inputs, e.indicative AS enquiry_estimate, "
           "EXISTS (SELECT 1 FROM enquiry_documents x WHERE x.enquiry_id = ap.enquiry_id AND x.reading ?| array['accepted', 'accepted_checks'] AND NOT x.reading ? 'removed') AS problem_passed "
           "FROM applications ap JOIN applicants a ON a.id = ap.applicant_id LEFT JOIN enquiries e ON e.id = ap.enquiry_id WHERE ap.id = %s")


def found(row: dict | None) -> dict:
    if row is None:
        raise HTTPException(404, "Application not found")
    return row


def load(conn, app_id: UUID) -> dict:
    return found(conn.execute(APP_SQL, (app_id,)).fetchone())


def checklist_status(row: dict, docs: list[dict], provisional: dict | None = None) -> dict:
    """The frozen checklist after intake; before that, the provisional one from the enquiry. Each requirement shows its live uploads.
    `items` lists every document that may be filed: `group` marks the alternatives of an any-of group (one of them is enough) and
    `optional` one that is accepted but never required."""
    frozen = row["documents_checklist"]
    enquiry = row["enquiry_checklist"] or {}
    base = frozen or provisional or {k: enquiry.get(k, []) for k in ("required", "any_of", "optional", "waived")}
    live = [d for d in docs if d["status"] != "WITHDRAWN"]
    count = lambda code: sum(1 for d in live if d["requirement"] == code)  # noqa: E731
    item = lambda r, **extra: {**r, "accepts": sorted(ACCEPTS[r["code"]]), "uploaded": count(r["code"]), **extra}  # noqa: E731
    items = ([item(r) for r in base["required"]]
             + [item(o, group=g["group"], group_label=g["label"]) for g in base.get("any_of", []) for o in g["options"]]
             + [item(r, optional=True) for r in base.get("optional", [])])
    groups_done = all(any(count(o["code"]) for o in g["options"]) for g in base.get("any_of", []))
    return {"frozen": frozen is not None, "items": items, "waived": base["waived"],
            "all_uploaded": all(count(r["code"]) for r in base["required"]) and groups_done,
            "basis": frozen.get("basis") if frozen else None, "policy": frozen.get("policy") if frozen else None}


def provisional_checklist(conn, row: dict) -> dict | None:
    """Before intake: the enquiry's checklist, unless the income-account tick has changed since the enquiry; then it is redone with the
    new answer (intake completion redoes it anyway, from today's bank records)."""
    inputs = row.get("enquiry_inputs") or {}
    if row["documents_checklist"] is not None or row["income_credited_here"] == bool(inputs.get("income_credited_here")):
        return None
    return indicative.documents(active_rule_set(conn), indicative.EnquiryInput(
        bank_relationship=row["bank_relationship"], declared_credit_history=row["declared_credit_history"] or "UNKNOWN", date_of_birth=row["date_of_birth"],
        employment_type=row["employment_type"], declared_net_income=Decimal(1), other_lender_emi=Decimal(0), requested_amount=row["requested_amount"],
        requested_tenure_months=row["requested_tenure_months"], as_of=date.today(), kyc_current=bool((inputs.get("bank_facts") or {}).get("kyc_current")),
        income_at_bob=row["bank_relationship"] == "ETB" and row["income_credited_here"]))


def checklist_codes(checklist: dict) -> set[str]:
    """Every requirement a document may be filed under on this checklist."""
    return ({r["code"] for r in checklist["required"]} | {o["code"] for g in checklist.get("any_of", []) for o in g["options"]}
            | {r["code"] for r in checklist.get("optional", [])})


def doc_view(d: dict) -> dict:
    return {"id": str(d["id"]), "requirement": d["requirement"], "doc_type": d["doc_type"], "original_name": d["original_name"], "mime_type": d["mime_type"],
            "size_bytes": d["size_bytes"], "sha256": d["sha256"], "status": d["status"], "uploaded_at": d["uploaded_at"].isoformat(),
            "withdrawn_reason": d["withdrawn_reason"], "auto_verified": bool(d.get("auto_verified")), "processing_note": d.get("processing_note")}


LATEST_CHANGE_SQL = "SELECT id, after_terms, changed_at FROM term_changes WHERE application_id = %s ORDER BY changed_at DESC, id DESC LIMIT 1"
# the engine's terms, with the amount asked for beside them (never above the scheme's largest loan)
ELIGIBLE_SQL = ("SELECT t.amount, t.rate_bp, t.tenure_months, least(ap.requested_amount, (r.content #>> '{parameters,loan.max_amount,value}')::numeric) AS asked "
                "FROM application_terms t JOIN applications ap ON ap.id = t.application_id LEFT JOIN policy_rule_sets r ON r.id = t.policy_rule_set_id "
                "WHERE t.application_id = %s AND t.kind = 'ELIGIBLE' ORDER BY t.seq DESC LIMIT 1")


def terms_from(change: dict | None, e: dict | None) -> dict | None:
    """The loan that goes ahead: a Branch Manager's change of terms, else the amount the customer asked for at the assessed rate. None when
    the engine found no loan possible."""
    if change:
        t = change["after_terms"]
        return {"amount": Decimal(str(t["amount"])), "rate_bp": int(t["rate_bp"]), "tenure_months": int(t["tenure_months"]), "source": "TERM_CHANGE",
                "term_change_id": change["id"]}
    if e:
        return {"amount": e["asked"], "rate_bp": e["rate_bp"], "tenure_months": e["tenure_months"], "source": "ELIGIBLE" if e["asked"] == e["amount"] else "REQUESTED",
                "term_change_id": None}
    return None


def view(conn, row: dict) -> dict:
    record = kyc.record_query(row)
    with conn.pipeline():  # the four reads in one round trip to the database: sent together, then read once the block ends
        docs = conn.execute("SELECT * FROM documents WHERE application_id = %s ORDER BY uploaded_at", (row["id"],))
        terms = conn.execute("SELECT kind, amount, rate_bp, tenure_months, created_at FROM application_terms WHERE application_id = %s ORDER BY created_at",
                             (row["id"],))
        change, eligible = conn.execute(LATEST_CHANGE_SQL, (row["id"],)), conn.execute(ELIGIBLE_SQL, (row["id"],))
        # the rules it was assessed under, or today's before that
        rules = conn.execute("SELECT content FROM policy_rule_sets WHERE id = %s OR (%s::uuid IS NULL AND status = 'ACTIVE')", (row["policy_rule_set_id"], row["policy_rule_set_id"]))
        profile = conn.execute(*record) if record else None
        kyc_docs = conn.execute(*kyc.current_documents_query(record)) if record else None
    docs, terms = docs.fetchall(), terms.fetchall()
    p, rules = profile.fetchone() if profile else None, rules.fetchone()
    last = lambda kind: next((t for t in reversed(terms) if t["kind"] == kind), None)  # noqa: E731
    approved = last("APPROVED")
    loan = approved or terms_from(change.fetchone(), eligible.fetchone()) or last("REQUESTED")
    fees = charges(ruleset.validate(rules["content"]), f"{row['bank_relationship']}_EST", approved and approved["created_at"]) if loan and rules else None
    return {
        "id": str(row["id"]), "reference": row["reference"], "status": row["status"], "version": row["version"], "enquiry_reference": row["enquiry_reference"],
        "applicant": {k: (str(row[k]) if isinstance(row[k], date) else row[k]) for k in ("customer_id", "bank_relationship", "full_name", "date_of_birth", "gender",
                      "mobile", "email", "pan", "residency_status", "is_staff", "employment_type", "address_line", "city", "state", "pincode")},
        "requested": {"amount": str(row["requested_amount"]), "tenure_months": row["requested_tenure_months"]},
        "declared": {"monthly_net": str(row["declared_monthly_net"]) if row["declared_monthly_net"] is not None else None,
                     "other_lender_emi": str(row["existing_monthly_emi"]) if row["existing_monthly_emi"] is not None else None,
                     "credit_history": row["declared_credit_history"]},
        "terms": [{"kind": t["kind"], "amount": str(t["amount"]), "rate_percent": f"{Decimal(t['rate_bp']) / 100:.2f}", "tenure_months": t["tenure_months"],
                   "emi": str(finance.emi(t["amount"], t["rate_bp"], t["tenure_months"]))} for t in terms],
        "loan": key_facts(loan, fees, date.today()) | {"approved": approved is not None} if fees else None,
        "risk": risk(row, terms, loan),
        "income_credited_here": row["income_credited_here"],
        "intake": {"completed": row["intake_completed_at"] is not None,
                   "completed_at": row["intake_completed_at"].isoformat() if row["intake_completed_at"] else None, "missing_details": missing_details(row)},
        "checklist": checklist_status(row, docs, provisional_checklist(conn, row)), "documents": [doc_view(d) for d in docs],
        "kyc": kyc_on_file(row, p, kyc_docs.fetchall() if p else []),
        "created_at": row["created_at"].isoformat(), "updated_at": row["updated_at"].isoformat(),
    }


def risk(row: dict, terms: list[dict], loan: dict | None) -> dict | None:
    """The AI's view of the loan going ahead in one word (Good, Moderate or Risky) with the reason: from the checks already done at the enquiry (the
    documents read, the CIBIL score, the EMIs against the income), then brought in line with the formal assessment once there is one.
    Demo assumption: 750 or more and at most 80% of the EMI limit is Good. It decides nothing: a person does."""
    est, rec = row.get("enquiry_estimate") or {}, row.get("ai_recommendation")
    word = why = None
    if est.get("existing_emis") is not None:
        score = (est.get("credit") or {}).get("score")
        income, limit = Decimal(est.get("income_used") or 0), Decimal(est.get("foir_limit_percent") or 50)
        emis = Decimal(est["existing_emis"]) + (finance.emi(loan["amount"], loan["rate_bp"], loan["tenure_months"]) if loan else 0)
        share = emis * 100 / income if income else None
        if score is not None and 0 <= score < 650:
            word, why = "Risky", f"CIBIL score {score} is below 650"
        elif share is not None and share > limit:
            word, why = "Risky", f"All EMIs would take {share:.0f}% of the income; the limit is {limit}%"
        elif share is not None and not est.get("likely_eligible", True):
            word, why = "Risky", "Not eligible on the enquiry's checks"
        elif share is None:
            word, why = "Moderate", "The income is not known yet"
        elif score is None or score < 750:
            word, why = "Moderate", f"CIBIL score {score}" if score is not None and score >= 0 else "No CIBIL score"
        elif share > limit * Decimal("0.8"):
            word, why = "Moderate", f"All EMIs would take {share:.0f}% of the income; the limit is {limit}%"
        elif row.get("problem_passed"):
            word, why = "Moderate", "A document problem was passed by staff"
        else:
            word, why = "Good", f"CIBIL score {score}; all EMIs would take {share:.0f}% of the income"
    if rec == engine.REC_NO:
        return {"word": "Risky", "why": why if word == "Risky" else "The formal assessment found the request potentially ineligible"}
    best = next((t for t in reversed(terms) if t["kind"] == "ELIGIBLE"), None)
    if loan and best and loan["amount"] > best["amount"]:  # more than the assessment recommends is never better than the checks say
        return {"word": "Risky", "why": why if word == "Risky" else f"More than the recommended {rupees(best['amount'])}"}
    if rec == engine.REC_REFER and word != "Risky":
        return {"word": "Moderate", "why": why if word == "Moderate" else "The formal assessment refers it for further review"}
    if rec == engine.REC_OK and word != "Good":
        return {"word": "Moderate" if word else "Good", "why": why or "Recommended by the formal assessment"}
    return {"word": word, "why": why} if word else None


def kyc_on_file(row: dict, p: dict | None, docs: list[dict]) -> dict | None:
    """The customer's KYC record and its current documents: reused when verified and unchanged, so PAN and address proof are not asked for again."""
    if p is None:
        return None
    return {"profile_id": str(p["id"]), "kyc_status": p["kyc_status"], "verified_on": p["verified_on"].isoformat() if p["verified_on"] else None,
            "version": p["version"], "is_current": kyc.is_current(p), "reused": row["bank_relationship"] == "ETB" and kyc.is_current(p),
            "documents": [kyc.doc_view(d) for d in docs]}


STATES = ("Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Gujarat", "Haryana", "Himachal Pradesh", "Jharkhand", "Karnataka",
          "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu",
          "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal", "Delhi", "Puducherry", "Chandigarh", "Jammu and Kashmir", "Ladakh")


def parse_address(text: str | None) -> dict:
    """An address as printed on an Aadhaar, passport or driving licence ("67, 1st Cross Road, Bengaluru, Karnataka 560005") split into
    line, city, state and PIN code. Only what is clearly there: a part that cannot be told apart is left out."""
    if not text:
        return {}
    pin = re.search(r"(?<!\d)([1-9]\d{5})(?!\d)", text)
    rest = re.sub(r"(?<!\d)[1-9]\d{5}(?!\d)", "", text).strip(" ,-")
    state = next((s for s in STATES if re.search(rf"\b{re.escape(s)}\s*$", rest, re.I)), None)
    if state:
        rest = re.sub(rf"\b{re.escape(state)}\s*$", "", rest, flags=re.I).strip(" ,-")
    parts = [p.strip() for p in rest.split(",") if p.strip()]
    city = parts.pop() if state and len(parts) >= 2 else None
    line = ", ".join(parts) if city else None
    out = {"address_line": line, "city": city, "state": state, "pincode": pin.group(1) if pin else None}
    return {k: v for k, v in out.items() if v}


def autofill_details(conn, lakehouse, row: dict, staff: Staff) -> list[str]:
    """Fills the applicant's missing email and address, never changing one already there: first from the bank's and PAN records (as a
    KYC pull would give them), then the address printed on the applicant's ID proof as the AI read it. Returns what was filled."""
    missing = [k for k in ("email", "address_line", "city", "state", "pincode") if not row.get(k)]
    if not missing or row["status"] != "INTAKE" or row.get("intake_completed_at"):
        return []
    found: dict = {}
    try:
        rec = lakehouse.credit_record(customer_id=row["customer_id"]) if row.get("customer_id") else lakehouse.credit_record(pan=row["pan"]) if row.get("pan") else None
    except Exception:  # noqa: BLE001  the records are a convenience here; the ID proof and the officer remain
        rec = None
    for k in missing:
        if rec and rec.get(k) and str(rec[k]).strip():
            found[k] = str(rec[k]).strip()
    if any(k not in found for k in missing if k != "email"):
        for f in conn.execute("SELECT f.value FROM document_fields f JOIN documents d ON d.id = f.document_id WHERE d.application_id = %s AND f.field = 'address' "
                              "AND f.value IS NOT NULL AND d.status IN ('EXTRACTED', 'VERIFIED') ORDER BY d.status = 'VERIFIED' DESC", (row["id"],)).fetchall():
            for k, v in parse_address(f["value"]).items():
                if k in missing:
                    found.setdefault(k, v)
    ok = {}
    for k, v in found.items():
        try:
            ok |= ApplicantDetails(**{k: v}).model_dump(exclude_none=True)  # the same rules as an officer's entry
        except ValueError:  # a value that fails them is left for the officer; the others are still filled
            continue
    found = ok
    if not found:
        return []
    with staff_tx(conn, staff.user_id, staff.role):
        sets = ", ".join(f"{k} = %s" for k in found)
        conn.execute(f"UPDATE applicants SET {sets} WHERE id = %s", [*found.values(), row["applicant_id"]])  # noqa: S608
    return sorted(found)


def missing_details(row: dict) -> list[str]:
    """What must be on file before intake can be completed: identity for KYC, a current address, and an email for the sanction pack."""
    return [k for k in ("pan", "email", "address_line", "city", "state", "pincode") if not row.get(k)]


def require_intake_open(row: dict) -> None:
    if row["status"] != "INTAKE" or row["intake_completed_at"] is not None:
        raise HTTPException(409, f"Intake is already complete (status {row['status']})")


# ---------------------------------------------------------------- read
@router.get("/applications")
def list_applications(status: APP_STATUS | None = None, q: str | None = Query(default=None, max_length=60),
                      since: datetime | None = None, until: datetime | None = None,
                      staff: Staff = Depends(require_permission("application.view")), conn=Depends(get_conn)):
    # `counts`: every status's exact total for the same search (whatever the status filter), so a figure never says "50+"
    where, params = " FROM applications ap JOIN applicants a ON a.id = ap.applicant_id WHERE true", []
    if q:
        s = q.strip()
        if re.fullmatch(r"(?i)APP-\d{4}-\d{6}", s):
            where += " AND ap.reference = %s"
            params.append(s.upper())
        elif re.fullmatch(r"[6-9]\d{9}", s):
            where += " AND a.mobile = %s"
            params.append(s)
        else:
            where += " AND (a.full_name ILIKE %s OR a.customer_id = %s)"
            params += [f"%{s}%", s.upper()]
    period, period_params = in_period("ap.updated_at", since, until)
    where, params = where + period, params + period_params
    with conn.pipeline():  # both queries in one round trip
        by_status = conn.execute("SELECT ap.status, count(*) AS n" + where + " GROUP BY 1", params)
        if status:
            where += " AND ap.status = %s"
            params = [*params, status]
        listed = conn.execute("SELECT ap.id, ap.reference, ap.status, ap.version, ap.requested_amount, ap.requested_tenure_months, ap.updated_at, "
                              "ap.intake_completed_at, a.full_name, a.customer_id, a.bank_relationship, a.mobile" + where
                              + " ORDER BY ap.updated_at DESC LIMIT %s", [*params, LIST_LIMIT])
    counts = {r["status"]: r["n"] for r in by_status.fetchall()}  # read after the block: inside it, each read waits for its own round trip
    rows = listed.fetchall()
    return {"counts": counts, "applications": [{"id": str(r["id"]), "reference": r["reference"], "status": r["status"], "version": r["version"], "full_name": r["full_name"],
                              "customer_id": r["customer_id"], "relationship": r["bank_relationship"], "requested_amount": str(r["requested_amount"]),
                              "requested_tenure_months": r["requested_tenure_months"], "intake_completed": r["intake_completed_at"] is not None,
                              "updated_at": r["updated_at"].isoformat()} for r in rows]}


@router.get("/applications/{app_id}")
def get_application(app_id: UUID, staff: Staff = Depends(require_permission("application.view")), conn=Depends(get_conn)):
    return view(conn, load(conn, app_id))


# ---------------------------------------------------------------- intake
@router.patch("/applications/{app_id}/applicant")
def update_applicant(app_id: UUID, body: ApplicantDetails, staff: Staff = Depends(require_permission("application.intake")), conn=Depends(get_conn)):
    row = load(conn, app_id)
    require_intake_open(row)
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    if not changes:
        raise HTTPException(422, "Nothing to change")
    if row["bank_relationship"] == "ETB" and set(changes) & set(IDENTITY):
        raise HTTPException(422, "An existing customer's identity details come from the bank's records and are updated through KYC, not from a loan application")
    with staff_tx(conn, staff.user_id, staff.role):
        # the applicant record is shared: once another application of this person has moved past intake, its details are what that
        # application was processed on, so they are not edited from here
        other = conn.execute("SELECT reference FROM applications WHERE applicant_id = %s AND id <> %s AND status <> 'INTAKE' LIMIT 1",
                             (row["applicant_id"], app_id)).fetchone()
        if other:
            raise HTTPException(409, f"This applicant's details are in use by {other['reference']}, which is past intake; they cannot be changed here")
        sets = ", ".join(f"{k} = %s" for k in changes)
        conn.execute(f"UPDATE applicants SET {sets} WHERE id = %s", [*(v.strip() if isinstance(v, str) else v for v in changes.values()), row["applicant_id"]])  # noqa: S608
    return view(conn, load(conn, app_id))


@router.post("/applications/{app_id}/intake/autofill")
def autofill_intake(app_id: UUID, staff: Staff = Depends(require_permission("application.intake")), conn=Depends(get_conn), lakehouse=Depends(get_lakehouse)):
    """Fills the details still missing as the intake opens: the officer does not wait for the documents to be read first."""
    return {"filled": autofill_details(conn, lakehouse, load(conn, app_id), staff)}


STEP = {"DOCS_PENDING": "Intake completed", "DISCREPANCY": "Discrepancy found", "DOCS_VERIFIED": "Documents confirmed", "AI_ASSESSED": "AI assessment done",
        "FORWARDED": "Sent for review", "UNDER_REVIEW": "Review started", "APPROVED": "Approved", "DECLINED": "Declined", "RECONSIDERATION": "Reconsideration",
        "SANCTIONED": "Sanction letter issued", "DISBURSED": "Loan disbursed", "APPLICATION_TAKEOVER": "Taken over", "REFERRED_TO_BRANCH_MANAGER": "Forwarded to the Branch Manager",
        "TERM_CHANGE": "Terms adjusted", "DECISION_OVERRIDE": "Decision differs from the AI's"}
TONE = {"DISCREPANCY": "watch", "DECLINED": "problem", "DECISION_OVERRIDE": "watch"}


@router.get("/applications/{app_id}/audit-trail")
def audit_trail(app_id: UUID, staff: Staff = Depends(require_permission("application.view")), conn=Depends(get_conn)):
    """The whole journey in short, oldest first: from the enquiry (started, documents, problems passed, converted) to where it is now."""
    with conn.pipeline():  # one round trip
        a = conn.execute("SELECT reference, enquiry_id, created_by, created_at FROM applications WHERE id = %s", (app_id,))
        e = conn.execute("SELECT e.* FROM enquiries e JOIN applications ap ON ap.enquiry_id = e.id WHERE ap.id = %s", (app_id,))
        files = conn.execute("SELECT d.doc_type, d.original_name, d.reading, d.uploaded_by, d.uploaded_at FROM enquiry_documents d JOIN applications ap ON ap.enquiry_id = d.enquiry_id "
                             "WHERE ap.id = %s ORDER BY d.uploaded_at", (app_id,))
        checked = conn.execute("SELECT count(*) AS n, max(reviewed_at) AS at FROM documents WHERE application_id = %s AND auto_verified AND status = 'VERIFIED'", (app_id,))
        events = conn.execute("SELECT event_type, actor_type, actor_id, actor_role, before_state, after_state, reason, occurred_at FROM audit_events WHERE application_id = %s AND event_type IN "
                              "('STATUS_TRANSITION', 'APPLICATION_TAKEOVER', 'REFERRED_TO_BRANCH_MANAGER', 'TERM_CHANGE', 'DECISION_OVERRIDE') ORDER BY id", (app_id,))
        people = conn.execute("SELECT user_id, full_name, role FROM staff_profiles")
        asked = conn.execute("SELECT actor_id, occurred_at, (v.after_state ->> 'requested_amount')::numeric AS amount, (v.after_state ->> 'requested_tenure_months')::int AS months "
                             "FROM audit_events v JOIN applications ap ON v.entity_id = ap.enquiry_id::text WHERE ap.id = %s AND v.event_type IN ('ENQUIRY_INSERT', 'ENQUIRY_UPDATE') "
                             "ORDER BY v.id", (app_id,))
    a, e, files, checked, events = found(a.fetchone()), e.fetchone(), files.fetchall(), checked.fetchone(), events.fetchall()
    people = {str(r["user_id"]): r for r in people.fetchall()}
    asked = [r for r in asked.fetchall() if r["amount"] is not None]
    out = []

    def add(at, title, by=None, note=None, tone="neutral", role=None):
        who = people.get(str(by)) if by else None
        out.append({"at": (datetime.fromisoformat(at) if isinstance(at, str) else at).isoformat(), "title": title, "by": who["full_name"] if who else None,
                    "role": role or (who["role"] if who else None), "note": note, "tone": tone})

    def loan(amount, months):
        return f"{rupees(amount)} for {months} months"

    if e:
        first = (asked[0]["amount"], asked[0]["months"]) if asked else (e["requested_amount"], e["requested_tenure_months"])
        for was, now in zip(asked, asked[1:]):  # the request as it was changed on the draft, such as to the recommended loan
            if (was["amount"], was["months"]) != (now["amount"], now["months"]):
                add(now["occurred_at"], "Loan request changed", now["actor_id"], f"{loan(was['amount'], was['months'])}, now {loan(now['amount'], now['months'])}")
        score = ((e["indicative"] or {}).get("credit") or {}).get("score")
        add(e["created_at"], "Enquiry started", e["created_by"], " · ".join([e["reference"], loan(*first)]
                                                                          + ([f"CIBIL score {score}" if score >= 0 else "No CIBIL score"] if score is not None else [])))
        batch: list[dict] = []  # uploads within 10 minutes of each other by one person are one step
        for d in [*files, None]:
            if batch and (d is None or d["uploaded_by"] != batch[-1]["uploaded_by"] or (d["uploaded_at"] - batch[-1]["uploaded_at"]).total_seconds() > 600):
                kinds: dict[str, int] = {}
                for x in batch:
                    k = income_proof.LABEL[x["doc_type"]]
                    kinds[k] = kinds.get(k, 0) + 1
                add(batch[-1]["uploaded_at"], "Documents uploaded, read by AI", batch[0]["uploaded_by"], ", ".join(f"{k} x {n}" if n > 1 else k for k, n in kinds.items()))
                batch = []
            if d:
                batch.append(d)
        for d in files:
            r = d["reading"] or {}
            if r.get("accepted"):
                add(r["accepted"]["at"], "Problem verified and passed", r["accepted"]["by"], "; ".join(r.get("problems", [])), "watch")
            for c in r.get("accepted_checks", []):
                add(c["at"], "Problem verified and passed", c["by"], c["text"].replace("the bank statement's credits", "the bank statement's monthly average is"), "watch")
            if r.get("removed"):
                add(r["removed"]["at"], "Document removed", r["removed"]["by"], d["original_name"], "watch")
    add(a["created_at"], "Converted to application", a["created_by"], a["reference"])
    if checked["n"] and checked["at"]:
        add(checked["at"], "Documents verified by AI", None, f"{checked['n']} document{'s' if checked['n'] > 1 else ''}", "good")
    for x in events:
        code = (x["after_state"] or {}).get("status") if x["event_type"] == "STATUS_TRANSITION" else x["event_type"]
        title = "Discrepancy resolved" if code == "DOCS_PENDING" and (x["before_state"] or {}).get("status") == "DISCREPANCY" else STEP.get(code, str(code).replace("_", " ").capitalize())
        add(x["occurred_at"], title, x["actor_id"], x["reason"], TONE.get(code, "good"), x["actor_role"])
    return {"steps": sorted(out, key=lambda s: datetime.fromisoformat(s["at"]))}


@router.patch("/applications/{app_id}/income-account")
def set_income_account(app_id: UUID, body: IncomeAccount, staff: Staff = Depends(require_permission("application.intake")), conn=Depends(get_conn)):
    """Whether the income is credited to this Bank of Baroda account (existing customers only). Decides whether a bank statement is
    needed and whether the bank's own salary records count as income evidence. Fixed once intake is complete."""
    row = load(conn, app_id)
    require_intake_open(row)
    if body.income_credited_here and row["bank_relationship"] != "ETB":
        raise HTTPException(422, "A new-to-bank customer has no Bank of Baroda account for the income to be credited to")
    with staff_tx(conn, staff.user_id, staff.role):
        conn.execute("UPDATE applications SET income_credited_here = %s WHERE id = %s", (body.income_credited_here, app_id))
    return view(conn, load(conn, app_id))


@router.post("/applications/{app_id}/intake/complete")
def complete_intake(app_id: UUID, body: CompleteIntake, staff: Staff = Depends(require_permission("application.intake")), conn=Depends(get_conn),
                    lakehouse=Depends(get_lakehouse), today: date = Depends(get_today)):
    rs = active_rule_set(conn)
    row = load(conn, app_id)
    require_intake_open(row)
    if row["version"] != body.expected_version:
        raise HTTPException(409, "The application changed since you opened it. Reload it and try again.")
    if autofill_details(conn, lakehouse, row, staff):
        row = load(conn, app_id)
    missing = missing_details(row)
    if missing:
        raise HTTPException(422, f"Complete the applicant's details first: {', '.join(missing)}")
    facts = {}
    if row["bank_relationship"] == "ETB":  # today's bank records decide the waivers, not those seen at enquiry time
        c = lakehouse.customer(row["customer_id"])
        if c is None:
            raise HTTPException(409, "The customer's bank record could not be found")
        facts = bank_facts(c)
        record = kyc.profile(conn, customer_id=row["customer_id"])
        if record is not None:  # the KYC record (with any updates since account opening) is the authority on whether KYC is current
            facts["kyc_status"], facts["kyc_current"] = record["kyc_status"], kyc.is_current(record)
    docs = indicative.documents(rs, indicative.EnquiryInput(
        bank_relationship=row["bank_relationship"], declared_credit_history=row["declared_credit_history"] or "UNKNOWN", date_of_birth=row["date_of_birth"],
        employment_type=row["employment_type"], declared_net_income=row["declared_monthly_net"] or Decimal(1), other_lender_emi=row["existing_monthly_emi"] or Decimal(0),
        requested_amount=row["requested_amount"], requested_tenure_months=row["requested_tenure_months"], as_of=today,
        kyc_current=bool(facts.get("kyc_current")), income_at_bob=row["bank_relationship"] == "ETB" and row["income_credited_here"], is_staff=bool(row["is_staff"]),
        is_nri=row["residency_status"] == "NRI"))
    rule_set_id = conn.execute("SELECT id FROM policy_rule_sets WHERE scheme = %s AND status = 'ACTIVE'", (rs.scheme,)).fetchone()["id"]
    checklist = {"required": docs["required"], "any_of": docs["any_of"], "optional": docs["optional"], "waived": docs["waived"], "policy": rs.identity,
                 "rule_set_id": str(rule_set_id),
                 "basis": {"bank_relationship": row["bank_relationship"], "employment_type": row["employment_type"], "kyc_status": facts.get("kyc_status"),
                           "kyc_current": bool(facts.get("kyc_current")), "income_at_bob": row["bank_relationship"] == "ETB" and row["income_credited_here"]},
                 "frozen_at": datetime.now(timezone.utc).isoformat()}
    with staff_tx(conn, staff.user_id, staff.role):
        done = conn.execute("UPDATE applications SET documents_checklist = %s, intake_completed_by = %s, intake_completed_at = now() "
                            "WHERE id = %s AND version = %s AND status = 'INTAKE' AND intake_completed_at IS NULL RETURNING id",
                            (json.dumps(checklist), staff.user_id, app_id, body.expected_version)).fetchone()
        if done is None:
            raise HTTPException(409, "The application changed since you opened it. Reload it and try again.")
        conn.execute("SELECT app_transition(%s, 'DOCS_PENDING', %s, 'STAFF', %s, NULL)", (app_id, body.expected_version, staff.user_id))
    return view(conn, load(conn, app_id))


# ---------------------------------------------------------------- documents
@router.put("/applications/{app_id}/documents", status_code=201)
async def upload_document(app_id: UUID, request: Request, background: BackgroundTasks,
                          requirement: Literal["PHOTOGRAPH", "PAN_CARD", "ADDRESS_PROOF", "SALARY_SLIPS_3M", "ITR_1Y", "ITR_2Y",
                                               "BUSINESS_PROOF", "PENSION_PROOF", "BANK_STATEMENT_6M", "SUPPORTING"],
                          doc_type: Literal["PHOTOGRAPH", "PAN_CARD", "AADHAAR_MASKED", "PASSPORT", "VOTER_ID", "DRIVING_LICENCE", "SALARY_SLIP", "ITR",
                                            "BANK_STATEMENT", "BUSINESS_PROOF", "PENSION_ORDER", "EMPLOYMENT_PROOF", "OTHER"],
                          file_name: str = Query(min_length=1, max_length=200),
                          staff: Staff = Depends(require_permission("application.intake")), conn=Depends(get_conn),
                          storage=Depends(get_storage), deps=Depends(jobs.get_job_deps)):
    """The file is the raw request body (Content-Type: the file's type). The browser sends it with a plain fetch(); no multipart parsing."""
    if doc_type not in ACCEPTS[requirement]:
        raise HTTPException(422, f"{requirement} is satisfied by {sorted(ACCEPTS[requirement])}, not {doc_type}")
    if int(request.headers.get("content-length") or 0) > MAX_BYTES:
        raise HTTPException(413, f"Files are limited to {MAX_BYTES // (1024 * 1024)} MB")
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_BYTES:
            raise HTTPException(413, f"Files are limited to {MAX_BYTES // (1024 * 1024)} MB")
    if not data:
        raise HTTPException(422, "The file is empty")
    kind = sniff(bytes(data[:16]))
    if kind is None:
        raise HTTPException(415, "Only PDF, PNG and JPEG files are accepted")
    mime, ext = kind
    declared = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    name = file_name.strip().replace("\\", "/").rsplit("/", 1)[-1]
    if declared not in ("", "application/octet-stream", mime) or name.rsplit(".", 1)[-1].lower() not in EXTENSIONS[ext]:
        raise HTTPException(415, f"The file's contents are {mime}, which does not match its name or declared type")
    if requirement == "PHOTOGRAPH" and mime == "application/pdf":
        raise HTTPException(415, "The photograph must be a PNG or JPEG image")
    # the database and storage calls are blocking, so they run off the event loop
    saved = await run_in_threadpool(save_document, conn, storage, staff, app_id, requirement, doc_type, name, mime, ext, bytes(data))
    if deps.kick:  # start processing now; the scheduled drain picks up anything left
        background.add_task(jobs.drain, deps, 5)
    return saved


def save_document(conn, storage, staff: Staff, app_id: UUID, requirement: str, doc_type: str, name: str, mime: str, ext: str, data: bytes | None,
                  stored: dict | None = None) -> dict:
    """A new document. `stored` ({path, sha256, size}) is a file already in the bucket and already counted (an enquiry's document carried
    into its application): it is referenced where it is, not downloaded and stored again."""
    row = load(conn, app_id)
    if row["status"] not in UPLOAD_STATUSES:
        raise HTTPException(409, f"Documents cannot be added while the application is {row['status']}")
    if row["documents_checklist"] and requirement != "SUPPORTING" and requirement not in checklist_codes(row["documents_checklist"]):
        raise HTTPException(422, f"{requirement} is not on this application's document checklist")
    doc_id = uuid4()
    sha, size, path = (stored["sha256"], stored["size"], stored["path"]) if stored else (hashlib.sha256(data).hexdigest(), len(data), f"{app_id}/{doc_id}.{ext}")
    uploaded = False
    try:
        with staff_tx(conn, staff.user_id, staff.role):
            # counted only for a file that is really stored: in the same transaction as the insert, after every check, so a refused,
            # duplicate or failed upload uses up nothing. A per-account limit sits under the global one.
            for service, cap in (() if stored else (("upload", settings.upload_daily_cap), (f"upload:staff:{staff.user_id}", settings.upload_daily_cap_per_staff))):
                if not conn.execute("SELECT take_budget(%s, %s) AS ok", (service, cap)).fetchone()["ok"]:
                    raise HTTPException(429, f"The daily upload limit ({cap}{' for this account' if ':' in service else ''}) has been reached; "
                                             "try again tomorrow (IST)")
            conn.execute("INSERT INTO documents (id, application_id, requirement, doc_type, storage_path, original_name, mime_type, size_bytes, sha256, uploaded_by) "
                         "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)", (doc_id, app_id, requirement, doc_type, path, name, mime, size, sha, staff.user_id))
            jobs.enqueue(conn, "process_document", {"document_id": str(doc_id)}, app_id, f"process:{doc_id}:1")
            if not stored:
                storage.put(path, data, mime)  # inside the transaction: if storage fails, no record is left pointing at nothing
                uploaded = True
    except Exception:
        if uploaded:  # stored, but the record did not commit: remove the orphan
            storage.remove(path)
        raise
    return doc_view(conn.execute("SELECT * FROM documents WHERE id = %s", (doc_id,)).fetchone())


def load_doc(conn, app_id: UUID, doc_id: UUID) -> dict:
    d = conn.execute("SELECT * FROM documents WHERE id = %s AND application_id = %s", (doc_id, app_id)).fetchone()
    if d is None:
        raise HTTPException(404, "Document not found")
    return d


@router.get("/applications/{app_id}/documents/{doc_id}/url")
def document_url(app_id: UUID, doc_id: UUID, staff: Staff = Depends(require_permission("application.view")), conn=Depends(get_conn),
                 storage=Depends(get_storage)):
    d = load_doc(conn, app_id, doc_id)
    url = storage.signed_url(d["storage_path"])
    with staff_tx(conn, staff.user_id, staff.role):  # who opened which customer document, and when
        conn.execute("SELECT audit_write('STAFF', %s, %s, 'DOCUMENT_VIEWED', 'documents', %s, %s, NULL, NULL, NULL)",
                     (staff.user_id, staff.role, str(doc_id), app_id))
    return {"url": url, "expires_in_seconds": 60, "mime_type": d["mime_type"], "original_name": d["original_name"]}


@router.post("/applications/{app_id}/documents/{doc_id}/withdraw")
def withdraw_document(app_id: UUID, doc_id: UUID, body: Withdraw, staff: Staff = Depends(require_permission("application.intake")), conn=Depends(get_conn)):
    load_doc(conn, app_id, doc_id)
    with staff_tx(conn, staff.user_id, staff.role):
        conn.execute("UPDATE documents SET status = 'WITHDRAWN', withdrawn_reason = %s, withdrawn_by = %s, withdrawn_at = now() WHERE id = %s",
                     (body.reason.strip(), staff.user_id, doc_id))
    return doc_view(load_doc(conn, app_id, doc_id))
