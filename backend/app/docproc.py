"""Document text and field extraction.

Text, from exactly one labelled method (never another OCR engine, never a silent substitution):
  EMBEDDED_TEXT              the PDF's own text layer, for born-digital PDFs.
  PREPARED_DEMO_TEXT         generated demonstration values for degraded demo documents: "Prepared data", never evidence
  GEMINI_VISION              any other scan or photo (new customers, KYC updates): Gemini reads the image itself, in one call that
                             returns the page text and the fields. Labelled "Read by Gemini (AI)".
  MANUAL                     the Loan Officer keys values from the document image
There is no OCR engine. Without GEMINI_API_KEY, scans go straight to manual review.
GEMINI_VISION sends the image as it is, so PANs cannot be replaced first: synthetic documents only, as for the rest of the demo.

Fields come from the Gemini Developer API (free tier). Synthetic PANs are replaced with placeholders before any text leaves the backend
and restored afterwards. The model must quote the snippet each value came from; a value whose snippet is not on the cited page is kept but
flagged for the reviewer. Values are normalised (dates to ISO, amounts to plain numbers). The model only extracts: it decides nothing.
"""

import io
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, Field

PROMPT_VERSION = "extract-v1"
READ_PROMPT_VERSION = "read-v1"
TEXT_METHODS = ("EMBEDDED_TEXT", "GEMINI_VISION", "MANUAL", "PREPARED_DEMO_TEXT")
PAGE_TEXT_METHODS = ("EMBEDDED_TEXT", "GEMINI_VISION")  # methods that store page text
MIN_CHARS_PER_PAGE = 20  # below this a PDF page is treated as a scan with no usable text layer

# field -> (kind, description). Kinds: text, date, amount, int, pan, gender, period
FIELDS: dict[str, dict[str, tuple[str, str]]] = {
    "PAN_CARD": {"name": ("text", "card holder's name"), "father_name": ("text", "father's name"), "dob": ("date", "date of birth"), "pan": ("pan", "PAN")},
    "AADHAAR_MASKED": {"name": ("text", "name"), "dob": ("date", "date of birth"), "gender": ("gender", "gender"),
                       "aadhaar_masked": ("text", "masked Aadhaar number as printed, e.g. XXXX XXXX 1234"), "address": ("text", "address")},
    "PASSPORT": {"name": ("text", "name"), "dob": ("date", "date of birth"), "passport_number": ("text", "passport number"), "address": ("text", "address")},
    "DRIVING_LICENCE": {"name": ("text", "name"), "dob": ("date", "date of birth"), "licence_number": ("text", "driving licence number"),
                        "address": ("text", "address")},
    "VOTER_ID": {"name": ("text", "name"), "epic_number": ("text", "EPIC number"), "address": ("text", "address")},
    "SALARY_SLIP": {"employee_name": ("text", "employee name"), "employer": ("text", "employer"), "month": ("text", "pay month as YYYY-MM"),
                    "gross": ("amount", "gross monthly pay"), "deductions": ("amount", "total deductions"), "net": ("amount", "net monthly pay")},
    "ITR": {"assessment_year": ("text", "assessment year, e.g. 2026-27"), "name": ("text", "assessee name"), "pan": ("pan", "PAN"),
            "gross_total_income": ("amount", "gross total income for the year")},
    "BANK_STATEMENT": {"account_holder": ("text", "account holder"), "institution": ("text", "bank"), "account_id": ("text", "account number"),
                       "period": ("period", "statement period: first and last month"), "opening_balance": ("amount", "opening balance"),
                       "closing_balance": ("amount", "closing balance"),
                       "total_credits": ("amount", "total credits"), "total_debits": ("amount", "total debits"),
                       "income_credit_count": ("int", "number of salary, pension or business-receipt credits"),
                       "income_credit_total": ("amount", "total of salary, pension or business-receipt credits"),
                       "emi_debit_count": ("int", "number of loan EMI debits"), "emi_debit_total": ("amount", "total of loan EMI debits")},
    "BUSINESS_PROOF": {"business_name": ("text", "business name"), "registration_number": ("text", "registration or GSTIN number"),
                       "proprietor_name": ("text", "proprietor or partner name")},
    "PENSION_ORDER": {"pensioner_name": ("text", "pensioner name"), "ppo_number": ("text", "pension payment order number"), "monthly_pension": ("amount", "monthly pension")},
    "EMPLOYMENT_PROOF": {"employee_name": ("text", "employee name"), "employer": ("text", "employer"), "designation": ("text", "designation"),
                         "date_of_joining": ("date", "date of joining")},
}


class ExtractedField(BaseModel):
    field: str
    value: str | None = Field(description="the value exactly as printed, or null if it is not on the document")
    page: int = Field(ge=1)
    snippet: str = Field(description="the exact text on that page the value was read from")


class Extraction(BaseModel):
    fields: list[ExtractedField]


class Reading(BaseModel):
    pages: list[str] = Field(description="the full text of each page, in order, copied exactly as printed")
    fields: list[ExtractedField]


# ---------------------------------------------------------------- text
def embedded_text(pdf: bytes) -> list[str] | None:
    """Page texts from a PDF's own text layer, or None if any page lacks one (a scan): those go to OCR, never passed off as extracted."""
    from pypdf import PdfReader

    try:
        pages = [p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf)).pages]
    except Exception:
        return None
    if not pages or any(len(re.sub(r"\s", "", t)) < MIN_CHARS_PER_PAGE for t in pages):
        return None
    return pages


def pdf_contents(pdf: bytes) -> tuple[list[str], bool]:
    """Whatever text any page of a PDF carries, and whether it also holds pictures (or cannot be parsed), which only the AI can look at."""
    from pypdf import PdfReader

    try:
        pages = PdfReader(io.BytesIO(pdf)).pages
        return [p.extract_text() or "" for p in pages], any(len(p.images) for p in pages)
    except Exception:
        return [], True


# ---------------------------------------------------------------- synthetic PAN protection
PAN_RE = re.compile(r"\b(?:SYNP[0-9]{7}[A-Z]|[A-Z]{5}[0-9]{4}[A-Z])\b")  # synthetic or real: either is replaced before any text reaches Gemini
UNMASKED_AADHAAR = re.compile(r"(?<!\d)\d{4}\s?\d{4}\s?\d{4}(?!\d)")  # in an Aadhaar number field
# in free page text: the printed Aadhaar layout (three groups of four, first digit 2-9), so 12-digit account numbers are not mistaken for it
AADHAAR_IN_TEXT = re.compile(r"(?<![\dX])(?<![\dX][ -])[2-9]\d{3}[ -]\d{4}[ -]\d{4}(?![ -]?\d)")  # exactly three groups: not part of a longer number


# on an identity document: the same number with any spacing or none; only one whose check digit is right counts
AADHAAR_ANY_SPACING = re.compile(r"(?<![\dX])(?<![\dX][ -])(?=([2-9](?:[\s.-]{0,3}\d){11})(?![ .-]{0,3}\d))")  # digits on the next line are another value
AADHAAR_REMOVED = "[AADHAAR-REMOVED]"
ID_DOCUMENTS = ("PAN_CARD", "AADHAAR_MASKED", "PASSPORT", "VOTER_ID", "DRIVING_LICENCE")


def verhoeff_ok(number: str) -> bool:
    """The check digit every Aadhaar number carries (Verhoeff: the dihedral group D5)."""
    def times(a, b):
        return (a + b) % 5 + 5 * (b > 4) if a < 5 and b < 5 else (a + b) % 5 + 5 if a < 5 else (a - b) % 5 + 5 if b < 5 else (a - b) % 5

    step, c = (1, 5, 7, 6, 2, 8, 3, 0, 9, 4), 0
    for i, ch in enumerate(reversed(number)):
        d = int(ch)
        for _ in range(i % 8):
            d = step[d]
        c = times(c, d)
    return c == 0


def blank_aadhaar(text: str | None, identity: bool = False) -> str:
    """The text with every full Aadhaar number replaced by a marker, which full_aadhaar_in still recognises. `identity`: an identity
    document, where the number also counts without the usual spacing (elsewhere that could be an account number)."""
    text = AADHAAR_IN_TEXT.sub(AADHAAR_REMOVED, text or "")
    if identity or re.search(r"aadhaar|aadhar|uidai", text, re.I):
        # every starting point is tried (the pattern only looks ahead), so a year on the line above never hides the number after it
        spans = [m.span(1) for m in AADHAAR_ANY_SPACING.finditer(text) if verhoeff_ok(re.sub(r"\D", "", m.group(1)))]
        out, at = "", 0
        for start, end in spans:
            out += text[at:start] + (AADHAAR_REMOVED if end > at else "")
            at = max(at, end)
        text = out + text[at:]
    return text


def full_aadhaar_in(texts: list[str], identity: bool = False) -> bool:
    return any(AADHAAR_REMOVED in blank_aadhaar(t, identity) for t in texts)


def scrub(reading, doc_type: str):
    """An AI answer (Reading or Extraction) with full Aadhaar numbers blanked, done before it is stored or used anywhere."""
    identity, pages = doc_type in ID_DOCUMENTS, list(getattr(reading, "pages", []))
    fields = []
    for f in reading.fields:
        value, snippet = f.value, f.snippet
        if f.field == "aadhaar_masked":  # the number's own field: any 12 digits are a full number
            for n in set(UNMASKED_AADHAAR.findall(f"{value or ''} | {snippet}")):
                value, snippet = value and value.replace(n, AADHAAR_REMOVED), snippet.replace(n, AADHAAR_REMOVED)
                pages = [p.replace(n, AADHAAR_REMOVED) for p in pages]
        fields.append(f.model_copy(update={"value": value if value is None else blank_aadhaar(value, identity), "snippet": blank_aadhaar(snippet, identity)}))
    return reading.model_copy(update={"fields": fields} | ({"pages": [blank_aadhaar(p, identity) for p in pages]} if hasattr(reading, "pages") else {}))


def redact(pages: list[str]) -> tuple[list[str], dict[str, str]]:
    """Replace every PAN with a placeholder (the mapping stays on the backend) and blank out any full Aadhaar number, which is never needed."""
    pages = [blank_aadhaar(p) for p in pages]
    mapping: dict[str, str] = {}

    def sub(m):
        pan = m.group(0)
        for k, v in mapping.items():
            if v == pan:
                return k
        k = f"[PAN-{len(mapping) + 1}]"
        mapping[k] = pan
        return k

    return [PAN_RE.sub(sub, p) for p in pages], mapping


def restore(s: str | None, mapping: dict[str, str]) -> str | None:
    if s is None:
        return None
    for k, v in mapping.items():
        s = s.replace(k, v)
    return s


# ---------------------------------------------------------------- normalisation
DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d %b %Y", "%d %B %Y", "%d-%b-%Y")


def normalise(kind: str, raw: str | None) -> tuple[str | None, str | None]:
    """(value, problem). Unparseable values are kept as printed, with a note for the reviewer."""
    if raw is None or not str(raw).strip():
        return None, None
    s = str(raw).strip()
    if kind == "date":
        for f in DATE_FORMATS:
            try:
                return datetime.strptime(s, f).date().isoformat(), None
            except ValueError:
                pass
        return s, "date not in a recognised format"
    if kind in ("amount", "int"):
        t = re.sub(r"(?i)^(rs\.?|inr|₹)\s*", "", s).replace(",", "").replace(" ", "")
        if not re.fullmatch(r"\d{1,13}(\.\d{1,2})?", t):  # plain digits only: no sign, exponent, NaN or Infinity
            return s, "not a number"
        try:
            d = Decimal(t)
        except InvalidOperation:
            return s, "not a number"
        if kind == "int":
            return (str(int(d)), None) if d == int(d) else (s, "not a whole number")
        return (str(d.quantize(Decimal("0.01"))).removesuffix(".00"), None)
    if kind == "pan":
        p = s.upper().replace(" ", "")
        return p, None if PAN_RE.fullmatch(p) else "not in the PAN format (five letters, four digits, a letter)"
    if kind == "gender":
        return normalise_gender(s)
    if kind == "period":
        return normalise_period(re.sub(r"\s+", " ", s))
    return re.sub(r"\s+", " ", s), None


GENDER = {"m": "M", "male": "M", "f": "F", "female": "F", "o": "O", "other": "O", "transgender": "O", "t": "O"}


def normalise_gender(raw: str | None) -> tuple[str | None, str | None]:
    """The record's code (M, F, O) for a printed gender ("Female", "MALE", "F"); anything else is kept as printed, with a note."""
    if raw is None or not str(raw).strip():
        return None, None
    s = str(raw).strip()
    code = GENDER.get(re.sub(r"[^a-z]", "", s.lower()))
    return (code, None) if code else (s, "gender not recognised")


# A statement's income is per calendar month of its period, never per credit: a business with 58 receipts in six months earns its
# six-month total over 6, not over 58. The month count divides the income, so the period is parsed strictly: exactly one start and one
# end, stored as YYYY-MM..YYYY-MM. Anything else is flagged, and the person verifying the statement keys the period from the image
# (manual entry accepts only a recognised period), so a month count is never guessed.
MONTHS = {name: i % 12 + 1 for i, name in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec",
                                                    "january", "february", "march", "april", "may", "june", "july", "august", "september",
                                                    "october", "november", "december"))} | {"sept": 9}
PERIOD = re.compile(r"(?i)\s*(?:(?:statement\s+)?period\s*:?|from)?\s*(.+?)\s*(?:\.\.|\s(?:to|till|until)\s|\s[-–—]\s|[–—])\s*(.+?)\s*")


def _year_month(s: str) -> tuple[int, int] | None:
    """One printed date as (year, month): 2026-05, 2026-05-01, 01/05/2026, 05/2026, May 2026, 1 May 2026, 01-May-2026."""
    if m := re.fullmatch(r"(\d{4})[-/.](\d{1,2})(?:[-/.]\d{1,2})?", s):
        return int(m[1]), int(m[2])
    if m := re.fullmatch(r"\d{1,2}[-/.](\d{1,2})[-/.](\d{4})", s):
        return int(m[2]), int(m[1])
    if m := re.fullmatch(r"(\d{1,2})[-/.](\d{4})", s):
        return int(m[2]), int(m[1])
    if (m := re.fullmatch(r"(?:\d{1,2}[ -])?([A-Za-z]+)[ ,-]*(\d{4})", s)) and m[1].lower() in MONTHS:
        return int(m[2]), MONTHS[m[1].lower()]
    return None


def normalise_period(raw: str) -> tuple[str, str | None]:
    """A statement period as YYYY-MM..YYYY-MM, or the value as printed with a note when it is not one clear start and end."""
    m = PERIOD.fullmatch(raw)
    a, b = (_year_month(m[1]), _year_month(m[2])) if m else (None, None)
    if a and b and all(1 <= mo <= 12 and 2000 <= y <= 2100 for y, mo in (a, b)) and 1 <= (b[0] - a[0]) * 12 + b[1] - a[1] + 1 <= 36:
        return f"{a[0]:04d}-{a[1]:02d}..{b[0]:04d}-{b[1]:02d}", None
    return raw, "statement period not recognised: key the first and last month, e.g. 2026-05..2026-10"


def statement_months(period: str | None) -> int | None:
    """Calendar months a statement period covers ("2026-05..2026-10" is 6); None when the period is not recognised."""
    if not period:
        return None
    canonical, problem = normalise_period(str(period))
    if problem:
        return None
    a, b = canonical.split("..")
    return (int(b[:4]) - int(a[:4])) * 12 + int(b[5:]) - int(a[5:]) + 1


def squash(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


NUMBER_TOKEN = re.compile(r"(?i)(?:rs\.?|inr|₹)?\s*\d[\d,]*(?:\.\d+)?")


def printed_in(kind: str, raw: str | None, value: str | None, snippet: str) -> bool:
    """Is the value actually inside the quote?
    Numbers: the normalised value must equal one of the quote's own numbers exactly (so 62 does not match 62,000).
    Everything else: the printed form must appear on word boundaries, not as part of a longer word or number."""
    if value is None or not raw or not raw.strip():
        return True
    if kind in ("amount", "int"):
        return any(normalise(kind, t.strip()) == (value, None) for t in NUMBER_TOKEN.findall(snippet))
    return re.search(r"(?<![\w])" + re.escape(squash(raw)) + r"(?![\w])", squash(snippet)) is not None


def check_and_shape(doc_type: str, extraction: Extraction, pages: list[str], mapping: dict[str, str]) -> list[dict]:
    """Keep only the fields this document type has, restore PANs, normalise, and check each quoted snippet against the cited page."""
    spec = FIELDS[doc_type]
    out = {}
    for f in extraction.fields:
        if f.field not in spec or f.field in out:
            continue
        value, problem = normalise(spec[f.field][0], restore(f.value, mapping))
        snippet = restore(f.snippet, mapping) or ""
        notes = [problem] if problem else []
        if value is None:
            notes.append("not found on the document")  # the same note as a field the model left out: the reviewer looks for it
        else:
            if not 1 <= f.page <= len(pages):
                notes.append(f"cited page {f.page} does not exist")
            elif not snippet.strip() or squash(snippet) not in squash(pages[f.page - 1]):
                notes.append(f"quoted text not found on page {f.page}")
            elif not printed_in(spec[f.field][0], restore(f.value, mapping), value, snippet):
                notes.append("value does not appear in the quoted text")  # a real quote with a different value
        out[f.field] = {"field": f.field, "value": value, "page_no": f.page if 1 <= f.page <= len(pages) else None, "snippet": snippet[:500] or None,
                        "check_note": "; ".join(notes) or None}
    for name in spec:  # every expected field is present, null when the model did not find it
        out.setdefault(name, {"field": name, "value": None, "page_no": None, "snippet": None, "check_note": "not found on the document"})
    return [out[n] for n in spec]


def prompt(doc_type: str, pages: list[str]) -> str:
    spec = "\n".join(f"- {k}: {d} ({kind})" for k, (kind, d) in FIELDS[doc_type].items())
    body = "\n\n".join(f"<page {i}>\n{t}\n</page {i}>" for i, t in enumerate(pages, 1))
    return (f"You extract fields from a {doc_type.replace('_', ' ').lower()} for a bank loan file. The document text is below.\n"
            "Rules: copy each value exactly as printed; do not compute, infer or guess; use null if a field is not printed; give the page "
            "number and the exact text you read it from as the snippet. Placeholders like [PAN-1] stand for a PAN: copy them unchanged.\n"
            f"Fields:\n{spec}\n\n{body}")


def read_prompt(doc_type: str) -> str:
    spec = "\n".join(f"- {k}: {d} ({kind})" for k, (kind, d) in FIELDS[doc_type].items())
    return (f"The attached file is a {doc_type.replace('_', ' ').lower()} for a bank loan file. First write out the full text of every page, "
            "exactly as printed, one entry per page. Then extract the fields below. Rules: copy each value exactly as printed; do not compute, "
            "infer or guess; use null if a field is not printed or not legible; give the page number and, as the snippet, the exact text from "
            f"your page text that the value was read from.\nFields:\n{spec}")


class Gemini:
    """The Gemini Developer API (free tier, GEMINI_API_KEY). Only synthetic text with PANs removed is sent."""

    def __init__(self, api_key: str, model: str, relay_url: str = "", relay_secret: str = ""):
        from google import genai
        from google.genai import types

        # a hung call must not stall the job runner: it fails after 60 s and the job retries. With a relay, every call goes through it
        # (the relay passes the key on to Google and answers with Google's reply), locked by the shared secret.
        http = types.HttpOptions(timeout=60_000, base_url=relay_url.rstrip("/") + "/", headers={"x-relay-secret": relay_secret}) if relay_url else             types.HttpOptions(timeout=60_000)
        self.client, self.model = genai.Client(api_key=api_key, http_options=http), model

    def generate(self, text: str, schema: type[BaseModel], file: tuple[bytes, str] | None = None) -> BaseModel:
        """One structured call: the reply must validate against `schema`. `file` is (bytes, mime type), sent inline with the prompt."""
        from google.genai import types

        contents = [types.Part.from_bytes(data=file[0], mime_type=file[1]), text] if file else text
        r = self.client.models.generate_content(model=self.model, contents=contents,
                                                config=types.GenerateContentConfig(response_mime_type="application/json", response_schema=schema, temperature=0))
        return r.parsed if isinstance(r.parsed, schema) else schema.model_validate_json(r.text)

    def extract(self, doc_type: str, pages: list[str]) -> Extraction:
        return self.generate(prompt(doc_type, pages), Extraction)

    def read(self, doc_type: str, data: bytes, mime: str) -> Reading:
        """A scan or photo: page text and fields from the image, in one call."""
        return self.generate(read_prompt(doc_type), Reading, (data, mime))


def is_rate_limit(e: Exception) -> bool:
    """Quota, rate limit or temporary overload: retry later rather than count it as a failure of the document."""
    return getattr(e, "code", None) in (429, 503) or any(s in str(e)[:120] for s in ("RESOURCE_EXHAUSTED", "UNAVAILABLE", "429", "503"))
