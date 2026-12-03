"""Give every enquiry saved before the credit check (rule set v11) its credit score, and recalculate its figures with it.

    backend/.venv/Scripts/python scripts/backfill_enquiry_credit.py

Each enquiry without a credit check gets this month's credit profile for its PAN (the same one the formal assessment reads), and its
indicative figures, checklist and notes are worked out again under the active rule set, whatever its status (the owner chose to redo
converted and closed enquiries too). A closed enquiry keeps its closing reason; an open draft's version moves on, so a screen opened
before this cannot save over it. Recorded in the audit trail as the system. Safe to run again: enquiries already checked are skipped.
"""

import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import json  # noqa: E402

from app.db import connect, staff_tx  # noqa: E402
from app.lakehouse import get_lakehouse  # noqa: E402
from app.routers.enquiries import active_rule_set, compute, credit_for, get_today, known_codes  # noqa: E402


def main() -> int:
    today, lakehouse, done = get_today(), get_lakehouse(), Counter()
    with connect() as conn:
        rs = active_rule_set(conn)
        rows = conn.execute("SELECT e.id, e.reference, e.status, e.indicative, a.customer_id, a.bank_relationship, a.pan, a.date_of_birth, a.employment_type, "
                            "a.is_staff, a.residency_status FROM enquiries e JOIN applicants a ON a.id = e.applicant_id "
                            "WHERE e.indicative -> 'credit' IS NULL OR e.indicative -> 'credit' = 'null'::jsonb ORDER BY e.created_at").fetchall()
        print(f"{len(rows)} enquiries without a credit check; rule set {rs.identity}")
        for row in rows:
            ind = row["indicative"]
            inputs = dict(ind["inputs"])
            inputs["documents_available"] = sorted(set(inputs["documents_available"]) & known_codes(rs))  # retired codes (the one-year ITR) dropped
            inputs["credit"] = credit_for(conn, lakehouse, today, row)
            est = compute(rs, row, inputs, today)
            if "closed_reason" in ind:
                est["closed_reason"] = ind["closed_reason"]
            with staff_tx(conn, actor_type="SYSTEM"):
                conn.execute("UPDATE enquiries SET indicative = %s, docs_checklist = %s, version = version + CASE WHEN status = 'DRAFT' THEN 1 ELSE 0 END "
                             "WHERE id = %s", (json.dumps(est), json.dumps(est["documents"]), row["id"]))
            score = (est["credit"] or {}).get("score")
            done["no score (-1)" if score == -1 else "not checked" if score is None else "scored"] += 1
            print(f"  {row['reference']} {row['status']:9s} score {score if score is not None else 'not checked':>4}  rate {est['rate_range_percent'][0]}%"
                  f"  {'likely eligible' if est['likely_eligible'] else 'may not be eligible'}")
    print(dict(done))
    return 0


if __name__ == "__main__":
    sys.exit(main())
