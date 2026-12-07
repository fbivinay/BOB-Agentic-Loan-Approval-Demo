"""Phase 14: the demo-data reset clears the workflow and keeps staff, rules and policy history, and the append-only guards are back on
afterwards. (Named to run after the other flow tests: it clears the shared test database's workflow tables.)"""

import pytest

import reset_demo
from test_disbursement_flow import ALL, sanctioned
from test_applications_api import PNG, new_app, upload  # noqa: F401
from test_assessment_flow import aw, verified_etb  # noqa: F401  (fixtures)
from test_documents_flow import run_all, world  # noqa: F401  (fixtures)
from test_enquiries_api import api, create, env  # noqa: F401  (fixtures)
from test_review_flow import ver
from test_sanction_flow import sw  # noqa: F401  (fixture)


def test_reset_clears_the_workflow_keeps_rules_and_staff_and_restores_the_guards(api, sw):  # noqa: F811
    aid = sanctioned(api, sw)
    lo = api.as_("LOAN_OFFICER")
    lo.post(f"/applications/{aid}/disbursement/acceptance", json={"expected_version": ver(api, aid)})
    lo.post(f"/applications/{aid}/disbursement/checklist", json={"expected_version": ver(api, aid), "items": ALL})
    assert api.as_("ASSISTANT_MANAGER").post(f"/applications/{aid}/disbursement/release", json={"expected_version": ver(api, aid), "confirm": True}).status_code == 201
    adm = sw["admin"]
    kept = {t: adm.execute(f"SELECT count(*) AS n FROM {t}").fetchone()["n"] for t in ("staff_profiles", "role_permissions", "policy_rule_sets", "policy_activation_log")}
    policy_audit = adm.execute("SELECT count(*) AS n FROM audit_events WHERE event_type = 'POLICY_ACTIVATED'").fetchone()["n"]
    before = reset_demo.reset_database(adm)
    assert before["applications"] >= 1 and before["decisions"] >= 1 and before["disbursements"] >= 1
    after = reset_demo.counts(adm)
    assert all(v == 0 for v in after.values()), after
    assert kept == {t: adm.execute(f"SELECT count(*) AS n FROM {t}").fetchone()["n"] for t in kept}
    assert adm.execute("SELECT count(*) AS n FROM audit_events WHERE event_type = 'POLICY_ACTIVATED'").fetchone()["n"] == policy_audit
    reset = adm.execute("SELECT reason, before_state FROM audit_events WHERE event_type = 'DEMO_RESET'").fetchone()
    assert reset["reason"].startswith("Demo data reset") and reset["before_state"]["applications"] >= 1
    # the guards are back on: the audit trail is append-only again
    with pytest.raises(Exception):
        adm.execute("DELETE FROM audit_events WHERE event_type = 'DEMO_RESET'")
    # and numbering starts again
    aid2 = new_app(api, customer_id="BOB-C0027")
    assert adm.execute("SELECT reference FROM applications WHERE id = %s", (aid2,)).fetchone()["reference"].endswith("-000001")


def test_backdating_moves_each_case_into_the_past_keeping_its_order(api, sw):  # noqa: F811
    from datetime import datetime, timedelta, timezone

    import backdate_demo

    aid = sanctioned(api, sw)
    adm = sw["admin"]
    now = datetime.now(timezone.utc)
    order = lambda: [r["occurred_at"] for r in adm.execute("SELECT occurred_at FROM audit_events WHERE application_id = %s ORDER BY id", (aid,)).fetchall()]  # noqa: E731
    before = order()
    n_apps, _ = backdate_demo.backdate_database(adm, days=20, seed=1, now=now)
    assert n_apps >= 1
    after = order()
    assert after == sorted(after) and after[0] < now - timedelta(days=1) and after[-1] < now  # the case is in the past, in the same order
    assert len(after) == len(before)
    a = adm.execute("SELECT created_at, forwarded_at FROM applications WHERE id = %s", (aid,)).fetchone()
    d = adm.execute("SELECT decided_at FROM decisions WHERE application_id = %s", (aid,)).fetchone()
    assert a["created_at"] < a["forwarded_at"] < d["decided_at"] < now
    assert adm.execute("SELECT count(*) AS n FROM audit_events WHERE event_type = 'DEMO_HISTORY_BACKDATED'").fetchone()["n"] >= 1
    with pytest.raises(Exception):  # the guards are back on
        adm.execute("DELETE FROM decisions WHERE application_id = %s", (aid,))


def test_work_on_closed_days_moves_to_the_working_day_before_in_the_same_order(api, env):  # noqa: F811
    from datetime import date

    import backdate_demo as b

    assert [d for d in range(1, 32) if not b.bank_open(date(2026, 12, d))] == [6, 12, 13, 20, 25, 26, 27]
    adm = env["admin"]
    eid = create(api.as_("LOAN_OFFICER"), customer_id="BOB-C0027").json()["id"]
    adm.execute("ALTER TABLE enquiries DISABLE TRIGGER USER")
    adm.execute("UPDATE enquiries SET created_at = '2026-12-13 19:24+05:30', updated_at = '2026-12-13 19:25+05:30' WHERE id = %s", (eid,))  # a Sunday
    adm.execute("ALTER TABLE enquiries ENABLE TRIGGER USER")
    # its trail runs hour by hour from Friday 11 Dec 18:00 over the closed weekend; an owner's action on the Sunday keeps its real time
    adm.execute("INSERT INTO audit_events (actor_type, event_type, entity_type, entity_id, occurred_at) SELECT 'SYSTEM', 'TEST_STEP', 'enquiries', %s, "
                "'2026-12-11 17:00+05:30'::timestamptz + n * interval '1 hour' FROM generate_series(1, 50) n", (eid,))
    adm.execute("INSERT INTO audit_events (actor_type, event_type, entity_type, occurred_at) VALUES ('SYSTEM', 'TEST_OWNER', 'database', '2026-12-13 12:00+05:30')")
    times = lambda: [r["occurred_at"] for r in adm.execute("SELECT occurred_at FROM audit_events WHERE event_type = 'TEST_STEP' ORDER BY id").fetchall()]  # noqa: E731
    before = times()
    assert b.to_working_days(adm, apply=False) and times() == before  # a dry run changes nothing
    from app import kyc

    adm.execute("TRUNCATE kyc_documents, kyc_profile_history, kyc_profiles")
    p = kyc.create(adm, {"customer_id": "BOB-C0027", "pan": "SYNP0213813F", "full_name": "Kavya Sharma", "date_of_birth": date(1991, 2, 9), "city": "Pune",
                         "kyc_status": "VERIFIED", "verified_on": date(2024, 12, 25)}, "ACCOUNT_OPENING", "Account opening KYC")
    b.to_working_days(adm)
    assert kyc.profile(adm, profile_id=p["id"])["verified_on"] == date(2024, 12, 24)  # not on Christmas Day, in the history too
    assert adm.execute("SELECT snapshot->>'verified_on' AS d FROM kyc_profile_history WHERE profile_id = %s", (p["id"],)).fetchone()["d"] == "2024-12-24"
    after = times()
    assert after == sorted(after) and len(set(after)) == 50
    assert {t.astimezone(b.IST).date() for t in after} == {date(2026, 12, 11)} and all(10 <= t.astimezone(b.IST).hour < 19 for t in after)
    e = adm.execute("SELECT created_at, updated_at FROM enquiries WHERE id = %s", (eid,)).fetchone()
    assert e["created_at"] < e["updated_at"] and e["updated_at"].astimezone(b.IST).date() == date(2026, 12, 11)
    owner = adm.execute("SELECT occurred_at FROM audit_events WHERE event_type = 'TEST_OWNER'").fetchone()["occurred_at"]
    assert owner.astimezone(b.IST).date() == date(2026, 12, 13)
    assert b.to_working_days(adm) == {} and times() == after  # nothing left, and a second run moves nothing
    with pytest.raises(Exception):  # the guards are back on
        adm.execute("DELETE FROM audit_events WHERE event_type = 'TEST_STEP'")


def test_reset_puts_kyc_back_to_account_opening(env):  # noqa: F811
    from datetime import date

    from app import kyc

    adm = env["admin"]
    adm.execute("TRUNCATE kyc_documents, kyc_profile_history, kyc_profiles, simulated_credit_profiles")
    p = kyc.create(adm, {"customer_id": "BOB-C0027", "pan": "SYNP0213813F", "full_name": "Kavya Sharma", "date_of_birth": date(1991, 2, 9), "city": "Pune",
                         "kyc_status": "EXPIRED"}, "ACCOUNT_OPENING", "Account opening KYC")
    doc = dict(bucket="kyc-documents", name="a.pdf", mime="application/pdf", sha256="a" * 64)
    kyc.add_document(adm, p["id"], "ADDRESS_PROOF", path="x/1.pdf", source="ACCOUNT_OPENING", is_sample=True, **doc)
    kyc.add_document(adm, p["id"], "ADDRESS_PROOF", path="x/2.pdf", source="KYC_UPDATE", **doc)
    kyc.update(adm, p, {"city": "Mangaluru"}, "KYC_UPDATE", "Customer moved to Mangaluru", None, today=date(2026, 11, 27))
    kyc.create(adm, {"pan": "ABCPM1234Q", "full_name": "Test Person", "date_of_birth": date(1990, 1, 1), "kyc_status": "VERIFIED", "verified_on": date(2026, 11, 27)},
               "LOAN_ONBOARDING", "KYC from a loan")
    reset_demo.reset_database(adm)
    p2 = kyc.profile(adm, customer_id="BOB-C0027")
    assert (p2["version"], p2["city"], p2["kyc_status"], p2["source"]) == (1, "Pune", "EXPIRED", "ACCOUNT_OPENING")
    assert [(d["source"], d["status"]) for d in kyc.documents(adm, p2["id"])] == [("ACCOUNT_OPENING", "CURRENT")]
    assert kyc.profile(adm, pan="ABCPM1234Q") is None
    with pytest.raises(Exception):  # the guards are back on
        adm.execute("DELETE FROM kyc_documents")


def test_clear_bucket_walks_every_folder_and_removes_every_file():
    import httpx

    tree = {"": [{"name": "app1", "id": None}, {"name": "app2", "id": None}, {"name": "top.pdf", "id": "x"}],
            "app1": [{"name": "a.pdf", "id": "1"}, {"name": "b.png", "id": "2"}], "app2": [{"name": "c.pdf", "id": "3"}]}

    class Http:
        def __init__(self):
            self.deleted = []

        def post(self, url, json):
            return httpx.Response(200, json=tree[json["prefix"]], request=httpx.Request("POST", url))

        def request(self, method, url, json):
            self.deleted += json["prefixes"]
            return httpx.Response(200, json=[], request=httpx.Request(method, url))

    class S:
        base, bucket, http = "https://x/storage/v1", "loan-documents", Http()

    assert reset_demo.clear_bucket(S) == 4
    assert sorted(S.http.deleted) == ["app1/a.pdf", "app1/b.png", "app2/c.pdf", "top.pdf"]
