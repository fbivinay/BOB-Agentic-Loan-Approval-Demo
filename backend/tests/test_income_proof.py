"""Income proof at the enquiry: the main information from each kind of document, and which income the enquiry uses."""

from decimal import Decimal as D

from app import income_proof as ip


def test_a_salary_slip_gives_the_net_pay_as_the_monthly_income():
    s = ip.summarise("SALARY_SLIP", {"employee_name": "Deepa Amin", "employer": "Coastal Tech", "month": "2026-10", "gross": "72000", "deductions": "8000",
                                     "net": "64000"}, "Deepa Amin")
    assert (s["kind"], s["monthly_income"], s["period"], s["issuer"], s["name_matches"]) == ("Salary slip", "64000", "2026-10", "Coastal Tech", True)


def test_an_itr_gives_a_twelfth_of_the_gross_total_income():
    s = ip.summarise("ITR", {"name": "Harish Pai", "assessment_year": "2026-27", "gross_total_income": "1260000", "pan": "SYNP0000001A"}, "Harish  Pai")
    assert s["monthly_income"] == "105000" and s["period"] == "Assessment year 2026-27" and s["name_matches"]


def test_a_bank_statement_gives_income_credits_per_month_and_emis():
    s = ip.summarise("BANK_STATEMENT", {"account_holder": "Varun Rai", "institution": "Canara Bank", "period": "2026-05..2026-10",
                                        "income_credit_total": "330000", "emi_debit_total": "54000"}, "Varun Rai")
    assert (s["monthly_income"], s["emi_per_month"], s["months"]) == ("55000", "9000", 6)


def test_a_different_name_is_flagged_and_initials_are_fine():
    assert ip.name_matches("Ravi Shetty", "Kavitha Gatty") is False
    assert ip.name_matches("K. Gatty", "Kavitha Gatty") is True
    assert ip.name_matches("Gatty Kavitha", "Kavitha Gatty") is True
    assert ip.name_matches(None, "Kavitha Gatty") is None


def test_the_enquiry_uses_the_itr_then_slips_then_the_statement():
    docs = [{"doc_type": "BANK_STATEMENT", "reading": {"monthly_income": "58000"}},
            {"doc_type": "SALARY_SLIP", "reading": {"monthly_income": "60000"}}, {"doc_type": "SALARY_SLIP", "reading": {"monthly_income": "62000"}}]
    assert ip.document_income(docs) == (D("61000"), "Salary slip")
    assert ip.document_income(docs + [{"doc_type": "ITR", "reading": {"monthly_income": "70000"}}]) == (D("70000"), "Income tax return")
    assert ip.document_income([{"doc_type": "ITR", "reading": {"not_read": "budget"}}]) == (None, None)


def test_identity_document_problems():
    customer = {"full_name": "Akash Maroli", "date_of_birth": "2001-08-26", "pan": "SYNP1694666M"}
    s = ip.summarise("PAN_CARD", {"name": "AKSH MAROLI", "dob": "2001-08-26", "pan": "SYNP1694666M"}, customer)
    assert s["name_matches"] is False and len(s["problems"]) == 1 and "AKSH MAROLI" in s["problems"][0]
    s = ip.summarise("AADHAAR_MASKED", {"name": "Akash Maroli", "dob": "2001-09-02"}, customer)
    assert s["problems"] == ["Date of birth on the document is 2001-09-02, the customer's is 2001-08-26"]
    assert ip.summarise("PAN_CARD", {"name": "Akash Maroli", "dob": "2001-08-26", "pan": "SYNP1694666M"}, customer)["problems"] == []
    assert "PAN on the document" in ip.summarise("ITR", {"name": "Akash Maroli", "pan": "SYNP1694667M"}, customer)["problems"][0]


def test_cross_check_slips_against_statement():
    doc = lambda t, v: {"doc_type": t, "reading": {"monthly_income": v}}  # noqa: E731
    assert ip.cross_check([doc("SALARY_SLIP", "67500"), doc("BANK_STATEMENT", "50000")])[0].endswith("35% higher")
    assert ip.cross_check([doc("SALARY_SLIP", "51000"), doc("BANK_STATEMENT", "50000")]) == []
    assert ip.cross_check([doc("SALARY_SLIP", "67500")]) == []
    assert ip.cross_check([doc("PENSION_ORDER", "67500"), doc("BANK_STATEMENT", "50000")])[0].startswith("Pension proof shows 67,500")
    # the ITR is income before tax: 15% above the credits is usual, 55% is not; below them is fine (expenses)
    assert ip.cross_check([doc("ITR", "57500"), doc("BANK_STATEMENT", "50000")]) == ip.cross_check([doc("ITR", "30000"), doc("BANK_STATEMENT", "50000")]) == []
    assert ip.cross_check([doc("ITR", "77500"), doc("BANK_STATEMENT", "50000")])[0].endswith("55% higher")


def test_while_documents_disagree_the_lower_income_is_used_until_passed():
    doc = lambda t, v, **k: {"doc_type": t, "reading": {"monthly_income": v, **k}}  # noqa: E731
    assert ip.document_income([doc("SALARY_SLIP", "54000"), doc("BANK_STATEMENT", "39859")]) == (D("39859"), "Bank statement")
    assert ip.document_income([doc("SALARY_SLIP", "30000"), doc("BANK_STATEMENT", "50000")]) == (D("30000"), "Salary slip")
    assert ip.document_income([doc("ITR", "77500"), doc("BANK_STATEMENT", "50000")]) == (D("50000"), "Bank statement")
    slip = doc("SALARY_SLIP", "54000")
    text = ip.cross_check([slip, doc("BANK_STATEMENT", "39859")])[0]
    assert ip.document_income([slip, doc("BANK_STATEMENT", "39859", accepted_checks=[{"text": text}])]) == (D("54000"), "Salary slip")


def test_missing_id():
    d = lambda t: {"doc_type": t}  # noqa: E731
    assert ip.missing_id([]) == ["PAN card", "Aadhaar, driving licence or passport", "Bank statement"]
    assert ip.missing_id([d("PAN_CARD"), d("BANK_STATEMENT")]) == ["Aadhaar, driving licence or passport"]
    ids = [d("PAN_CARD"), d("PASSPORT")]  # the statement is mandatory for everyone, whatever else they bring
    assert ip.missing_id([*ids, d("SALARY_SLIP"), d("ITR")], "SALARIED_PRIVATE") == ["Bank statement"]
    ids.append(d("BANK_STATEMENT"))  # the ITR is mandatory for the self-employed only, the pension proof for a pensioner only
    assert ip.missing_id(ids, "SALARIED_PRIVATE") == ip.missing_id([*ids, d("ITR")], "SELF_EMPLOYED_PROFESSIONAL") == ip.missing_id([*ids, d("PENSION_ORDER")], "PENSIONER") == []
    assert ip.missing_id(ids, "SELF_EMPLOYED_BUSINESS") == ["Income tax return"] and ip.missing_id(ids, "PENSIONER") == ["Pension proof"]


def test_a_statement_shorter_than_six_months_is_flagged():
    st = lambda m: {"doc_type": "BANK_STATEMENT", "reading": {"monthly_income": "50000", "months": m}}  # noqa: E731
    assert ip.cross_check([st(3)]) == ["Bank statement covers 3 months, 6 are required"] and ip.cross_check([st(6)]) == ip.cross_check([st(3), st(3)]) == []


def test_a_pension_order_gives_the_monthly_pension_as_income():
    r = ip.summarise("PENSION_ORDER", {"pensioner_name": "Arun Sanil", "ppo_number": "PPO-1", "monthly_pension": "27000"}, "Arun Sanil")
    assert (r["monthly_income"], r["name_matches"], r["problems"]) == ("27000", True, [])
    assert ip.document_income([{"doc_type": "PENSION_ORDER", "reading": r}]) == (27000, "Pension proof")


def test_address_from_id_proof():
    from app.routers.applications import parse_address
    assert parse_address("67, 1st Cross Road, Bengaluru, Karnataka 560005") == {
        "address_line": "67, 1st Cross Road", "city": "Bengaluru", "state": "Karnataka", "pincode": "560005"}
    assert parse_address("Near the bus stand 575001") == {"pincode": "575001"}  # nothing guessed that is not clearly there
    assert parse_address(None) == {}
