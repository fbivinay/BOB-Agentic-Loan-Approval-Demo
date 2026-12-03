"""The declared income against this bank's own statement of the account (salary credited here)."""

from datetime import date
from decimal import Decimal as D

from app import bank_statement as bs


def rows(*amounts):
    return [{"month": date(2026, m, 1), "salary_credits": D(a), "salary_credit_count": 1 if a else 0, "salary_from": "Salary - Globex" if a else None,
             "emi_debits": D(2000)} for m, a in zip(range(5, 11), amounts)]


def test_a_declaration_close_to_the_credits_matches_and_a_far_one_differs():
    s = bs.summary(rows(44000, 45000, 44500, 44000, 45000, 44500))
    assert s["average"] == D("44500") and s["months_with_income"] == 6 and s["payer"] == "Salary - Globex" and s["emi_per_month"] == D("2000")
    ok = bs.check(D("46000"), s, 15)
    assert ok["verdict"] == "MATCHES" and "it matches" in ok["text"]
    far = bs.check(D("60000"), s, 15)
    assert far["verdict"] == "DIFFERS" and far["difference_percent"] == "34.8" and "higher" in far["text"]


def test_no_income_credits_means_the_salary_is_not_paid_here():
    assert bs.check(D("50000"), bs.summary(rows(0, 0, 0, 0, 0, 0)), 15)["verdict"] == "NO_INCOME"
    assert bs.check(D("50000"), bs.summary([]), 15)["verdict"] == "NO_STATEMENT"
    assert bs.check(None, bs.summary(rows(44000, 45000, 0, 0, 0, 0)), 15)["verdict"] == "NOT_DECLARED"
