"""KYC records and the simulated credit profile (migration 0018).

  GET  /kyc                                    search KYC records (name, customer ID, PAN), newest first
  GET  /kyc/{id}                               one record: details, documents (current and superseded), version history, this month's credit profile
  GET  /kyc/{id}/documents/{doc_id}/url        a 60-second signed link to view or download one document (recorded in the audit trail)
  PUT  /kyc/{id}/documents                     staff add an updated KYC document (raw body: PDF, PNG or JPEG); the previous version is superseded
  PUT  /kyc/{id}/read-id                       read a new PAN card or masked Aadhaar with the AI and return what it shows (nothing is saved)
  POST /kyc/{id}/update                        staff record changed KYC details with a reason: a new version, verified today
  POST /credit-profile                         this month's DEMO / SIMULATED credit profile for a PAN, created on first use and the same afterwards
"""

import hashlib
from datetime import date, datetime
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app import credit_profile, docproc, income_proof, jobs, kyc
from app.auth import Staff, require_permission
from app.db import get_conn, staff_tx
from app.lakehouse import get_lakehouse
from app.routers.enquiries import get_today, in_period
from app.storage import KYC_BUCKET, MAX_BYTES, get_kyc_storage, sniff, storage_for

router = APIRouter(tags=["kyc"])
PAN = r"^(SYNP\d{7}[A-Z]|[A-Z]{5}\d{4}[A-Z])$"


class KycUpdate(BaseModel):
    expected_version: int
    reason: str = Field(min_length=10, max_length=500)
    full_name: str | None = Field(default=None, min_length=2, max_length=120, pattern=r"^[A-Za-z][A-Za-z .'-]+$")
    date_of_birth: date | None = None
    gender: Literal["M", "F", "O"] | None = None
    aadhaar_last4: str | None = Field(default=None, pattern=r"^\d{4}$", description="last four digits only: Aadhaar is never stored in full")
    address_line: str | None = Field(default=None, min_length=5, max_length=200)
    city: str | None = Field(default=None, min_length=2, max_length=60)
    state: str | None = Field(default=None, min_length=2, max_length=60)
    pincode: str | None = Field(default=None, pattern=r"^[1-9]\d{5}$")
    verified_original: Literal[True] = Field(description="the staff member saw the original document")


class CreditCheck(BaseModel):
    pan: str = Field(pattern=PAN)


def _load(conn, profile_id: UUID) -> dict:
    p = kyc.profile(conn, profile_id=profile_id)
    if p is None:
        raise HTTPException(404, "KYC record not found")
    return p


@router.get("/kyc")
def search(q: str | None = Query(default=None, max_length=60), status: Literal["VERIFIED", "EXPIRED", "PENDING"] | None = None,
           source: Literal["ACCOUNT_OPENING", "LOAN_ONBOARDING", "KYC_UPDATE"] | None = None, since: datetime | None = None, until: datetime | None = None,
           limit: int = Query(default=500, ge=1, le=1000), staff: Staff = Depends(require_permission("application.view")), conn=Depends(get_conn)):
    """Search, status, latest-change type and a time window on the latest change. The counts follow the search and the window, and each
    filter's counts follow the other filter, so every number on the bar is exact for what a click on it would show."""
    where, params = " WHERE true", []
    if q and q.strip():
        s = q.strip()
        where, params = where + " AND (full_name ILIKE %s OR customer_id = %s OR pan = %s)", [f"%{s}%", s.upper(), s.upper()]
    period, pparams = in_period("updated_at", since, until)
    where, params = where + period, params + pparams
    by = lambda col, extra, xp: conn.execute(f"SELECT {col} AS k, count(*) AS n FROM kyc_profiles{where}{extra} GROUP BY 1", (*params, *xp))  # noqa: E731
    sql, sp = where, list(params)
    if status:
        sql, sp = sql + " AND kyc_status = %s", sp + [status]
    if source:
        sql, sp = sql + " AND source = %s", sp + [source]
    with conn.pipeline():  # the three queries in one round trip
        by_status = by("kyc_status", " AND source = %s" if source else "", [source] if source else [])
        by_source = by("source", " AND kyc_status = %s" if status else "", [status] if status else [])
        listed = conn.execute(f"SELECT * FROM kyc_profiles{sql} ORDER BY updated_at DESC, customer_id LIMIT %s", (*sp, limit))
    # read after the block: inside it, each read waits for its own round trip
    counts = {"status": {r["k"]: r["n"] for r in by_status.fetchall()}, "source": {r["k"]: r["n"] for r in by_source.fetchall()}}
    rows = listed.fetchall()
    return {"total": sum(counts["status"].values()), "counts": counts,
            "profiles": [{"id": str(r["id"]), "customer_id": r["customer_id"], "pan": r["pan"], "full_name": r["full_name"], "city": r["city"],
                          "kyc_status": r["kyc_status"], "verified_on": r["verified_on"].isoformat() if r["verified_on"] else None,
                          "source": r["source"], "version": r["version"], "updated_at": r["updated_at"].isoformat()} for r in rows]}


@router.get("/kyc/{profile_id}")
def get_profile(profile_id: UUID, staff: Staff = Depends(require_permission("application.view")), conn=Depends(get_conn), today: date = Depends(get_today)):
    p = _load(conn, profile_id)
    return kyc.view(conn, p) | {"credit_profile": credit_profile.current(conn, p["pan"], today), "credit_label": credit_profile.LABEL}


@router.get("/kyc/{profile_id}/documents/{doc_id}/url")
def document_url(profile_id: UUID, doc_id: UUID, staff: Staff = Depends(require_permission("application.view")), conn=Depends(get_conn)):
    d = conn.execute("SELECT * FROM kyc_documents WHERE id = %s AND profile_id = %s", (doc_id, profile_id)).fetchone()
    if d is None:
        raise HTTPException(404, "Document not found")
    url = storage_for(d["bucket"]).signed_url(d["storage_path"])
    with staff_tx(conn, staff.user_id, staff.role):
        conn.execute("SELECT audit_write('STAFF', %s, %s, 'KYC_DOCUMENT_VIEWED', 'kyc_documents', %s, NULL, NULL, NULL, NULL)", (staff.user_id, staff.role, str(doc_id)))
    return {"url": url, "expires_in_seconds": 60, "mime_type": d["mime_type"], "original_name": d["original_name"]}


@router.put("/kyc/{profile_id}/documents", status_code=201)
async def add_document(profile_id: UUID, request: Request, doc_type: Literal["PAN_CARD", "AADHAAR_MASKED", "ADDRESS_PROOF", "PASSPORT", "VOTER_ID"],
                       file_name: str = Query(min_length=1, max_length=200), staff: Staff = Depends(require_permission("application.intake")),
                       conn=Depends(get_conn), storage=Depends(get_kyc_storage)):
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_BYTES:
            raise HTTPException(413, f"Files are limited to {MAX_BYTES // (1024 * 1024)} MB")
    kind = sniff(bytes(data[:16])) if data else None
    if kind is None:
        raise HTTPException(415, "Only PDF, PNG and JPEG files are accepted")
    mime, ext = kind

    def save():
        refuse_full_aadhaar(bytes(data), mime)
        p = _load(conn, profile_id)
        path = f"{p['id']}/{uuid4()}.{ext}"
        with staff_tx(conn, staff.user_id, staff.role):
            storage.put(path, bytes(data), mime)
            d = kyc.add_document(conn, p["id"], doc_type, bucket=KYC_BUCKET, path=path, name=file_name.replace("\\", "/").rsplit("/", 1)[-1], mime=mime,
                                 sha256=hashlib.sha256(data).hexdigest(), source="KYC_UPDATE", staff_id=staff.user_id)
            conn.execute("SELECT audit_write('STAFF', %s, %s, 'KYC_DOCUMENT_ADDED', 'kyc_documents', %s, NULL, NULL, %s, NULL)",
                         (staff.user_id, staff.role, str(d["id"]), f'{{"doc_type": "{doc_type}", "version": {d["version"]}}}'))
        return kyc.doc_view(d)

    return await run_in_threadpool(save)


FULL_AADHAAR = "This shows a full 12-digit Aadhaar number. Use a masked Aadhaar (only the last four digits shown)."


def refuse_full_aadhaar(data: bytes, mime: str) -> None:
    """A PDF whose own text shows a full Aadhaar number is never read or kept."""
    if mime == "application/pdf" and docproc.full_aadhaar_in(docproc.embedded_text(data) or []):
        raise HTTPException(409, FULL_AADHAAR)


def split_address(text: str | None) -> dict:
    """An address as printed on an Aadhaar card, split into the KYC fields: PIN code, then state and city from the parts before it.
    A best guess: the person checks every field before saving."""
    if not text:
        return {}
    import re

    t = " ".join(text.replace("\n", ", ").split())
    pin = re.search(r"(?<!\d)([1-9]\d{2})\s?(\d{3})(?!\d)", t)
    out: dict = {"pincode": pin.group(1) + pin.group(2)} if pin else {}
    head = (t[:pin.start()] if pin else t).strip(" ,-")
    parts = [x.strip() for x in head.split(",") if x.strip()]
    if pin and len(parts) >= 3:  # without a PIN code the end of the address is not reliably the state
        out |= {"state": parts[-1], "city": parts[-2], "address_line": ", ".join(parts[:-2])}
    else:
        out["address_line"] = head
    return out


@router.put("/kyc/{profile_id}/read-id")
async def read_id(profile_id: UUID, request: Request, doc_type: Literal["PAN_CARD", "AADHAAR_MASKED"],
                  staff: Staff = Depends(require_permission("application.intake")), conn=Depends(get_conn), deps=Depends(jobs.get_job_deps)):
    """Read a new PAN card or masked Aadhaar and return the KYC fields it shows, to fill the update form. Nothing is stored here: the file
    is kept only when the update is saved (PUT /kyc/{id}/documents)."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_BYTES:
            raise HTTPException(413, f"Files are limited to {MAX_BYTES // (1024 * 1024)} MB")
    kind = sniff(bytes(data[:16])) if data else None
    if kind is None:
        raise HTTPException(415, "Only PDF, PNG and JPEG files are accepted")

    def read():
        refuse_full_aadhaar(bytes(data), kind[0])
        return _load(conn, profile_id), *income_proof.fields_of(conn, deps, doc_type, bytes(data), kind[0])

    try:
        p, fields, how = await run_in_threadpool(read)
    except income_proof.NotRead as e:
        raise HTTPException(422, f"The card could not be read: {e}. Fill in the details by hand.") from None
    if (doc_type == "AADHAAR_MASKED" and docproc.UNMASKED_AADHAAR.search(fields.get("aadhaar_masked") or "")) or docproc.full_aadhaar_in([str(v or "") for v in fields.values()]):
        raise HTTPException(409, FULL_AADHAAR)
    digits = "".join(ch for ch in (fields.get("aadhaar_masked") or "") if ch.isdigit())
    name = " ".join((fields.get("name") or "").split())
    name = p["full_name"] if name.lower() == p["full_name"].lower() else name.title()  # cards print capitals: not a change of name
    try:
        dob = date.fromisoformat(str(fields.get("dob"))).isoformat()
    except ValueError:  # not read as a date: the person types it
        dob = None
    out = {"full_name": name, "date_of_birth": dob, "gender": fields.get("gender") if fields.get("gender") in ("M", "F", "O") else None,
           "aadhaar_last4": digits[-4:] if len(digits) >= 4 else None, **split_address(fields.get("address"))}
    pan = fields.get("pan")
    return {"fields": {k: v for k, v in out.items() if v}, "read_how": how,
            "dob_differs": bool(dob and dob != str(p["date_of_birth"])), "pan_differs": bool(pan and pan != p["pan"]), "pan_read": pan}


@router.post("/kyc/{profile_id}/update")
def update_profile(profile_id: UUID, body: KycUpdate, staff: Staff = Depends(require_permission("application.intake")), conn=Depends(get_conn),
                   today: date = Depends(get_today)):
    p = _load(conn, profile_id)
    if p["version"] != body.expected_version:
        raise HTTPException(409, "The KYC record changed since you opened it. Reload it and try again.")
    changes = body.model_dump(exclude={"expected_version", "reason", "verified_original"}, exclude_none=True)
    try:
        p2 = kyc.record_update(conn, p, changes, body.reason.strip(), staff, today)
    except ValueError as e:
        raise HTTPException(409, str(e)) from None
    return kyc.view(conn, p2)


@router.post("/credit-profile")
def check_credit(body: CreditCheck, staff: Staff = Depends(require_permission("application.view")), conn=Depends(get_conn), lakehouse=Depends(get_lakehouse),
                 today: date = Depends(get_today)):
    """Recheck a PAN: the same profile all month. A synthetic customer's profile reflects their synthetic bureau record."""
    existing = credit_profile.current(conn, body.pan, today)
    if existing:
        return existing
    bureau = lakehouse.credit_record(pan=body.pan)
    return credit_profile.get_or_create(conn, body.pan, today, bureau)
