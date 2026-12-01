from datetime import datetime, timezone

from app.routers.enquiries import in_period

T1, T2 = datetime(2026, 11, 1, tzinfo=timezone.utc), datetime(2026, 12, 1, tzinfo=timezone.utc)


def test_no_period_adds_nothing():
    assert in_period("e.updated_at", None, None) == ("", [])


def test_since_is_inclusive_and_until_exclusive():
    assert in_period("e.updated_at", T1, T2) == (" AND e.updated_at >= %s AND e.updated_at < %s", [T1, T2])
    assert in_period("ap.forwarded_at", None, T2) == (" AND ap.forwarded_at < %s", [T2])
