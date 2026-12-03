"""Give every enquiry saved before the credit check (rule set v11) its credit score, and recalculate its figures with it.

    backend/.venv/Scripts/python scripts/backfill_enquiry_credit.py [--redo]

The credit check is the first step of an enquiry, so each one is checked as of the day the enquiry was made: the credit profile of that
month for its PAN (the same one the formal assessment reads), and "last checked" is that day. --redo checks again enquiries that already
have a check (to date them by the enquiry). Each enquiry without a credit check gets its score, and its
indicative figures, checklist and notes are worked out again under the active rule set, whatever its status (the owner chose to redo
converted and closed enquiries too). A closed enquiry keeps its closing reason; an open draft's version moves on, so a screen opened
before this cannot save over it. Recorded in the audit trail as the system. Safe to run again: enquiries already checked are skipped.
"""

import argparse
import sys
from collections import Counter
from zoneinfo import ZoneInfo
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import json  # noqa: E402

from app.db import connect, staff_tx  # noqa: E402
from app.lakehouse import get_lakehouse  # noqa: E402
from app.routers.enquiries import active_rule_set, compute, credit_for, get_today, known_codes  # noqa: E402


IST = ZoneInfo("Asia/Kolkata")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--redo", action="store_true", help="also check again enquiries that already have a credit check")
    redo = ap.parse_args().redo
    today, lakehouse, done = get_today(), get_lakehouse(), Counter()
    with connect() as conn:
        rs = active_rule_set(conn)
        rows = conn.execute("SELECT e.id, e.reference, e.status, e.indicative, e.created_at, a.customer_id, a.bank_relationship, a.pan, a.date_of_birth, "
                            "a.employment_type, a.is_staff, a.residency_status FROM enquiries e JOIN applicants a ON a.id = e.applicant_id "
                            + ("" if redo else "WHERE e.indicative -> 'credit' IS NULL OR e.indicative -> 'credit' = 'null'::jsonb ") + "ORDER BY e.created_at").fetchall()
        print(f"{len(rows)} enquiries to check; rule set {rs.identity}")
        for row in rows:
            ind = row["indicative"]
            inputs = dict(ind["inputs"])
            inputs["documents_available"] = sorted(set(inputs["documents_available"]) & known_codes(rs))  # retired codes (the one-year ITR) dropped
            made_on = row["created_at"].astimezone(IST).date()
            inputs["credit"] = credit_for(conn, lakehouse, made_on, row)  # as of the day of the enquiry: that month's profile, checked that day
            est = compute(rs, row, inputs, today)
            if "closed_reason" in ind:
                est["closed_reason"] = ind["closed_reason"]
            with staff_tx(conn, actor_type="SYSTEM"):
                conn.execute("UPDATE enquiries SET indicative = %s, docs_checklist = %s, version = version + CASE WHEN status = 'DRAFT' THEN 1 ELSE 0 END "
                             "WHERE id = %s", (json.dumps(est), json.dumps(est["documents"]), row["id"]))
            score = (est["credit"] or {}).get("score")
            done["no score (-1)" if score == -1 else "not checked" if score is None else "scored"] += 1
            print(f"  {row['reference']} {row['status']:9s} checked {made_on}  score {score if score is not None else 'not checked':>4}  rate {est['rate_range_percent'][0]}%"
                  f"  {'likely eligible' if est['likely_eligible'] else 'may not be eligible'}")
    print(dict(done))
    return 0


if __name__ == "__main__":
    sys.exit(main())
