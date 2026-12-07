"""The enquiry API against a real Postgres with the real migrations. Auth and the BigQuery lookup are replaced by fakes; the database is real."""

import json
import uuid
from datetime import date
from decimal import Decimal
from unittest import mock

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

import app.routers.enquiries as enq
from app import jobs
from app.auth import Staff, current_staff
from app.db import get_conn
from app.lakehouse import get_lakehouse
from app.main import app
from app.policy import ruleset
from app.storage import get_storage

TODAY = date(2026, 11, 26)
ETB_SALARIED = {
    "customer_id": "BOB-C0027", "full_name": "Kavya Sharma", "date_of_birth": date(1991, 2, 9), "gender": "F", "mobile": "9845012376", "email": "kavya.sharma0027@example.invalid",
    "pan": "SYNP0213813F", "address_line": "14, Paud Road", "city": "Pune", "state": "Maharashtra", "pincode": "411038", "residency_status": "RESIDENT", "is_staff": False, "bank_relationship": "ETB",
    "customer_since": date(2016, 7, 1), "home_branch_id": "BRN-010", "home_branch_name": "Pune Kothrud", "home_branch_tier": "METRO", "kyc_status": "VERIFIED",
    "kyc_last_verified_on": date(2025, 9, 3), "employment_type": "SALARIED_PRIVATE", "employer_name": "Maple IT Services Pvt Ltd", "employer_category": "PRIVATE_LTD",
    "designation": "Analyst", "employment_start_date": date(2019, 4, 1), "current_job_tenure_months": 91, "declared_net_income": Decimal("62000.00"),
    "has_bob_salary_account": True, "bob_account_age_months": 112, "avg_balance_6m": Decimal("84500.00"), "avg_salary_credit_6m": Decimal("62000.00"),
    "salary_credit_months_6m": 6, "salary_regularity": 0.0, "avg_business_receipts_6m": Decimal("0"), "business_receipt_months_6m": 0,
    "income_credit_vs_declared_pct": 100.0, "bob_emi_total": Decimal("5400.00"), "bob_active_loans": 1, "returned_debits_6m": 0,
}
ETB_SELF = ETB_SALARIED | {"customer_id": "BOB-C0118", "full_name": "Suresh Patel", "mobile": "9712345680", "pan": "SYNP0934442Q", "kyc_status": "EXPIRED",
                           "employment_type": "SELF_EMPLOYED_BUSINESS", "has_bob_salary_account": False, "avg_salary_credit_6m": Decimal("0"), "salary_credit_months_6m": 0,
                           "avg_business_receipts_6m": Decimal("71000.00"), "business_receipt_months_6m": 6, "bob_emi_total": Decimal("0"), "declared_net_income": Decimal("70000.00")}
NTB = {"full_name": "Rahul Menon", "date_of_birth": "1994-08-21", "gender": "M", "mobile": "9567012345", "email": "rahul.menon@example.invalid", "pan": "ABCPM1234Q",
       "employment_type": "SALARIED_PRIVATE"}


class FakeLakehouse:
    customers = {c["customer_id"]: c for c in (ETB_SALARIED, ETB_SELF)}

    def search(self, q):
        from app.lakehouse import classify

        kind, v = classify(q)
        return [c for c in self.customers.values() if (kind == "name" and v.lower() in c["full_name"].lower()) or c.get(kind) == v]

    def customer(self, cid):
        return self.customers.get(cid)


@pytest.fixture(scope="module")
def env(db_url):
    admin = psycopg.connect(db_url, autocommit=True, row_factory=dict_row)
    people = {}
    for role in ("LOAN_OFFICER", "ASSISTANT_MANAGER", "BRANCH_MANAGER"):
        uid = uuid.uuid4()
        admin.execute("INSERT INTO auth.users (id, email) VALUES (%s, %s)", (uid, f"{uid}@example.invalid"))
        admin.execute("INSERT INTO staff_profiles (user_id, full_name, email, role) VALUES (%s, %s, %s, %s)", (uid, f"Test {role}", f"{uid}@example.invalid", role))
        perms = [r["permission"] for r in admin.execute("SELECT permission FROM role_permissions WHERE role = %s", (role,)).fetchall()]
        people[role] = Staff(uid, f"Test {role}", f"{uid}@example.invalid", role, frozenset(perms))
    rs = ruleset.load()
    if not admin.execute("SELECT 1 FROM policy_rule_sets WHERE scheme = %s AND status = 'ACTIVE'", (rs.scheme,)).fetchone():
        rid = admin.execute("INSERT INTO policy_rule_sets (scheme, version, content, content_sha256) VALUES (%s, %s, %s, %s) RETURNING id",
                            (rs.scheme, rs.version, json.dumps(rs.content), rs.sha256)).fetchone()["id"]
        admin.execute("UPDATE policy_rule_sets SET status = 'ACTIVE', approved_by = %s, activation_reason = 'test fixture activation', test_result = '{\"passed\": true}' WHERE id = %s",
                      (people["BRANCH_MANAGER"].user_id, rid))
    yield {"url": db_url, "admin": admin, **people}
    admin.close()


@pytest.fixture
def api(env):
    who = {"staff": env["LOAN_OFFICER"]}

    def conn():
        c = psycopg.connect(env["url"], row_factory=dict_row, autocommit=True)  # same mode as app.db.connect
        try:
            yield c
        finally:
            c.close()

    # safe defaults: nothing in these tests may reach live storage, BigQuery or Gemini; tests that need them install fakes
    no_jobs = jobs.Deps(connect=None, storage=None, store=None, gemini=None, model="none", gemini_cap=0, kick=False)
    app.dependency_overrides.update({get_conn: conn, current_staff: lambda: who["staff"], get_lakehouse: FakeLakehouse, enq.get_today: lambda: TODAY,
                                     jobs.get_job_deps: lambda: no_jobs})
    client = TestClient(app)

    def as_(role):
        who["staff"] = env[role]
        return client

    client.as_ = as_
    yield client
    app.dependency_overrides.clear()


@pytest.fixture
def files(api):
    """Somewhere for uploads to go."""
    app.dependency_overrides[get_storage] = lambda: mock.Mock()


def create(api, **body):
    base = {"declared_credit_history": "ESTABLISHED", "requested_amount": "400000", "requested_tenure_months": 36}
    return api.post("/enquiries", json=base | body)


def id_proof(c, e):
    """Uploads the PAN card, masked Aadhaar and bank statement to the enquiry, which conversion needs. Returns the enquiry."""
    for doc_type in ("PAN_CARD", "AADHAAR_MASKED", "BANK_STATEMENT"):
        r = c.put(f"/enquiries/{e['id']}/documents", params={"doc_type": doc_type, "file_name": f"{doc_type}.pdf"},
                  content=b"%PDF-1.4\n" + doc_type.encode() + b"\n%%EOF\n", headers={"Content-Type": "application/pdf"})
        assert r.status_code in (200, 201), r.text
        e = r.json()
    return e


def counts(env) -> dict:
    return {t: env["admin"].execute(f"SELECT count(*) AS n FROM {t}").fetchone()["n"] for t in ("agent_runs", "jobs", "decisions", "documents", "discrepancies", "applications")}


# ---------------------------------------------------------------- lookup
def test_customer_search_is_for_staff_who_take_enquiries(api):
    r = api.as_("LOAN_OFFICER").get("/customers/search", params={"q": "BOB-C0027"})
    assert r.status_code == 200 and [x["customer_id"] for x in r.json()["results"]] == ["BOB-C0027"]
    assert api.get("/customers/search", params={"q": "9845012376"}).json()["results"][0]["customer_id"] == "BOB-C0027"
    assert api.get("/customers/search", params={"q": "!!!"}).status_code == 422
    assert api.as_("ASSISTANT_MANAGER").get("/customers/search", params={"q": "BOB-C0027"}).status_code == 200  # migration 0015


# ---------------------------------------------------------------- create
def test_existing_customer_enquiry_is_prefilled_from_bank_records(api, env):
    before = counts(env)
    r = create(api.as_("LOAN_OFFICER"), customer_id="BOB-C0027", income_credited_here=True, documents_available=["PAN_CARD"])
    assert r.status_code == 201, r.text
    e = r.json()
    assert e["status"] == "DRAFT" and e["reference"].startswith("ENQ-") and e["version"] == 1
    assert e["applicant"] == {"customer_id": "BOB-C0027", "relationship": "ETB", "full_name": "Kavya Sharma", "mobile": "9845012376", "employment_type": "SALARIED_PRIVATE"}
    ind = e["indicative"]
    assert "not a loan offer" in ind["disclaimer"].lower() and ind["rate_range_percent"] == ["10.50", "13.00"] and ind["existing_emis"] == "5400"
    assert e["documents"]["waived"] == [] and {d["code"] for d in e["documents"]["missing"]} == {"ADDRESS_PROOF", "BANK_STATEMENT_6M"}
    assert counts(env) == before  # a draft starts nothing: no application, agent run, job, decision or document
    a = env["admin"].execute("SELECT * FROM audit_events WHERE event_type = 'ENQUIRY_INSERT' AND entity_id = %s", (e["id"],)).fetchone()
    assert (a["actor_type"], str(a["actor_id"]), a["actor_role"]) == ("STAFF", str(env["LOAN_OFFICER"].user_id), "LOAN_OFFICER")


def test_self_employed_customer_with_expired_kyc_must_bring_identity_and_business_proof(api):
    e = create(api.as_("LOAN_OFFICER"), customer_id="BOB-C0118", income_credited_here=True).json()
    req = {d["code"] for d in e["documents"]["required"]}
    assert {"PAN_CARD", "ADDRESS_PROOF", "BANK_STATEMENT_6M", "ITR_2Y", "BUSINESS_PROOF"} <= req and "SALARY_SLIPS_3M" not in req
    assert [d["code"] for d in e["documents"]["optional"]] == ["PENSION_PROOF"]


def test_a_self_employed_enquiry_converts_only_with_the_itr_and_a_pension_order_is_accepted(api, files):
    lo = api.as_("LOAN_OFFICER")
    e = id_proof(lo, create(lo, customer_id="BOB-C0118").json())
    go = lambda: lo.post(f"/enquiries/{e['id']}/convert", json={"expected_version": e["version"], "confirm": True})  # noqa: E731
    assert e["missing_id"] == ["Income tax return"] and go().status_code == 409
    for n, kind in enumerate(("PENSION_ORDER", "ITR")):
        r = lo.put(f"/enquiries/{e['id']}/documents", params={"doc_type": kind, "file_name": "a.pdf"}, content=b"%PDF-1.4 " + bytes([65 + n]) * 60, headers={"Content-Type": "application/pdf"})
        assert r.status_code == 201, r.text
        e = r.json()
    assert e["missing_id"] == [] and go().status_code == 201


def test_an_income_mismatch_uses_the_lower_income_and_blocks_conversion_until_passed(api, env, files):
    lo = api.as_("LOAN_OFFICER")
    e = id_proof(lo, create(lo, customer_id="BOB-C0027").json())
    r = lo.put(f"/enquiries/{e['id']}/documents", params={"doc_type": "SALARY_SLIP", "file_name": "s.pdf"}, content=b"%PDF-1.4 slip %%EOF", headers={"Content-Type": "application/pdf"})
    for kind, reading in (("SALARY_SLIP", {"monthly_income": "54000"}), ("BANK_STATEMENT", {"monthly_income": "39859", "months": 6})):
        env["admin"].execute("UPDATE enquiry_documents SET reading = %s::jsonb WHERE enquiry_id = %s AND doc_type = %s", (json.dumps(reading), e["id"], kind))
    e = lo.patch(f"/enquiries/{e['id']}", json={"expected_version": r.json()["version"], "requested_amount": "200000"}).json()
    assert e["indicative"]["income_used"] == "39859" and any("lower income" in n for n in e["indicative"]["notes"])
    go = lambda: lo.post(f"/enquiries/{e['id']}/convert", json={"expected_version": e["version"], "confirm": True})  # noqa: E731
    r = go()
    assert r.status_code == 409 and "Verify and pass" in r.json()["detail"]
    r = lo.post(f"/enquiries/{e['id']}/problems/pass", json={"text": e["problem_items"][0]["text"], "note": "Arrears explained by the employer's letter."})
    assert r.status_code == 200, r.text
    e = r.json()
    assert e["indicative"]["income_used"] == "54000" and e["problem_items"] == [] and not any("lower income" in n for n in e["indicative"]["notes"])
    e = lo.patch(f"/enquiries/{e['id']}", json={"expected_version": e["version"], "requested_amount": "130000"}).json()
    r = go()
    assert r.status_code == 201
    aid = r.json()["application_id"]
    a = lo.get(f"/applications/{aid}").json()
    assert a["risk"]["word"] in ("Moderate", "Risky") and Decimal(a["terms"][0]["emi"]) > 0
    assert lo.post(f"/applications/{aid}/intake/autofill").json() == {"filled": []}  # nothing missing
    assert lo.post(f"/applications/{aid}/intake/complete", json={"expected_version": a["version"]}).status_code == 200
    steps = lo.get(f"/applications/{aid}/audit-trail").json()["steps"]
    assert [s["title"] for s in steps] == ["Enquiry started", "Documents uploaded, read by AI", "Loan request changed", "Problem verified and passed", "Loan request changed",
                                           "Converted to application", "Intake completed"]
    assert all(s["by"] for s in steps) and "Salary slip" in steps[1]["note"] and "now ₹1,30,000" in steps[4]["note"] and "₹1,30,000" not in steps[0]["note"]


def test_a_name_date_of_birth_or_pan_problem_blocks_conversion_until_passed(api, env, files):
    lo = api.as_("LOAN_OFFICER")
    e = id_proof(lo, create(lo, customer_id="BOB-C0027").json())
    env["admin"].execute("UPDATE enquiry_documents SET reading = %s::jsonb WHERE enquiry_id = %s AND doc_type = 'PAN_CARD'",
                         (json.dumps({"kind": "PAN card", "problems": ["PAN on the document is SYNP0000001A, the customer's is SYNP0213813F"]}), e["id"]))
    go = lambda: lo.post(f"/enquiries/{e['id']}/convert", json={"expected_version": e["version"], "confirm": True})  # noqa: E731
    r = go()
    assert r.status_code == 409 and "PAN on the document" in r.json()["detail"]
    doc = lo.get(f"/enquiries/{e['id']}").json()["problem_items"][0]["doc_id"]
    r = lo.post(f"/enquiries/{e['id']}/problems/pass", json={"doc_id": doc, "note": "Checked against the original card."})
    assert r.status_code == 200 and r.json()["problem_items"] == [] and go().status_code == 201


def test_a_removed_document_stays_on_record_but_counts_nowhere(api, env, files):
    lo = api.as_("LOAN_OFFICER")
    e = id_proof(lo, create(lo, customer_id="BOB-C0027").json())
    put = lambda name: lo.put(f"/enquiries/{e['id']}/documents", params={"doc_type": "PAN_CARD", "file_name": "p.pdf"}, content=b"%PDF-1.4 " + name + b" %%EOF", headers={"Content-Type": "application/pdf"})  # noqa: E731
    lo.put(f"/enquiries/{e['id']}/documents", params={"doc_type": "PAN_CARD", "file_name": "again.pdf"}, content=b"%PDF-1.4\nPAN_CARD\n%%EOF\n", headers={"Content-Type": "application/pdf"})  # the same file twice
    env["admin"].execute("UPDATE enquiry_documents SET reading = %s::jsonb WHERE enquiry_id = %s AND doc_type = 'PAN_CARD'",
                         (json.dumps({"kind": "PAN card", "problems": ["PAN on the document is wrong"]}), e["id"]))
    e = lo.get(f"/enquiries/{e['id']}").json()
    bad = e["problem_items"][0]["doc_id"]
    r = lo.post(f"/enquiries/{e['id']}/documents/{bad}/remove")
    assert r.status_code == 200, r.text
    e = r.json()
    assert e["problem_items"] == [] and e["missing_id"] == ["PAN card"] and "PAN_CARD" in {d["code"] for d in e["documents"]["missing"]}
    assert lo.post(f"/enquiries/{e['id']}/documents/{bad}/remove").status_code == 404
    kept = env["admin"].execute("SELECT reading -> 'removed' ->> 'by' AS by FROM enquiry_documents WHERE enquiry_id = %s AND doc_type = 'PAN_CARD'", (e["id"],)).fetchall()
    assert [k["by"] for k in kept] == [str(env["LOAN_OFFICER"].user_id)] * 2
    e = put(b"correct").json()
    r = lo.post(f"/enquiries/{e['id']}/convert", json={"expected_version": e["version"], "confirm": True})
    assert r.status_code == 201, r.text
    n = env["admin"].execute("SELECT count(*) AS n FROM documents WHERE application_id = %s AND doc_type = 'PAN_CARD'", (r.json()["application_id"],)).fetchone()["n"]
    assert n == 1  # only the correct copy is carried over
    assert lo.post(f"/enquiries/{e['id']}/documents/{e['income_documents'][0]['id']}/remove").status_code == 409  # converted


def test_new_to_bank_enquiry_registers_the_person_and_carries_the_premium(api, env):
    r = create(api.as_("LOAN_OFFICER"), applicant=NTB, declared_credit_history="NONE", other_lender_emi="0")
    assert r.status_code == 201, r.text
    e = r.json()
    assert e["applicant"]["relationship"] == "NTB" and e["applicant"]["customer_id"] is None
    assert e["indicative"]["rate_range_percent"] == ["11.50", "14.00"]  # an existing customer's 10.50 to 13.00, plus the new-to-bank premium
    assert {"PAN_CARD", "ADDRESS_PROOF"} <= {d["code"] for d in e["documents"]["required"]} and e["documents"]["waived"] == []


@pytest.mark.parametrize("body,code", [
    ({"customer_id": "BOB-C0027", "applicant": NTB}, 422),
    ({}, 422),
    ({"customer_id": "BOB-C9999"}, 404),
    ({"customer_id": "CUST-0001"}, 422),
    ({"applicant": NTB | {"pan": "ABCD1234F"}}, 422),        # not in the PAN format (real PANs are accepted, 0018)
    ({"applicant": NTB | {"mobile": "12345"}}, 422),
    ({"applicant": NTB | {"date_of_birth": "2030-01-01"}}, 422),
    ({"customer_id": "BOB-C0027", "income_credited_here": True, "declared_net_income": "-5"}, 422),
    ({"customer_id": "BOB-C0027", "declared_net_income": "62000"}, 422),
    ({"customer_id": "BOB-C0027", "documents_available": ["MADE_UP"]}, 422),
    ({"customer_id": "BOB-C0027", "requested_amount": "0"}, 422),
    ({"customer_id": "BOB-C0027", "requested_tenure_months": 0}, 422),
])
def test_bad_input_is_rejected(api, body, code):
    assert create(api.as_("LOAN_OFFICER"), **body).status_code == code


@pytest.mark.parametrize("role", ["ASSISTANT_MANAGER", "BRANCH_MANAGER"])
def test_managers_can_also_create_and_convert_enquiries(api, files, role):
    """Migration 0015: every role can take a customer from enquiry to application."""
    c = api.as_(role)
    e = create(c, customer_id="BOB-C0027")
    assert e.status_code == 201
    e = id_proof(c, e.json())
    assert c.get(f"/enquiries/{e['id']}").status_code == 200 and c.get("/enquiries").status_code == 200
    assert c.post(f"/enquiries/{e['id']}/convert", json={"expected_version": e["version"], "confirm": True}).status_code == 201


# ---------------------------------------------------------------- resume, update, search
def test_draft_is_saved_found_again_and_updated_with_version_checks(api):
    e = create(api.as_("LOAN_OFFICER"), customer_id="BOB-C0027").json()
    found = api.get("/enquiries", params={"q": e["reference"]}).json()["enquiries"]
    assert [x["id"] for x in found] == [e["id"]]
    assert e["id"] in [x["id"] for x in api.get("/enquiries", params={"q": "9845012376", "status": "DRAFT"}).json()["enquiries"]]
    # exact totals per status for the same search, whatever the status filter (figures never say "50+")
    assert api.get("/enquiries", params={"status": "CLOSED"}).json()["counts"].get("DRAFT", 0) >= 1
    u = api.patch(f"/enquiries/{e['id']}", json={"expected_version": 1, "requested_amount": "250000", "documents_available": ["PAN_CARD", "SALARY_SLIPS_3M", "BANK_STATEMENT_6M"]})
    assert u.status_code == 200 and u.json()["version"] == 2 and u.json()["requested_amount"] == "250000.00"
    assert {d["code"] for d in u.json()["documents"]["missing"]} == {"ADDRESS_PROOF"}
    assert api.patch(f"/enquiries/{e['id']}", json={"expected_version": 1, "requested_amount": "999999"}).status_code == 409  # stale screen


# ---------------------------------------------------------------- convert and close
def test_conversion_needs_the_id_proof_is_explicit_atomic_and_starts_only_intake(api, env, files):
    e = create(api.as_("LOAN_OFFICER"), customer_id="BOB-C0027", income_credited_here=True).json()
    assert api.post(f"/enquiries/{e['id']}/convert", json={"expected_version": 1, "confirm": False}).status_code == 422
    assert api.post(f"/enquiries/{e['id']}/convert", json={"expected_version": 0, "confirm": True}).status_code == 409
    r = api.post(f"/enquiries/{e['id']}/convert", json={"expected_version": 1, "confirm": True})
    assert r.status_code == 409 and "PAN card" in r.json()["detail"]
    e = id_proof(api, e)
    before = counts(env)
    r = api.post(f"/enquiries/{e['id']}/convert", json={"expected_version": e["version"], "confirm": True})
    assert r.status_code == 201, r.text
    app_ = r.json()
    assert app_["status"] == "INTAKE" and app_["reference"].startswith("APP-")
    after = counts(env)
    assert after["applications"] == before["applications"] + 1 and after["documents"] == before["documents"] + 3  # the ID proof and the statement are carried over
    assert {k: after[k] for k in ("agent_runs", "decisions", "discrepancies")} == {k: before[k] for k in ("agent_runs", "decisions", "discrepancies")}
    terms = env["admin"].execute("SELECT kind, amount, rate_bp, tenure_months FROM application_terms WHERE application_id = %s", (app_["application_id"],)).fetchall()
    assert terms == [{"kind": "REQUESTED", "amount": Decimal("400000.00"), "rate_bp": 1300, "tenure_months": 36}]
    got = api.get(f"/enquiries/{e['id']}").json()
    assert got["status"] == "CONVERTED" and got["converted_application_id"] == app_["application_id"]
    assert api.post(f"/enquiries/{e['id']}/convert", json={"expected_version": 2, "confirm": True}).status_code == 409
    assert api.patch(f"/enquiries/{e['id']}", json={"expected_version": 2, "requested_amount": "1000"}).status_code == 409
    ins = env["admin"].execute("SELECT actor_type, actor_role FROM audit_events WHERE event_type = 'APPLICATION_INSERT' AND entity_id = %s", (app_["application_id"],)).fetchone()
    assert ins == {"actor_type": "STAFF", "actor_role": "LOAN_OFFICER"}


def test_closing_needs_a_reason_and_a_closed_enquiry_cannot_be_converted(api):
    e = create(api.as_("LOAN_OFFICER"), customer_id="BOB-C0027").json()
    assert api.post(f"/enquiries/{e['id']}/close", json={"expected_version": 1, "reason": "no"}).status_code == 422
    c = api.post(f"/enquiries/{e['id']}/close", json={"expected_version": 1, "reason": "Customer decided not to borrow now"})
    assert c.status_code == 200 and c.json()["status"] == "CLOSED" and c.json()["indicative"]["closed_reason"]
    assert api.post(f"/enquiries/{e['id']}/convert", json={"expected_version": 2, "confirm": True}).status_code == 409


def test_without_an_active_rule_set_no_indicative_figures_are_given(api, monkeypatch):
    monkeypatch.setattr(enq, "SCHEME", "scheme_that_was_never_activated")
    r = create(api.as_("LOAN_OFFICER"), customer_id="BOB-C0027")
    assert r.status_code == 503 and "activate" in r.json()["detail"]


def test_the_production_connection_commits_writes_made_after_a_read(env, monkeypatch):
    """Regression: with a non-autocommit connection a read-then-write request lost its write. Uses the real app.db.connect()."""
    import app.db as db

    monkeypatch.setattr(db.settings, "supabase_db_url", env["url"])
    c = db.connect()
    c.execute("SELECT 1")  # a read first, as every endpoint does
    lo = env["LOAN_OFFICER"]
    with db.staff_tx(c, lo.user_id, lo.role):
        aid = c.execute("INSERT INTO applicants (bank_relationship, full_name, date_of_birth, mobile) VALUES ('NTB', 'Commit Check', '1990-01-01', '9876500001') RETURNING id").fetchone()["id"]
    c.close()
    assert env["admin"].execute("SELECT count(*) AS n FROM applicants WHERE id = %s", (aid,)).fetchone()["n"] == 1


def test_a_new_or_changed_draft_never_alters_an_in_flight_application_or_the_shared_applicant(api, env, files):
    lo = api.as_("LOAN_OFFICER")
    first = create(lo, customer_id="BOB-C0027", income_credited_here=True, declared_net_income="62000").json()
    first = id_proof(lo, first)
    conv = lo.post(f"/enquiries/{first['id']}/convert", json={"expected_version": first["version"], "confirm": True}).json()
    q = "SELECT declared_monthly_net, existing_monthly_emi, declared_credit_history FROM applications WHERE id = %s"
    frozen = env["admin"].execute(q, (conv["application_id"],)).fetchone()
    assert frozen == {"declared_monthly_net": Decimal("62000.00"), "existing_monthly_emi": Decimal("0.00"), "declared_credit_history": "UNKNOWN"}  # EMIs and history come from the credit check
    applicant_before = env["admin"].execute("SELECT * FROM applicants WHERE customer_id = 'BOB-C0027'").fetchone()
    # a second draft for the same customer with different figures, then an edit
    second = create(lo, customer_id="BOB-C0027", income_credited_here=True, declared_net_income="90000").json()
    lo.patch(f"/enquiries/{second['id']}", json={"expected_version": 1, "declared_net_income": "120000"})
    assert env["admin"].execute(q, (conv["application_id"],)).fetchone() == frozen
    assert env["admin"].execute("SELECT * FROM applicants WHERE customer_id = 'BOB-C0027'").fetchone() == applicant_before
    with pytest.raises(psycopg.Error, match="frozen"):
        env["admin"].execute("UPDATE applications SET declared_monthly_net = 1 WHERE id = %s", (conv["application_id"],))


def test_applicant_records_are_audited(api, env):
    e = create(api.as_("LOAN_OFFICER"), applicant=NTB | {"mobile": "9567099999"}).json()
    aid = env["admin"].execute("SELECT applicant_id FROM enquiries WHERE id = %s", (e["id"],)).fetchone()["applicant_id"]
    row = env["admin"].execute("SELECT actor_type, actor_role FROM audit_events WHERE event_type = 'APPLICANT_INSERT' AND entity_id = %s", (str(aid),)).fetchone()
    assert row == {"actor_type": "STAFF", "actor_role": "LOAN_OFFICER"}
