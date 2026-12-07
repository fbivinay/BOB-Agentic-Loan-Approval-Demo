"""Phase 11 against real Postgres with the real migrations: acceptance, the pre-disbursement checklist, the release of a
simulated disbursement, and the separate confirmation email. Applications reach SANCTIONED through the real approval and sanction job."""

from datetime import date, timedelta

import pytest

from app import outbox
from app.main import app
from app.policy import finance
from app.routers.enquiries import get_today
from test_applications_api import PNG, new_app, upload  # noqa: F401
from test_assessment_flow import aw, verified_etb  # noqa: F401  (fixtures)
from test_documents_flow import run_all, world  # noqa: F401  (fixtures)
from test_enquiries_api import TODAY, api, env  # noqa: F401  (fixtures)
from test_review_flow import approve, claimed, ver
from test_sanction_flow import sw  # noqa: F401  (fixture)

LO, AM, BM = "LOAN_OFFICER", "ASSISTANT_MANAGER", "BRANCH_MANAGER"
ALL = {"kfs_acknowledged": True, "loan_agreement_executed": True, "repayment_mandate_registered": True, "original_kyc_verified": True}


def sanctioned(api, sw):  # noqa: F811
    aid = claimed(api, sw)
    assert approve(api.as_(AM), aid).status_code == 201
    run_all(sw)
    assert api.get(f"/applications/{aid}/disbursement").json()["application"]["status"] == "SANCTIONED"
    return aid


def ready(api, sw):  # noqa: F811
    aid = sanctioned(api, sw)
    lo = api.as_(LO)
    assert lo.post(f"/applications/{aid}/disbursement/acceptance", json={"expected_version": ver(api, aid)}).status_code == 200
    assert lo.post(f"/applications/{aid}/disbursement/checklist", json={"expected_version": ver(api, aid), "items": ALL}).json()["status"] == "CHECKLIST_COMPLETE"
    return aid


def test_acceptance_checklist_and_a_managers_release_disburse_and_send_a_separate_confirmation(api, sw):  # noqa: F811
    aid = sanctioned(api, sw)
    lo = api.as_(LO)
    v = lo.get(f"/applications/{aid}/disbursement").json()
    assert v["disbursement"] is None and v["actions"] == {"record_acceptance": True, "update_checklist": False, "release": False}
    assert v["kfs_expired"] is False
    preview = v["figures"]
    assert lo.post(f"/applications/{aid}/disbursement/checklist", json={"expected_version": ver(api, aid), "items": ALL}).status_code == 409  # acceptance first
    assert lo.post(f"/applications/{aid}/disbursement/acceptance", json={"expected_version": ver(api, aid)}).status_code == 200
    assert lo.post(f"/applications/{aid}/disbursement/acceptance", json={"expected_version": ver(api, aid)}).status_code == 409  # once
    r = lo.post(f"/applications/{aid}/disbursement/checklist", json={"expected_version": ver(api, aid), "items": {"kfs_acknowledged": True, "original_kyc_verified": True}})
    assert r.json()["status"] == "PENDING"
    r = lo.post(f"/applications/{aid}/disbursement/checklist", json={"expected_version": ver(api, aid), "note": "Mandate registered with the customer's bank",
                                                                     "items": {"loan_agreement_executed": True, "repayment_mandate_registered": True}})
    assert r.json()["status"] == "CHECKLIST_COMPLETE"  # earlier ticks are kept

    am = api.as_(AM)
    assert am.get(f"/applications/{aid}/disbursement").json()["actions"]["release"] is True
    assert am.post(f"/applications/{aid}/disbursement/release", json={"expected_version": ver(api, aid), "confirm": False}).status_code == 422
    r = am.post(f"/applications/{aid}/disbursement/release", json={"expected_version": ver(api, aid), "confirm": True})
    assert r.status_code == 201, r.text
    rel = r.json()
    assert rel["status"] == "DISBURSED" and rel["simulated_reference"].startswith("SIM-") and rel["loan_account_number"].startswith("SIMLN")
    assert rel["first_emi_date"] == finance.add_months(TODAY, 1).isoformat() and rel["net_amount"] == preview["net_to_credit"]
    assert am.post(f"/applications/{aid}/disbursement/release", json={"expected_version": ver(api, aid), "confirm": True}).status_code == 409  # once

    run_all(sw)
    v = lo.get(f"/applications/{aid}/disbursement").json()
    assert v["application"]["status"] == "DISBURSED" and v["disbursement"]["released"]["by"] == "Test ASSISTANT_MANAGER" and not any(v["actions"].values())
    assert v["confirmation_email"]["status"] == "SENT" and v["confirmation_email"]["to_address"] == "delivered@resend.dev"
    payload, _ = sw["resend"].sent[-1]
    assert payload["subject"].startswith("Your personal loan is disbursed") and len(payload["attachments"]) == 4  # the sanction pack again, for the customer's records
    body = payload["text"]
    assert rel["loan_account_number"] in body and f"{finance.add_months(TODAY, 1):%d %b %Y}" in body and "Cooling-off" in body
    applicant = sw["admin"].execute("SELECT a.pan, a.mobile FROM applicants a JOIN applications ap ON ap.applicant_id = a.id WHERE ap.id = %s", (aid,)).fetchone()
    assert applicant["pan"] not in body + payload["html"] and applicant["mobile"] not in body + payload["html"]
    assert len(sw["resend"].sent) == 2  # the approval email, then the separate confirmation
    ev = sw["admin"].execute("SELECT actor_type, actor_role, reason FROM audit_events WHERE application_id = %s AND event_type = 'STATUS_TRANSITION' ORDER BY id DESC LIMIT 1",
                             (aid,)).fetchone()
    assert (ev["actor_type"], ev["actor_role"]) == ("STAFF", AM) and ev["reason"].startswith("Disbursement SIM-")
    row = sw["admin"].execute("SELECT is_simulated, terms_id FROM disbursements WHERE application_id = %s", (aid,)).fetchone()
    assert row["is_simulated"] is True and row["terms_id"] is not None


def test_one_person_may_record_complete_and_release_after_the_approval(api, sw):  # noqa: F811
    """Migration 0021 (owner request): four-eyes sits on the approval; after it, the same person may do all three steps."""
    aid = ready(api, sw)
    lo = api.as_(LO)
    assert lo.get(f"/applications/{aid}/disbursement").json()["actions"]["release"] is True
    r = lo.post(f"/applications/{aid}/disbursement/release", json={"expected_version": ver(api, aid), "confirm": True})
    assert r.status_code == 201 and r.json()["status"] == "DISBURSED"


def test_after_the_kfs_validity_acceptance_needs_a_recorded_reason(api, sw):  # noqa: F811
    aid = sanctioned(api, sw)
    app.dependency_overrides[get_today] = lambda: date.today() + timedelta(days=10)  # the KFS carries the real date it was made
    lo = api.as_(LO)
    v = lo.get(f"/applications/{aid}/disbursement").json()
    assert v["kfs_expired"] is True
    assert "valid until" in lo.post(f"/applications/{aid}/disbursement/acceptance", json={"expected_version": ver(api, aid)}).json()["detail"]
    r = lo.post(f"/applications/{aid}/disbursement/acceptance", json={"expected_version": ver(api, aid),
                                                                      "late_reason": "Terms re-confirmed with the customer in writing; rate and charges unchanged"})
    assert r.status_code == 200 and r.json()["late"] is True
    assert lo.get(f"/applications/{aid}/disbursement").json()["disbursement"]["acceptance"]["late_reason"].startswith("Terms re-confirmed")


def test_unticking_an_item_reopens_the_checklist_and_blocks_release(api, sw):  # noqa: F811
    aid = ready(api, sw)
    lo = api.as_(LO)
    r = lo.post(f"/applications/{aid}/disbursement/checklist", json={"expected_version": ver(api, aid), "items": {"repayment_mandate_registered": False}})
    assert r.json()["status"] == "PENDING"
    assert sw["admin"].execute("SELECT checklist_completed_by FROM disbursements WHERE application_id = %s", (aid,)).fetchone()["checklist_completed_by"] is None
    assert api.as_(AM).post(f"/applications/{aid}/disbursement/release", json={"expected_version": ver(api, aid), "confirm": True}).status_code == 409


def test_disbursement_steps_need_a_sanctioned_application(api, sw):  # noqa: F811
    aid = claimed(api, sw)
    lo = api.as_(LO)
    assert lo.post(f"/applications/{aid}/disbursement/acceptance", json={"expected_version": ver(api, aid)}).status_code == 409
    assert lo.get(f"/applications/{aid}/disbursement").json()["figures"] is None


def test_a_failed_confirmation_email_never_undoes_the_disbursement(api, sw):  # noqa: F811
    aid = ready(api, sw)
    sw["resend"].fail = [outbox.ResendError(422, "validation_error")]
    assert api.as_(AM).post(f"/applications/{aid}/disbursement/release", json={"expected_version": ver(api, aid), "confirm": True}).status_code == 201
    run_all(sw)
    v = api.get(f"/applications/{aid}/disbursement").json()
    assert v["application"]["status"] == "DISBURSED" and v["confirmation_email"]["status"] == "FAILED"


def test_everyone_who_worked_on_the_checklist_stays_on_record(api, sw):  # noqa: F811
    adm, am_id = sw["admin"], sw["env"][AM].user_id
    aid = sanctioned(api, sw)
    assert api.as_(LO).post(f"/applications/{aid}/disbursement/acceptance", json={"expected_version": ver(api, aid)}).status_code == 200
    api.as_(AM).post(f"/applications/{aid}/disbursement/checklist", json={"expected_version": ver(api, aid), "items": ALL})
    r = api.as_(LO).post(f"/applications/{aid}/disbursement/checklist", json={"expected_version": ver(api, aid), "items": ALL, "note": "re-saved"})
    assert r.json()["status"] == "CHECKLIST_COMPLETE"
    adm.execute("UPDATE disbursements SET checklist_contributors = '{}' WHERE application_id = %s", (aid,))  # try to erase the record
    row = adm.execute("SELECT checklist_completed_by, checklist_contributors FROM disbursements WHERE application_id = %s", (aid,)).fetchone()
    assert row["checklist_completed_by"] == am_id and am_id in row["checklist_contributors"]  # a re-save takes over nothing; names cannot be removed
