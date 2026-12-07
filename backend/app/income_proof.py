"""Income proof at the enquiry: read an ITR, salary slip, bank statement or pension order and keep just the main figures.

The same reading as an application document (docproc): a PDF's own text layer, then the AI extracts the fields; a scan or photo is read by
the AI from the image; the dataset's degraded scans use their prepared values. Every figure is the AI's reading, unverified until a person
checks the document in the application. Nothing is computed from what is not printed.
"""

import hashlib
import re
from decimal import Decimal, InvalidOperation

from app import docproc

LABEL = {"ITR": "Income tax return", "SALARY_SLIP": "Salary slip", "BANK_STATEMENT": "Bank statement", "PAN_CARD": "PAN card",
         "AADHAAR_MASKED": "Aadhaar (masked)", "PASSPORT": "Passport", "DRIVING_LICENCE": "Driving licence", "PENSION_ORDER": "Pension proof"}
REQUIREMENT = {"ITR": "ITR_2Y", "SALARY_SLIP": "SALARY_SLIPS_3M", "BANK_STATEMENT": "BANK_STATEMENT_6M", "PAN_CARD": "PAN_CARD",
               "AADHAAR_MASKED": "ADDRESS_PROOF", "PASSPORT": "ADDRESS_PROOF", "DRIVING_LICENCE": "ADDRESS_PROOF", "PENSION_ORDER": "PENSION_PROOF"}  # where it goes in the application
SECOND_ID = ("AADHAAR_MASKED", "DRIVING_LICENCE", "PASSPORT")  # with the PAN card, one of these is required before an enquiry becomes an application


def missing_id(docs: list[dict], employment: str | None = None) -> list[str]:
    """What is still to upload before an enquiry becomes an application: the PAN card, one of masked Aadhaar, passport or driving licence,
    and the income proof: the 6-month bank statement for everyone, with the ITR for the self-employed and the pension proof for a pensioner."""
    have = {d["doc_type"] for d in docs}
    income = ["BANK_STATEMENT"] + (["ITR"] if (employment or "").startswith("SELF_EMPLOYED") else ["PENSION_ORDER"] if employment == "PENSIONER" else [])
    return (([] if "PAN_CARD" in have else ["PAN card"]) + ([] if have & set(SECOND_ID) else ["Aadhaar, driving licence or passport"])
            + [LABEL[t] for t in income if t not in have])


MISMATCH_PERCENT = 15  # salary slips (or the pension) and the bank statement's credits further apart than this: the income is flagged
STATEMENT_MONTHS = 6  # the bank statement must cover this many months
ITR_MISMATCH_PERCENT = 30  # the ITR's income is before tax, so it may be this much above the credits (demo assumption)


class NotRead(Exception):
    """The document could not be read now (AI budget, rate limit, or nothing legible): the file is kept and can be read again."""


class FullAadhaar(NotRead):
    """An identity document showing a full Aadhaar number: refused, and neither the file nor what was read is kept."""

    def __init__(self):
        super().__init__("This shows a full 12-digit Aadhaar number. Use a masked Aadhaar (only the last four digits shown).")


def _num(v) -> Decimal | None:
    try:
        return Decimal(str(v)) if v not in (None, "") else None
    except InvalidOperation:
        return None


def _words(s: str | None) -> set[str]:
    return {w for w in re.sub(r"[^a-z ]", " ", (s or "").lower()).split() if len(w) > 1}


def name_matches(printed: str | None, applicant: str) -> bool | None:
    """Every word of the shorter name appears in the other (initials and order aside). None when no name was printed."""
    a, b = _words(printed), _words(applicant)
    if not a:
        return None
    small, big = sorted((a, b), key=len)
    return bool(small) and small <= big


def _read_image(conn, deps, doc_type: str, data: bytes, mime: str, refuse: bool) -> docproc.Reading:
    """A scan or photo read by the AI (once per file). Full Aadhaar numbers are blanked before the reading is kept; with `refuse`, a file
    showing one is refused instead and nothing is kept."""
    from app.jobs import _gemini

    sha = hashlib.sha256(data).hexdigest()
    cached = deps.store.cached_extraction(sha, deps.model, docproc.READ_PROMPT_VERSION)
    reading = docproc.Reading.model_validate(cached) if cached else None
    if reading and not {f.field for f in reading.fields} <= set(docproc.FIELDS[doc_type]):
        reading = None  # read before as another kind of document: its fields are not this one's
    fresh = reading is None
    if fresh:
        if deps.gemini is None:
            raise NotRead("AI reading is not configured")
        reading = _gemini(conn, deps, lambda g: g.read(doc_type, data, mime))
    reading = docproc.scrub(reading, doc_type)
    if refuse and docproc.full_aadhaar_in([*reading.pages, *(f.value or "" for f in reading.fields), *(f.snippet for f in reading.fields)]):
        raise FullAadhaar()
    if fresh:
        _remember(deps, sha, docproc.READ_PROMPT_VERSION, reading.model_dump_json())
    if not any(p.strip() for p in reading.pages):
        raise NotRead("no readable text was found on the image")
    return reading


def refuse_full_aadhaar(conn, deps, doc_type: str, data: bytes, mime: str) -> None:
    """Before a KYC document is kept: FullAadhaar if it shows a full number, NotRead if that cannot be checked now. A PDF's text is searched
    directly; a photo, a scan, or a PDF holding pictures is looked at by the AI."""
    from app.jobs import Retry

    texts, pictures = docproc.pdf_contents(data) if mime == "application/pdf" else ([], True)
    if docproc.full_aadhaar_in(texts, identity=True):  # every KYC document, an address proof included
        raise FullAadhaar()
    if not pictures and docproc.embedded_text(data):
        return
    try:
        if not deps.store.prepared_values(hashlib.sha256(data).hexdigest()):  # the demo's own sample scans
            _read_image(conn, deps, doc_type if doc_type in docproc.FIELDS else "AADHAAR_MASKED", data, mime, refuse=True)
    except NotRead:
        raise
    except Retry as e:
        raise NotRead(e.note) from None
    except Exception as e:  # noqa: BLE001  the AI service failed: not checked, so not kept
        raise NotRead(f"the AI could not read it right now ({type(e).__name__})") from None


def fields_of(conn, deps, doc_type: str, data: bytes, mime: str) -> tuple[dict, str]:
    """{field: value} as read, and how it was read. An identity document showing a full Aadhaar number is refused (FullAadhaar)."""
    from app.jobs import Retry, _gemini

    spec, sha = docproc.FIELDS[doc_type], hashlib.sha256(data).hexdigest()
    identity = doc_type in docproc.ID_DOCUMENTS
    if identity and mime == "application/pdf" and docproc.full_aadhaar_in(docproc.pdf_contents(data)[0], identity):
        raise FullAadhaar()
    pages = docproc.embedded_text(data) if mime == "application/pdf" else None
    try:
        if not pages:
            prepared = deps.store.prepared_values(sha)
            if prepared:
                return {k: docproc.normalise(spec[k][0], prepared.get(k))[0] for k in spec}, "Prepared data for this sample scan"
            reading = _read_image(conn, deps, doc_type, data, mime, refuse=identity)
            rows = docproc.check_and_shape(doc_type, docproc.Extraction(fields=reading.fields), reading.pages, {})
            return {r["field"]: r["value"] for r in rows}, "Read by AI from the image"
        redacted, mapping = docproc.redact(pages)
        cached = deps.store.cached_extraction(sha, deps.model, docproc.PROMPT_VERSION)
        if cached:
            extraction = docproc.Extraction.model_validate(cached)
        elif deps.gemini is None:
            raise NotRead("AI reading is not configured")
        else:
            extraction = docproc.scrub(_gemini(conn, deps, lambda g: g.extract(doc_type, redacted)), doc_type)
            _remember(deps, sha, docproc.PROMPT_VERSION, extraction.model_dump_json())
        extraction = docproc.scrub(extraction, doc_type)  # one cached earlier too
        if identity and any(docproc.AADHAAR_REMOVED in f"{f.value} {f.snippet}" for f in extraction.fields):
            raise FullAadhaar()
        rows = docproc.check_and_shape(doc_type, extraction, pages, mapping)
        return {r["field"]: r["value"] for r in rows}, "Read by AI from the PDF's text"
    except Retry as e:
        raise NotRead(e.note) from None
    except NotRead:
        raise
    except Exception as e:  # noqa: BLE001  the AI service failed: the file is still kept, and read again in the application
        # the response code and the model (never the key or the message body): enough to tell a bad key (400/403) from an unknown model (404)
        raise NotRead(f"the AI could not read it right now ({type(e).__name__} {getattr(e, 'code', '') or ''} {getattr(e, 'status', '') or ''}, model {deps.model})".replace(" ,", ",")) from None


def problems(f: dict, applicant: dict, name: str | None) -> list[str]:
    """What on the document differs from the customer's record: the name, the date of birth, the PAN."""
    out = []
    if name and name_matches(name, applicant["full_name"]) is False:
        out.append(f"Name on the document is \"{name}\", the customer is \"{applicant['full_name']}\"")
    dob = f.get("dob")
    if dob and applicant.get("date_of_birth") and str(dob) != str(applicant["date_of_birth"]):
        out.append(f"Date of birth on the document is {dob}, the customer's is {applicant['date_of_birth']}")
    pan = (f.get("pan") or "").upper()
    if pan and applicant.get("pan") and pan != applicant["pan"].upper():
        out.append(f"PAN on the document is {pan}, the customer's is {applicant['pan'].upper()}")
    return out


def _remember(deps, sha: str, prompt_version: str, output_json: str) -> None:
    """Keep the AI's output under the file's hash, as the application reading does (jobs._process): when the file is carried into the
    application it is not sent to the AI again. A failure to cache only costs a second reading later, so it never fails the upload."""
    import logging

    try:
        deps.store.append("extraction_outputs", [{"source_sha256": sha, "document_id": None, "application_id": None, "model": deps.model,
                                                  "prompt_version": prompt_version, "output_json": output_json}])
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).warning("could not cache the enquiry reading", exc_info=True)


def summarise(doc_type: str, f: dict, applicant: dict | str) -> dict:
    """The main information: whose document, which period, the monthly income it shows, and what differs from the customer's record."""
    applicant = {"full_name": applicant} if isinstance(applicant, str) else applicant
    if doc_type == "PAN_CARD" or doc_type in SECOND_ID:
        name = f.get("name")
        return {"kind": LABEL[doc_type], "name": name, "name_matches": name_matches(name, applicant["full_name"]), "issuer": None, "period": None,
                "monthly_income": None, **{k: f[k] for k in ("dob", "pan") if f.get(k)}, "problems": problems(f, applicant, name)}
    if doc_type == "SALARY_SLIP":
        name, issuer, period, monthly, basis = f.get("employee_name"), f.get("employer"), f.get("month"), _num(f.get("net")), "net pay"
        extra = {"gross": f.get("gross"), "deductions": f.get("deductions")}
    elif doc_type == "ITR":
        gross = _num(f.get("gross_total_income"))
        name, issuer, period, basis = f.get("name"), None, f"Assessment year {f['assessment_year']}" if f.get("assessment_year") else None, "gross total income ÷ 12"
        monthly, extra = (gross / 12).quantize(Decimal("1")) if gross else None, {"gross_total_income": f.get("gross_total_income"), "pan": f.get("pan")}
    elif doc_type == "PENSION_ORDER":
        name, issuer, period, monthly, basis, extra = f.get("pensioner_name"), None, None, _num(f.get("monthly_pension")), "monthly pension", {}
    else:
        months = docproc.statement_months(f.get("period"))
        total, emis = _num(f.get("income_credit_total")), _num(f.get("emi_debit_total"))
        name, issuer, period, basis = f.get("account_holder"), f.get("institution"), f.get("period"), "income credits per month"
        monthly = (total / months).quantize(Decimal("1")) if total and months else None
        extra = {"emi_per_month": str((emis / months).quantize(Decimal("1"))) if emis is not None and months else None, "months": months}
    return {"kind": LABEL[doc_type], "name": name, "name_matches": name_matches(name, applicant["full_name"]), "issuer": issuer, "period": period,
            "monthly_income": str(monthly) if monthly is not None else None, "basis": basis, **{k: v for k, v in extra.items() if v is not None},
            "problems": problems(f, applicant, name)}


def problem_items(docs: list[dict]) -> tuple[list[dict], list[dict]]:
    """Every problem the enquiry's documents show, as (open, passed): each document's own (name, date of birth, PAN), and the income
    across them. A problem a person checked and passed (Verify and pass) is listed with who passed it and their note."""
    open_, passed = [], []
    for d in docs:
        r = d.get("reading") or {}
        section = "pan" if d["doc_type"] == "PAN_CARD" else "id" if d["doc_type"] in SECOND_ID else "income"
        for p in r.get("problems", []):
            item = {"doc_id": str(d["id"]), "kind": r.get("kind", d["doc_type"]), "text": p, "section": section}
            (passed if r.get("accepted") else open_).append(item | ({"accepted": r["accepted"]} if r.get("accepted") else {}))
    accepted = {a["text"]: a for d in docs for a in (d.get("reading") or {}).get("accepted_checks", [])}
    for t in cross_check(docs):
        item = {"doc_id": None, "kind": "Income", "text": t, "section": "income"}
        (passed if t in accepted else open_).append(item | ({"accepted": accepted[t]} if t in accepted else {}))
    return open_, passed


def mismatches(docs: list[dict]) -> list[tuple[str, Decimal, str]]:
    """Each kind of income proof that disagrees with the bank statement's income credits, as (problem, the lower income, its source).
    Salary slips (net pay) and the pension should agree with them; the latest ITR is income before tax, so it is flagged only when well
    above them."""
    def avg(kind):
        v = [Decimal(d["reading"]["monthly_income"]) for d in docs if d["doc_type"] == kind and (d.get("reading") or {}).get("monthly_income")]
        return sum(v) / len(v) if v else None
    itrs = [d["reading"] for d in docs if d["doc_type"] == "ITR" and (d.get("reading") or {}).get("monthly_income")]
    itr = Decimal(max(itrs, key=lambda r: r.get("period") or "")["monthly_income"]) if itrs else None
    statement, out = avg("BANK_STATEMENT"), []
    for kind, what, income in (("SALARY_SLIP", "Salary slips show", avg("SALARY_SLIP")), ("PENSION_ORDER", "Pension proof shows", avg("PENSION_ORDER")),
                               ("ITR", "Income tax return shows", itr)):
        if not income or not statement:
            continue
        diff = (income - statement) * 100 / statement
        if (diff > ITR_MISMATCH_PERCENT) if kind == "ITR" else (abs(diff) > MISMATCH_PERCENT):
            text = f"{what} {income:,.0f} a month, the bank statement's credits {statement:,.0f}: {abs(diff):.0f}% {'higher' if diff > 0 else 'lower'}"
            out.append((text, min(income, statement).quantize(Decimal("1")), LABEL[kind if diff < 0 else "BANK_STATEMENT"]))
    return out


def cross_check(docs: list[dict]) -> list[str]:
    """Problems across documents: income proof that disagrees with the bank statement, and a statement that covers fewer than 6 months
    (several statements are added up). Each must be checked and passed by a person before the enquiry becomes an application."""
    months = [d["reading"]["months"] for d in docs if d["doc_type"] == "BANK_STATEMENT" and (d.get("reading") or {}).get("months")]
    # ponytail: overlapping statements count twice; compare the actual months if that matters
    short = [f"Bank statement covers {sum(months)} month{'s' if sum(months) > 1 else ''}, {STATEMENT_MONTHS} are required"] if months and sum(months) < STATEMENT_MONTHS else []
    return short + [text for text, _, _ in mismatches(docs)]


def open_mismatches(docs: list[dict]) -> list[tuple[str, Decimal, str]]:
    """The mismatches no one has passed yet."""
    passed = {a["text"] for d in docs for a in (d.get("reading") or {}).get("accepted_checks", [])}
    return [m for m in mismatches(docs) if m[0] not in passed]


def document_income(docs: list[dict]) -> tuple[Decimal | None, str | None]:
    """The monthly income the enquiry uses, in the order the bank checks it: the latest ITR, then salary slips (their average), then the
    bank statement, then the pension order. While documents disagree and no one has passed it, the lowest of those figures. From the AI's
    reading: unverified."""
    read = [d for d in docs if (d.get("reading") or {}).get("monthly_income")]
    for kind in ("ITR", "SALARY_SLIP", "BANK_STATEMENT", "PENSION_ORDER"):
        found = [Decimal(d["reading"]["monthly_income"]) for d in read if d["doc_type"] == kind]
        if found:
            value = found[-1] if kind in ("ITR", "PENSION_ORDER") else (sum(found) / len(found)).quantize(Decimal("1"))
            return min([(value, LABEL[kind])] + [m[1:] for m in open_mismatches(docs)], key=lambda x: x[0])
    return None, None
