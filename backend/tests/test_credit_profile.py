"""The credit profile: the same all month, and from one month to the next the score moves only a little."""

from datetime import date

from app import credit_profile as cp

DEC, JAN = date(2026, 12, 1), date(2027, 1, 1)
PREV = {"bureau_history_status": "ESTABLISHED", "bureau_score": 742, "tradeline_count": 4, "max_dpd_12m": 0, "late_payment_months_24m": 0,
        "has_written_off": False, "has_settled": False, "total_monthly_obligations": 4200}


def test_a_new_month_moves_the_score_by_a_few_points_and_keeps_everything_else():
    moves = []
    for n in range(300):
        pan = f"ABCDE{n:04d}F"
        nxt = cp.drift(PREV, pan, JAN)
        assert nxt == cp.drift(PREV, pan, JAN)  # the same PAN and month: the same score, never random per call
        assert {k: v for k, v in nxt.items() if k != "bureau_score"} == {k: v for k, v in PREV.items() if k != "bureau_score"}
        moves.append(nxt["bureau_score"] - PREV["bureau_score"])
    assert max(abs(m) for m in moves) <= cp.MONTHLY_MOVE
    assert any(m > 0 for m in moves) and any(m < 0 for m in moves)  # up for some, down for others
    assert sum(abs(m) <= 8 for m in moves) > len(moves) / 2  # small moves are the most common


def test_the_score_stays_inside_the_range_and_no_score_stays_no_score():
    assert cp.drift(PREV | {"bureau_score": 899}, "ABCDE0001F", JAN)["bureau_score"] <= 900
    assert cp.drift(PREV | {"bureau_score": 301}, "ABCDE0001F", JAN)["bureau_score"] >= 300
    none = PREV | {"bureau_history_status": "NO_HISTORY", "bureau_score": None}
    assert cp.drift(none, "ABCDE0001F", JAN) == none


def test_a_first_profile_is_the_same_for_the_same_pan_and_month():
    assert cp.simulate("ABCDE1234F", DEC) == cp.simulate("ABCDE1234F", DEC)
    s = cp.simulate("ABCDE1234F", DEC)["bureau_score"]
    assert s is None or 560 <= s <= 880
