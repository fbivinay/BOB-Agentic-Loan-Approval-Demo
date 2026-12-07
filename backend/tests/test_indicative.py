"""Indicative figures for a draft enquiry: declared data and the bank's own records only, labelled, conservative."""

import inspect
from dataclasses import replace
from datetime import date
from decimal import Decimal as D

from app.policy import indicative as ind
from app.policy import ruleset

RS = ruleset.load()
TODAY = date(2026, 11, 26)


def inp(**over) -> ind.EnquiryInput:
    base = dict(bank_relationship="ETB", declared_credit_history="ESTABLISHED", date_of_birth=date(1990, 5, 14), employment_type="SALARIED_PRIVATE",
                declared_net_income=D(60000), other_lender_emi=D(0), requested_amount=D(400000), requested_tenure_months=36, as_of=TODAY,
                bob_emi_total=D(6000), observed_income=D(60000), observed_income_months=6, kyc_current=True, income_at_bob=True)
    return ind.EnquiryInput(**(base | over))


def codes(docs: list) -> set:
    return {d["code"] for d in docs}


def test_every_estimate_is_labelled_not_an_offer_and_names_its_policy():
    e = ind.estimate(RS, inp())
    assert "not a loan offer" in e["disclaimer"].lower() and "credit profile" in e["disclaimer"].lower()
    assert e["policy"].startswith("baroda_personal_loan #15")


def test_the_estimate_takes_no_bureau_or_external_check_input():
    fields = set(inspect.signature(ind.EnquiryInput).parameters)
    assert not {f for f in fields if any(w in f for w in ("bureau", "score", "tradeline", "dpd", "pan_status", "aadhaar"))}


def test_a_strong_existing_customer_gets_a_range_and_a_conservative_amount():
    e = ind.estimate(RS, inp())
    assert e["likely_eligible"] and e["rate_range_percent"] == ["10.50", "13.00"]
    assert e["indicative_for_request"]["amount"] == "400000" and e["tenure_options_months"] == [12, 24, 36, 48, 60]
    lo, hi = (D(x) for x in e["indicative_for_request"]["emi_range"])
    assert lo < hi  # the EMI is shown as a range too


def test_new_to_bank_customers_carry_the_premium_and_no_history_is_priced_mid_band():
    assert ind.estimate(RS, inp(bank_relationship="NTB", bob_emi_total=None, observed_income=None, observed_income_months=None))["rate_range_percent"] == ["11.50", "14.00"]
    e = ind.estimate(RS, inp(declared_credit_history="NONE"))
    assert e["rate_range_percent"] == ["12.00", "12.00"] and "middle" in e["rate_basis"]
    assert ind.estimate(RS, inp(declared_credit_history="LIMITED"))["rate_range_percent"] == ["10.50", "13.00"]


def test_income_used_is_the_lower_of_declared_and_what_the_bank_sees():
    e = ind.estimate(RS, inp(observed_income=D(42000)))
    assert e["income_used"] == "42000" and any("below the declared" in n for n in e["notes"])
    assert ind.estimate(RS, inp(observed_income=D(42000), observed_income_months=2))["income_used"] == "60000"  # too few months to rely on


def test_existing_emis_reduce_the_amount_and_can_leave_no_room():
    more = ind.estimate(RS, inp(other_lender_emi=D(10000)))
    assert D(more["indicative_max_amount"]) < D(ind.estimate(RS, inp())["indicative_max_amount"])
    none = ind.estimate(RS, inp(other_lender_emi=D(24000)))
    assert not none["likely_eligible"] and any("too little room" in n for n in none["notes"])


def test_a_request_above_the_limit_is_shown_reduced():
    e = ind.estimate(RS, inp(requested_amount=D(2000000)))
    assert D(e["indicative_for_request"]["amount"]) < D(2000000) and any("looks possible" in n for n in e["notes"])


def test_age_rules_shape_or_block_the_estimate():
    young = ind.estimate(RS, inp(date_of_birth=date(2006, 1, 1)))
    assert not young["likely_eligible"] and any("minimum age" in n for n in young["notes"])
    near = ind.estimate(RS, inp(date_of_birth=date(1969, 1, 1), requested_tenure_months=60))
    assert near["max_tenure_months"] < 60 and near["indicative_for_request"]["tenure_months"] == near["max_tenure_months"]


def test_flags_are_notes_for_the_formal_stage_not_rejections():
    for over, word in ((dict(is_staff=True), "staff"), (dict(is_nri=True), "non-resident"), (dict(employment_type="PENSIONER"), "pensioner")):
        e = ind.estimate(RS, inp(**over))
        assert any(word in n.lower() for n in e["notes"]) and e["likely_eligible"]


def test_everyone_brings_id_proof_and_the_bank_statement_and_the_rest_follows_employment():
    everyone = {"PAN_CARD", "ADDRESS_PROOF", "BANK_STATEMENT_6M"}  # v15: existing customers with current KYC and salary paid in here too
    for here in (True, False):
        d = ind.estimate(RS, inp(income_at_bob=here))["documents"]
        assert codes(d["required"]) == everyone and d["any_of"] == d["waived"] == []
        assert [x["code"] for x in d["optional"]] == ["ITR_2Y", "SALARY_SLIPS_3M", "PENSION_PROOF"]
    business = ind.estimate(RS, inp(bank_relationship="NTB", employment_type="SELF_EMPLOYED_BUSINESS"))["documents"]
    assert codes(business["required"]) == everyone | {"ITR_2Y", "BUSINESS_PROOF"} and codes(business["optional"]) == {"PENSION_PROOF"}
    pension = ind.estimate(RS, inp(employment_type="PENSIONER"))["documents"]
    assert codes(pension["required"]) == everyone | {"PENSION_PROOF"} and codes(pension["optional"]) == {"ITR_2Y"}


def test_missing_documents_are_what_is_required_minus_what_the_customer_has():
    d = ind.estimate(RS, replace(inp(), documents_available=frozenset({"ITR_2Y", "PAN_CARD"})))["documents"]
    assert codes(d["available"]) == {"ITR_2Y", "PAN_CARD"}
    assert codes(d["missing"]) == {"ADDRESS_PROOF", "BANK_STATEMENT_6M"}  # optional slips are never missing


def test_the_bank_salary_record_counts_only_when_ticked():
    low = dict(declared_net_income=D(90000), observed_income=D(60000), observed_income_months=6)
    assert ind.estimate(RS, inp(**low))["income_used"] == "60000"  # ticked: the lower of declared and the salary the bank sees
    assert ind.estimate(RS, inp(**low, income_at_bob=False))["income_used"] == "90000"  # paid elsewhere: the bank's record says nothing


def test_estimates_are_deterministic():
    assert ind.estimate(RS, inp()) == ind.estimate(RS, inp())


def test_a_known_credit_score_gives_one_rate_and_the_band_table():
    good = ind.estimate(RS, inp(credit={"score": 772, "history_status": "ESTABLISHED"}))
    assert good["rate_range_percent"] == ["10.50", "10.50"] and good["credit"]["score"] == 772 and good["foir_limit_percent"] == 50
    assert [(r["label"], r["rate_percent"]) for r in good["rate_table"]] == [
        ("750 or more", "10.50"), ("700 to 749", "11.50"), ("650 to 699", "13.00"), ("Below 650", None), ("No credit score (-1)", "12.00")]
    assert ind.estimate(RS, inp(credit={"score": 712, "history_status": "ESTABLISHED"}))["rate_range_percent"] == ["11.50", "11.50"]
    low = ind.estimate(RS, inp(credit={"score": 610, "history_status": "ESTABLISHED"}))
    assert not low["likely_eligible"] and any("below the minimum of 650" in n for n in low["notes"])
    ntb = ind.estimate(RS, inp(bank_relationship="NTB", credit={"score": 772, "history_status": "ESTABLISHED"}))
    assert ntb["rate_range_percent"] == ["11.50", "11.50"] and ntb["rate_table"][0]["rate_percent"] == "11.50"  # the new-to-bank premium


def test_no_credit_score_is_minus_one_and_must_fit_within_40_percent_of_income():
    base = dict(declared_net_income=D(60000), observed_income=D(60000), other_lender_emi=D(0), bob_emi_total=D(23000), requested_amount=D(100000))
    scored = ind.estimate(RS, inp(**base, credit={"score": 760, "history_status": "ESTABLISHED"}))
    none = ind.estimate(RS, inp(**base, credit={"score": None, "history_status": "NO_HISTORY"}))
    assert none["credit"]["score"] == -1 and none["foir_limit_percent"] == 40 and none["rate_range_percent"] == ["12.00", "12.00"]
    # EMIs of 23,000 on 60,000 is 38%: room under 50% (7,000 a month) but only 1,000 under 40%, too little for the minimum loan
    assert scored["likely_eligible"] and D(scored["indicative_max_amount"]) > D(200000)
    assert not none["likely_eligible"] and D(none["indicative_max_amount"]) < D(50000)
    assert any("within 40% of income" in n for n in none["notes"])
    # not checked (a new-to-bank person without a PAN): the declared history decides, as before
    unchecked = ind.estimate(RS, inp(credit=None))
    assert unchecked["credit"] is None and unchecked["rate_range_percent"] == ["10.50", "13.00"] and unchecked["foir_limit_percent"] == 50


def test_without_a_declared_income_only_the_rate_and_the_emi_are_shown():
    # no income asked at the enquiry and the salary not credited here: the amount is sized at assessment from the income documents
    e = ind.estimate(RS, inp(declared_net_income=None, income_at_bob=False, credit={"score": 760, "history_status": "ESTABLISHED"}))
    assert e["income_used"] is None and e["indicative_max_amount"] is None and e["indicative_by_tenure"] == {}
    assert e["rate_range_percent"] == ["10.50", "10.50"] and e["indicative_for_request"]["amount"] == "400000"
    assert e["indicative_for_request"]["emi_range"][0] == e["indicative_for_request"]["emi_range"][1]  # one EMI for the request
    assert e["likely_eligible"] and any("worked out at assessment" in n for n in e["notes"])
    # salary credited here: the bank's own record is the income, so the limits are worked out too
    here = ind.estimate(RS, inp(declared_net_income=None, income_at_bob=True, credit={"score": 760, "history_status": "ESTABLISHED"}))
    assert here["income_used"] == "60000" and here["indicative_max_amount"] is not None
    # a low score still makes it ineligible without any income
    assert not ind.estimate(RS, inp(declared_net_income=None, income_at_bob=False, credit={"score": 600, "history_status": "ESTABLISHED"}))["likely_eligible"]
