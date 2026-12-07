"""Indicative figures for a draft enquiry. Deterministic, from the active rule set, using only what the customer declares and what
the bank itself holds about an existing customer. No bureau pull, no external KYC, no AI, no workflow.

Because the credit history is only declared at this stage, the rate is a range and the amount is computed at the top of that range,
so the estimate errs on the low side. Everything is labelled as an estimate, not a loan offer.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_FLOOR, Decimal

from app.policy import finance
from app.policy.engine import SALARIED, age_on
from app.policy.ruleset import RuleSet

D = Decimal
DISCLAIMER = ("Indicative estimate, not a loan offer. Based on declared details, the bank's own records and this month's credit profile.")


@dataclass(frozen=True)
class EnquiryInput:
    bank_relationship: str                  # ETB | NTB
    declared_credit_history: str            # ESTABLISHED | LIMITED | NONE | UNKNOWN
    date_of_birth: date
    employment_type: str
    declared_net_income: Decimal | None     # None: not asked at the enquiry; the income documents tell it at assessment
    other_lender_emi: Decimal               # EMIs the customer declares to other lenders
    requested_amount: Decimal
    requested_tenure_months: int
    as_of: date
    # existing-customer facts from the bank's own records (None for NTB)
    bob_emi_total: Decimal | None = None
    observed_income: Decimal | None = None
    observed_income_months: int | None = None
    kyc_current: bool = False
    income_at_bob: bool = False             # staff ticked: the income is credited to this Bank of Baroda account
    is_staff: bool = False
    is_nri: bool = False
    documents_available: frozenset[str] = field(default_factory=frozenset)
    # the credit check made at the enquiry (this month's credit profile for the PAN): {"score": int | None, "history_status": ...}.
    # None when it could not be made (a new-to-bank person without a PAN): then the declared history decides, as before.
    credit: dict | None = None


def no_score(i: EnquiryInput) -> bool:
    return i.credit is not None and i.credit.get("score") is None


def segment(i: EnquiryInput) -> str:
    if i.credit is not None:  # the credit check, not the declaration
        h = {"ESTABLISHED": "EST", "THIN": "THIN", "NO_HISTORY": "NTC"}.get(i.credit.get("history_status"), "EST")
    else:
        h = {"ESTABLISHED": "EST", "LIMITED": "THIN", "NONE": "NTC"}.get(i.declared_credit_history, "EST")
    return f"{i.bank_relationship}_{h}"


def _priced(rs: RuleSet, i: EnquiryInput, bp: int) -> int:
    """A band rate with the new-to-bank premium, kept inside the scheme's rate limits."""
    seg = segment(i)
    if i.bank_relationship == "NTB":
        bp += int(rs.param("pricing.ntb_premium_bp", seg).value)
    return min(max(bp, int(rs.param("pricing.min_rate_bp", seg).value)), int(rs.param("pricing.max_rate_bp", seg).value))


def rate_table(rs: RuleSet, i: EnquiryInput) -> list[dict]:
    """The price of each credit-score band for this customer (the new-to-bank premium included), below the minimum not eligible, and
    the no-score row (-1) with its income limit."""
    seg = segment(i)
    minimum = rs.param("bureau.min_score", seg).value
    rows, upper = [], None
    for b in rs.param("pricing.score_bands", seg).value:  # highest band first (checked when the rule set is loaded)
        if b["min_score"] < minimum:
            break
        rows.append({"label": f"{b['min_score']} or more" if upper is None else f"{b['min_score']} to {upper - 1}", "min": b["min_score"],
                     "max": None if upper is None else upper - 1, "rate_percent": f"{_priced(rs, i, int(b['rate_bp'])) / 100:.2f}"})
        upper = b["min_score"]
    rows.append({"label": f"Below {minimum}", "min": 0, "max": minimum - 1, "rate_percent": None})
    limit, _ = rs.foir_no_score(seg)
    rows.append({"label": "No credit score (-1)", "min": -1, "max": -1, "rate_percent": f"{_priced(rs, i, int(rs.param('pricing.no_score_rate_bp', seg).value)) / 100:.2f}",
                 "note": f"only if all EMIs stay within {limit}% of income"})
    return rows


def rate_range(rs: RuleSet, i: EnquiryInput) -> tuple[int, int, str]:
    seg = segment(i)
    if i.credit is not None:  # the score is known: one rate, not a range
        score = i.credit.get("score")
        if score is None:
            r = _priced(rs, i, int(rs.param("pricing.no_score_rate_bp", seg).value))
            return r, r, "no credit score: priced at the no-score rate"
        band = next(b for b in rs.param("pricing.score_bands", seg).value if score >= b["min_score"])
        r = _priced(rs, i, int(band["rate_bp"]))
        return r, r, f"credit score {score}"
    bands = rs.param("pricing.score_bands", seg).value
    eligible_bands = [b["rate_bp"] for b in bands if b["min_score"] >= rs.param("bureau.min_score", seg).value]
    if i.declared_credit_history == "NONE":
        lo = hi = int(rs.param("pricing.no_score_rate_bp", seg).value)
        basis = "no credit history declared: priced in the middle band"
    elif i.declared_credit_history == "LIMITED":
        lo, hi = min(eligible_bands), max(max(eligible_bands), int(rs.param("pricing.no_score_rate_bp", seg).value))
        basis = "limited credit history declared: final rate depends on the credit assessment"
    else:
        lo, hi = min(eligible_bands), max(eligible_bands)
        basis = "depends on the credit score found at the formal assessment"
    if i.bank_relationship == "NTB":
        prem = int(rs.param("pricing.ntb_premium_bp", seg).value)
        lo, hi = lo + prem, hi + prem
    floor, ceil = int(rs.param("pricing.min_rate_bp", seg).value), int(rs.param("pricing.max_rate_bp", seg).value)
    return min(max(lo, floor), ceil), min(max(hi, floor), ceil), basis


GROUP_LABEL = {"INCOME": "Income proof"}


def documents(rs: RuleSet, i: EnquiryInput) -> dict:
    """The checklist for this person. `required`: each must be provided (the self-employed: the ITR; a pensioner: the pension
    order). `any_of`: each group needs one of its options (none since v15; applications begun earlier have one). `optional`: accepted
    and used, never required.
    `waived`: not needed (the bank already holds it). A group with a waived member is already satisfied, so its other options become
    optional: an ITR is still the first evidence of income when the customer brings one."""
    kind = "SALARIED" if i.employment_type in SALARIED else "PENSIONER" if i.employment_type == "PENSIONER" else "SELF_EMPLOYED"
    waivers = set()
    if i.bank_relationship == "ETB" and i.kyc_current:
        waivers.add("ETB_KYC_CURRENT")
    if i.bank_relationship == "ETB" and i.income_at_bob:
        waivers.add("ETB_INCOME_AT_BOB")
    required, waived, optional, groups, satisfied = [], [], [], {}, set()
    for d in rs.param("documents.required", segment(i)).value:
        if not ("ALL" in d["applies"] or kind in d["applies"]):
            continue
        item = {"code": d["code"], "label": d["label"]}
        if set(d["waived_if"]) & waivers:
            waived.append(item)
            if d.get("one_of"):
                satisfied.add(d["one_of"])
        elif kind in d.get("required_for", []):
            required.append(item)
            if d.get("one_of"):
                satisfied.add(d["one_of"])
        elif d.get("one_of"):
            groups.setdefault(d["one_of"], []).append(item)
        elif d.get("optional"):
            optional.append(item)
        else:
            required.append(item)
    any_of = []
    for g, options in groups.items():
        if g in satisfied:
            optional = options + optional
        else:
            any_of.append({"group": g, "label": GROUP_LABEL.get(g, g.replace("_", " ").capitalize()), "options": options})
    have = set(i.documents_available)
    listed = required + [o for g in any_of for o in g["options"]] + optional
    return {"required": required, "any_of": any_of, "optional": optional, "waived": waived,
            "available": [d for d in listed if d["code"] in have],
            "missing": [d for d in required if d["code"] not in have]
            + [{"code": g["group"], "label": f"{g['label']}: " + " or ".join(o["label"].lower() for o in g["options"])}
               for g in any_of if not any(o["code"] in have for o in g["options"])]}


def estimate(rs: RuleSet, i: EnquiryInput) -> dict:
    seg = segment(i)
    V = lambda n: rs.param(n, seg).value  # noqa: E731
    notes: list[str] = []
    age = age_on(i.date_of_birth, i.as_of)
    salaried = i.employment_type in SALARIED
    max_age = V("age.max_at_maturity.salaried" if salaried else "age.max_at_maturity.non_salaried")
    allowed = [t for t in range(V("tenure.min_months"), V("tenure.max_months") + 1) if age_on(i.date_of_birth, finance.add_months(i.as_of, t)) <= max_age]
    options = [t for t in range(V("tenure.min_months"), V("tenure.max_months") + 1, V("tenure.step_months")) if t in allowed]
    if age < V("age.min_years"):
        notes.append(f"Below the minimum age of {V('age.min_years')}: not eligible at present.")
    if not allowed:
        notes.append(f"Even the shortest tenure would end after age {max_age}: not eligible under this scheme.")
    if i.employment_type == "PENSIONER":
        notes.append("Pensioners are usually served by a separate pensioner scheme; the formal assessment will refer this case.")
    if i.is_staff:
        notes.append("Bank staff: eligibility under this scheme will be reviewed at the formal stage.")
    if i.is_nri:
        notes.append("Non-resident: eligibility under this scheme will be reviewed at the formal stage.")

    income = i.declared_net_income
    # the bank's own salary records count only when staff confirm the income is credited to this account: being an existing customer
    # does not mean the salary is paid in here
    if i.income_at_bob and i.observed_income is not None and (i.observed_income_months or 0) >= 3:
        if income is not None and i.observed_income < income * D("0.85"):
            notes.append(f"Salary credits seen at the bank average {i.observed_income:,.0f}, below the declared {income:,.0f}; the estimate uses the lower figure.")
        income = i.observed_income if income is None else min(income, i.observed_income)
    if income is not None and income < V("income.min_net_monthly"):
        notes.append(f"Net income below {V('income.min_net_monthly'):,} a month: not eligible at present.")
    obligations = i.other_lender_emi + (i.bob_emi_total or D(0))
    lo, hi, basis = rate_range(rs, i)
    score = (i.credit or {}).get("score")
    if score is not None and score < V("bureau.min_score"):
        notes.append(f"Credit score {score} is below the minimum of {V('bureau.min_score')}: not eligible under this scheme.")
    # without a credit score the loan must fit a lower share of income
    foir = rs.foir_no_score(seg)[0] if no_score(i) else V("foir.max_percent")
    if no_score(i):
        notes.append(f"No credit score: a loan is possible only if all EMIs, including this one, stay within {foir}% of income.")
    step, lo_amt = V("loan.amount_step"), V("loan.min_amount")
    tenure = min(max(i.requested_tenure_months, V("tenure.min_months")), max(allowed)) if allowed else None
    by_tenure: dict[int, Decimal] = {}
    best = None
    if income is None:
        # the income is known only from the ITR, salary slips or bank statement: the rate and the EMI for the request, and the amount is
        # sized at assessment. Only the scheme's own limits apply here.
        for_request = (min(i.requested_amount, D(V("loan.max_amount"))) / step).to_integral_value(ROUND_FLOOR) * step if tenure else D(0)
        if tenure and for_request < lo_amt:
            notes.append(f"The minimum loan is {lo_amt:,}.")
        notes.append("How much can be lent is worked out at assessment, from the income on the ITR, salary slips or bank statement.")
    else:
        room = max(D(0), income * D(foir) / 100 - obligations)
        ceiling = min(D(V("loan.max_amount")), income * V("loan.max_income_multiple"))

        def amount(t: int) -> Decimal:
            return (min(ceiling, room * finance.annuity_factor(hi, t)) / step).to_integral_value(ROUND_FLOOR) * step

        by_tenure = {t: amount(t) for t in options}
        best = max(by_tenure.values(), default=D(0))
        for_request = (min(i.requested_amount, amount(tenure)) / step).to_integral_value(ROUND_FLOOR) * step if tenure else D(0)
        if best < lo_amt and allowed and income >= V("income.min_net_monthly"):
            notes.append(f"Existing EMIs of {obligations:,.0f} leave too little room under the {foir}% limit for the minimum loan of {lo_amt:,}.")
        if tenure and for_request < i.requested_amount and for_request >= lo_amt:
            notes.append(f"The requested {i.requested_amount:,.0f} is above the indicative limit for {tenure} months; about {for_request:,.0f} looks possible.")
    emi_lo = finance.emi(for_request, lo, tenure) if for_request >= lo_amt and tenure else None
    emi_hi = finance.emi(for_request, hi, tenure) if for_request >= lo_amt and tenure else None
    eligible_now = not any("not eligible" in n for n in notes) and (best if best is not None else for_request) >= lo_amt
    return {
        "disclaimer": DISCLAIMER, "policy": rs.identity, "segment_hint": seg, "as_of": i.as_of.isoformat(),
        "likely_eligible": eligible_now, "notes": notes,
        "income_used": None if income is None else str(income.quantize(D("1"))), "existing_emis": str(obligations.quantize(D("1"))),
        "rate_range_percent": [f"{lo / 100:.2f}", f"{hi / 100:.2f}"], "rate_basis": basis,
        # the credit check: score -1 means checked and no score; None means not checked (no PAN)
        "credit": None if i.credit is None else {"score": -1 if score is None else score, "history_status": i.credit.get("history_status"),
                                                 "source": i.credit.get("source"), "checked_for": i.credit.get("period_start"),
                                                 "checked_on": i.credit.get("checked_on")},
        "rate_table": rate_table(rs, i), "foir_limit_percent": foir,
        "tenure_options_months": options, "max_tenure_months": max(allowed) if allowed else None,
        "indicative_max_amount": None if best is None else str(best), "indicative_by_tenure": {str(t): str(a) for t, a in by_tenure.items()},
        "requested": {"amount": str(i.requested_amount), "tenure_months": i.requested_tenure_months},
        "indicative_for_request": {"amount": str(for_request), "tenure_months": tenure,
                                   "emi_range": [str(emi_lo), str(emi_hi)] if emi_lo else None},
        "documents": documents(rs, i),
    }
