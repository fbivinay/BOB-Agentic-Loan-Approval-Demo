"""The one-word AI view of an application: from the enquiry's checks, then in line with the formal assessment."""

from decimal import Decimal as D

from app.routers.applications import risk

TERMS = [{"kind": "REQUESTED", "amount": D(150000), "rate_bp": 1150, "tenure_months": 24}]  # EMI 7,026


def word(score=836, income="80000", emis="0", rec=None, passed=False, best=150000, **est):
    e = {"existing_emis": emis, "income_used": income, "foir_limit_percent": 50, "likely_eligible": True, "credit": {"score": score}} | est
    r = risk({"enquiry_estimate": e, "ai_recommendation": rec, "problem_passed": passed}, TERMS + [TERMS[0] | {"kind": "ELIGIBLE", "amount": D(best)}], TERMS[0])
    return r and r["word"]


def test_one_word_from_the_enquirys_checks():
    assert word() == "Good"
    assert word(income="54000", emis="20769") == "Risky"  # 27,795 of EMIs is 51% of the income
    assert word(income="54000", emis="17000") == "Moderate"  # 44%: close to the limit
    assert word(score=649) == "Risky" and word(score=700) == word(score=-1) == word(score=None) == "Moderate"
    assert word(passed=True) == word(income=None) == "Moderate"


def test_the_formal_assessment_has_the_last_word():
    assert word(rec="POTENTIALLY_INELIGIBLE") == "Risky" and word(rec="REFER_FOR_FURTHER_REVIEW") == "Moderate"
    assert word(rec="RECOMMENDED_FOR_APPROVAL") == "Good" and word(score=649, rec="RECOMMENDED_FOR_APPROVAL") == "Moderate"
    assert risk({"enquiry_estimate": None, "ai_recommendation": None}, TERMS, TERMS[0]) is None
    assert word(rec="RECOMMENDED_FOR_APPROVAL", best=130000) == "Risky"  # the loan going ahead is above the one recommended
