"""The live steps a page ticks while a document is read: recorded in order, private to whoever started them, worded from what was found."""
from app import progress
from app.routers.enquiries import _compared, _found, _matched, upload_steps


def test_steps_are_recorded_and_private():
    s = progress.Steps("tok-12345678", "staff-a", upload_steps("SALARY_SLIP"))
    s.start("read")
    assert [x["state"] for x in progress.read("tok-12345678", "staff-a")] == ["active", "waiting", "waiting", "waiting"]
    s.done("read", "Found: A")
    s.fail("match", "Name differs")
    got = progress.read("tok-12345678", "staff-a")
    assert (got[0]["state"], got[0]["detail"], got[1]["state"]) == ("done", "Found: A", "failed")
    assert progress.read("tok-12345678", "staff-b") is None  # someone else's run
    progress.Steps(None, "staff-a", upload_steps("PAN_CARD")).start("read")  # no token: nothing recorded, nothing fails


def test_details_say_what_was_found():
    slip = {"name": "Anusha Puthran", "period": "2026-09", "issuer": "Orbit Logistics", "monthly_income": "56000", "basis": "net pay", "problems": []}
    assert _found(slip) == "Found: Anusha Puthran · 2026-09 · Orbit Logistics · ₹56,000 a month (net pay)"
    assert _matched(slip) == "Name matches"
    assert _matched({"name": "A", "dob": "1990-01-01", "pan": "X", "problems": []}) == "Name, date of birth and PAN match"
    assert _matched({"name": "Anusa", "problems": ["Name differs"]}) == "Name differs"
    assert _compared("SALARY_SLIP", slip, [{"doc_type": "SALARY_SLIP", "reading": slip}]) == "No bank statement yet to compare with"
    assert _compared("PAN_CARD", {}, []) == "Indicative figures updated"
    assert _found({"not_read": "blurred"}).startswith("Could not be read: blurred")
