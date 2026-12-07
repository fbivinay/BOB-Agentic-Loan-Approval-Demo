"""Spread the seeded demo history over the past weeks (owner tool), so the dashboards show a branch's normal flow instead of one busy hour.

scripts/seed_demo.py runs every case through the real application in about an hour, so every timestamp is today. This tool moves each case
(an enquiry and, if converted, its application) to a start day in the past, about 4-5 enquiries a day, and stretches the case's own events
over a realistic 1-7 days. Order within a case is kept exactly: new = start + (old - first) x stretch. Every table that belongs to the case
moves with it (application, documents and their fields, corrections, discrepancies, AI runs, terms, decisions, sanction documents, emails,
disbursement, jobs, analytics events, the audit trail, KYC versions created by the loan). Dates inside the generated PDFs and emails are not
rewritten.

The audit trail and the decision records are append-only, so this runs as the database owner with those triggers off, inside one transaction,
and records a DEMO_HISTORY_BACKDATED audit entry. Then the BigQuery events table is rebuilt from the shifted analytics outbox.

    backend/.venv/Scripts/python scripts/backdate_demo.py --days 24 --dry-run
    backend/.venv/Scripts/python scripts/backdate_demo.py --days 24 --confirm <supabase-project-ref>

The bank is closed on Sundays, 2nd and 4th Saturdays and public holidays, so nothing is left dated on those days: to_working_days() moves it to the
working day before. Backdating does this itself; --working-days does only this, on the data as it stands (a copy of every table it changes
is saved in data/out first). Of the public holidays, only the fixed-date ones are known. Policy monitor runs and owner actions keep their real times.

    backend/.venv/Scripts/python scripts/backdate_demo.py --working-days --dry-run
    backend/.venv/Scripts/python scripts/backdate_demo.py --working-days --confirm <supabase-project-ref>
"""

import argparse
import json
import random
import re
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

IST = timezone(timedelta(hours=5, minutes=30))
BY_APP = {"agent_runs": ["started_at", "finished_at"], "analytics_outbox": ["created_at", "occurred_at", "next_attempt_at", "sent_at"],
          "application_terms": ["created_at"], "audit_events": ["occurred_at"], "decisions": ["decided_at"],
          "disbursements": ["created_at", "acceptance_recorded_at", "checklist_completed_at", "released_at"], "discrepancies": ["created_at", "resolved_at"],
          "documents": ["uploaded_at", "reviewed_at", "withdrawn_at"], "email_outbox": ["created_at", "updated_at", "next_attempt_at"],
          "generated_documents": ["created_at"], "jobs": ["created_at", "updated_at", "run_after", "locked_at"], "term_changes": ["changed_at"],
          "kyc_profile_history": ["changed_at"]}
APP_COLS = ["created_at", "updated_at", "intake_completed_at", "forwarded_at", "assessed_at", "referred_at"]
TOUCHED = list(BY_APP) + ["applications", "enquiries", "applicants", "document_fields", "extraction_corrections", "email_events", "kyc_documents", "kyc_profiles"]

# every time a person sees or a figure is worked out from; delivery times (next_attempt_at, sent_at) are left alone
WORK_TIMES = {t: [c for c in cols if not (t == "analytics_outbox" and c in ("next_attempt_at", "sent_at"))] for t, cols in BY_APP.items()} | {
    "applications": APP_COLS, "enquiries": ["created_at", "updated_at"], "applicants": ["created_at"], "document_fields": ["updated_at"],
    "extraction_corrections": ["corrected_at"], "email_events": ["occurred_at"], "kyc_documents": ["created_at", "superseded_at"],
    "kyc_profiles": ["created_at", "updated_at"], "enquiry_documents": ["uploaded_at"], "simulated_credit_profiles": ["generated_at"]}


HOLIDAYS = {(1, 26), (8, 15), (10, 2), (12, 25)}  # Republic Day, Independence Day, Gandhi Jayanti, Christmas


def bank_open(d: date) -> bool:
    """Indian banks close on Sundays, on the 2nd and 4th Saturdays and on public holidays.
    ponytail: only the fixed-date holidays; festivals move each year and differ by state, so they need the RBI's yearly list."""
    return (d.month, d.day) not in HOLIDAYS and (d.weekday() < 5 or (d.weekday() == 5 and (d.day - 1) // 7 not in (1, 3)))


def last_open(d: date) -> date:
    """The day itself, or the working day before it when the bank was closed."""
    while not bank_open(d):
        d -= timedelta(days=1)
    return d


def closed_blocks(days) -> list[tuple[datetime, datetime, float]]:
    """(start, end, factor) for each run of closed days: from 10:00 on the working day before until the bank opens again, squeezed into
    10:00-19:00 of that working day. One rule for every row, so everything keeps its order, within a case and between cases."""
    out = set()
    for d in days:
        if not bank_open(d):
            before, after = last_open(d), d
            while not bank_open(after):
                after += timedelta(days=1)
            start, end = datetime.combine(before, time(10), IST), datetime.combine(after, time(0), IST)
            out.add((start, end, timedelta(hours=9) / (end - start)))
    return sorted(out)


def to_working_days(conn, apply: bool = True, backup: Path | None = None) -> dict:
    """Move the branch's work off the days the bank is closed. Returns {table.column: rows on closed days}."""
    from psycopg.types.json import Jsonb

    from reset_demo import AUDIT_ENTITIES

    ours = {"audit_events": "AND (x.application_id IS NOT NULL OR x.entity_type IN ('" + "', '".join(AUDIT_ENTITIES + ["enquiry_documents"]) + "'))"}
    with conn.transaction():
        if apply:
            conn.execute("SET LOCAL lock_timeout = '20s'")
            for t in WORK_TIMES:
                conn.execute(f"ALTER TABLE {t} DISABLE TRIGGER USER")  # noqa: S608  fixed names throughout
        found, days = {}, set()
        for t, cols in WORK_TIMES.items():
            for c in cols:
                rows = conn.execute(f"SELECT (x.{c} AT TIME ZONE 'Asia/Kolkata')::date AS d, count(*) AS n FROM {t} x "  # noqa: S608
                                    f"WHERE x.{c} IS NOT NULL {ours.get(t, '')} GROUP BY 1").fetchall()
                closed = [r for r in rows if not bank_open(r["d"])]
                if closed:
                    found[f"{t}.{c}"] = sum(r["n"] for r in closed)
                    days |= {r["d"] for r in closed}
        if apply:
            if backup:
                backup.mkdir(parents=True)
                for t in WORK_TIMES:
                    with open(backup / f"{t}.csv", "wb") as f, conn.cursor().copy(f"COPY {t} TO STDOUT (FORMAT csv, HEADER)") as cp:  # noqa: S608
                        for chunk in cp:
                            f.write(chunk)
        if apply and days:
            conn.execute("CREATE TEMP TABLE closed (s timestamptz, e timestamptz, f double precision) ON COMMIT DROP")
            for b in closed_blocks(days):
                conn.execute("INSERT INTO closed VALUES (%s, %s, %s)", b)
            # the first EMI falls a month after release, so it follows a release that changes day
            conn.execute("UPDATE disbursements x SET first_emi_date = ((b.s AT TIME ZONE 'Asia/Kolkata')::date + interval '1 month')::date "
                         "FROM closed b WHERE x.released_at >= b.s + interval '14 hours' AND x.released_at < b.e AND x.first_emi_date IS NOT NULL")
            for t, cols in WORK_TIMES.items():
                for c in cols:
                    conn.execute(f"UPDATE {t} x SET {c} = b.s + make_interval(secs => extract(epoch FROM x.{c} - b.s)::float8 * b.f) "  # noqa: S608
                                 f"FROM closed b WHERE x.{c} >= b.s AND x.{c} < b.e {ours.get(t, '')}")
            conn.execute("UPDATE kyc_profiles p SET verified_on = (h.changed_at AT TIME ZONE 'Asia/Kolkata')::date FROM (SELECT DISTINCT ON (profile_id) profile_id, "
                         "changed_at, application_id FROM kyc_profile_history ORDER BY profile_id, version DESC) h WHERE h.profile_id = p.id "
                         "AND h.application_id IS NOT NULL AND p.verified_on IS NOT NULL")
            # turnaround is worked out from the event and this copy of the application's start, so the copy follows; then all is sent again
            conn.execute("UPDATE analytics_outbox x SET payload = jsonb_set(x.payload, '{application_created_at}', to_jsonb(a.created_at)) "
                         "FROM applications a WHERE a.id = x.application_id AND x.payload ? 'application_created_at'")
            conn.execute("UPDATE analytics_outbox SET status = 'PENDING', sent_at = NULL, attempts = 0, last_error = NULL, next_attempt_at = now()")
            conn.execute("SELECT audit_write('SYSTEM', NULL, NULL, 'DEMO_HISTORY_BACKDATED', 'database', NULL, NULL, NULL, %s, %s)",
                         (Jsonb({"closed_days": sorted(map(str, days)), "rows": found}),
                          "Demo activity moved off days the bank is closed by the project owner (scripts/backdate_demo.py)"))
        # the KYC "verified" dates from account opening: plain dates on the record and in its history
        kyc = [r["d"] for r in conn.execute("SELECT verified_on AS d FROM kyc_profiles WHERE verified_on IS NOT NULL UNION "
                                            "SELECT (snapshot->>'verified_on')::date FROM kyc_profile_history WHERE snapshot->>'verified_on' IS NOT NULL").fetchall()]
        kyc = [d for d in kyc if not bank_open(d)]
        if kyc:
            found["kyc_profiles.verified_on"] = conn.execute("SELECT count(*) AS n FROM kyc_profiles WHERE verified_on = ANY(%s)", (kyc,)).fetchone()["n"]
        if apply and kyc:
            for d in kyc:
                conn.execute("UPDATE kyc_profiles SET verified_on = %s WHERE verified_on = %s", (last_open(d), d))
                conn.execute("UPDATE kyc_profile_history SET snapshot = jsonb_set(snapshot, '{verified_on}', to_jsonb(%s::text)) WHERE snapshot->>'verified_on' = %s",
                             (str(last_open(d)), str(d)))
            conn.execute("SELECT audit_write('SYSTEM', NULL, NULL, 'DEMO_HISTORY_BACKDATED', 'database', NULL, NULL, NULL, %s, %s)",
                         (Jsonb({"kyc_verified_dates": len(kyc)}), "KYC verified dates moved off days the bank is closed by the project owner (scripts/backdate_demo.py)"))
        if apply:
            for t in WORK_TIMES:
                conn.execute(f"ALTER TABLE {t} ENABLE TRIGGER USER")  # noqa: S608
    print("dated on closed days:", ", ".join(f"{d:%a %d %b}" for d in sorted(days)) or "nothing", found)
    return found


def schedule(cases: list[dict], days: int, seed: int, now: datetime) -> list[dict]:
    """A start time for each case: working hours, about the same number of enquiries each day, oldest case first."""
    rnd = random.Random(seed)
    first_day = (now - timedelta(days=days)).astimezone(IST).date()
    per_day = max(1, round(len(cases) / days))
    for i, c in enumerate(sorted(cases, key=lambda c: c["first"])):
        day = first_day + timedelta(days=min(days - 1, i // per_day))
        start = datetime(day.year, day.month, day.day, rnd.randint(10, 15), rnd.randint(0, 59), tzinfo=IST)
        span = max(c["last"] - c["first"], timedelta(seconds=1))
        target = timedelta(hours=rnd.uniform(2, 6)) if c["kind"] == "ENQUIRY" else timedelta(days=rnd.uniform(1, 7))
        target = min(target, now - timedelta(hours=1) - start)  # never into the future
        c.update(start=start, factor=max(target, timedelta(minutes=5)) / span)
    return cases


def backdate_database(conn, days: int, seed: int, now: datetime, apply: bool = True) -> tuple[int, int]:
    """Shift every seeded case; returns (applications, enquiries). Nothing changes unless apply is true."""
    apps = conn.execute("SELECT ap.id, ap.enquiry_id, ap.applicant_id, LEAST(ap.created_at, e.created_at) AS first, "
                        "GREATEST(ap.updated_at, (SELECT max(occurred_at) FROM audit_events WHERE application_id = ap.id)) AS last "
                        "FROM applications ap LEFT JOIN enquiries e ON e.id = ap.enquiry_id").fetchall()
    enqs = conn.execute("SELECT id, applicant_id, created_at AS first, updated_at AS last FROM enquiries WHERE converted_application_id IS NULL").fetchall()
    cases = [{"kind": "APPLICATION", **r} for r in apps] + [{"kind": "ENQUIRY", **r} for r in enqs]
    if not cases:
        print("nothing to backdate")
        return 0, 0
    schedule(cases, days, seed, now)
    print(f"{len(apps)} applications and {len(enqs)} enquiries over {days} days, "
          f"{min(c['start'] for c in cases):%d %b} to {max(c['start'] for c in cases):%d %b}")
    if not apply:
        return len(apps), len(enqs)
    with conn.transaction():
        conn.execute("CREATE TEMP TABLE m (app_id uuid, enquiry_id uuid, applicant_id uuid, t0 timestamptz, s timestamptz, f double precision) ON COMMIT DROP")
        with conn.cursor().copy("COPY m FROM STDIN") as cp:
            for c in cases:
                cp.write_row((c["id"] if c["kind"] == "APPLICATION" else None, c.get("enquiry_id") if c["kind"] == "APPLICATION" else c["id"],
                              c["applicant_id"], c["first"], c["start"], c["factor"]))
        shift = lambda col: f"{col} = CASE WHEN {col} IS NULL THEN NULL ELSE m.s + ({col} - m.t0) * m.f END"  # noqa: E731
        for t in TOUCHED:
            conn.execute(f"ALTER TABLE {t} DISABLE TRIGGER USER")  # noqa: S608
        conn.execute(f"UPDATE applications x SET {', '.join(shift(c) for c in APP_COLS)} FROM m WHERE x.id = m.app_id")  # noqa: S608
        conn.execute(f"UPDATE enquiries x SET {shift('created_at')}, {shift('updated_at')} FROM m WHERE x.id = m.enquiry_id")  # noqa: S608
        conn.execute("UPDATE applicants x SET created_at = m.s FROM m WHERE x.id = m.applicant_id")
        for t, cols in BY_APP.items():
            conn.execute(f"UPDATE {t} x SET {', '.join(shift(c) for c in cols)} FROM m WHERE x.application_id = m.app_id")  # noqa: S608
        conn.execute(f"UPDATE audit_events x SET {shift('occurred_at')} FROM m WHERE x.application_id IS NULL AND x.entity_type = 'enquiries' "  # noqa: S608
                     "AND x.entity_id = m.enquiry_id::text")
        conn.execute(f"UPDATE document_fields x SET {shift('updated_at')} FROM documents d JOIN m ON d.application_id = m.app_id WHERE x.document_id = d.id")  # noqa: S608
        conn.execute(f"UPDATE extraction_corrections x SET {shift('corrected_at')} FROM documents d JOIN m ON d.application_id = m.app_id WHERE x.document_id = d.id")  # noqa: S608
        conn.execute(f"UPDATE email_events x SET {shift('occurred_at')} FROM email_outbox e JOIN m ON e.application_id = m.app_id WHERE x.email_id = e.id")  # noqa: S608
        conn.execute(f"UPDATE kyc_documents x SET {shift('created_at')}, {shift('superseded_at')} FROM documents d JOIN m ON d.application_id = m.app_id "  # noqa: S608
                     "WHERE x.application_document_id = d.id")
        conn.execute("UPDATE disbursements x SET first_emi_date = (released_at + interval '1 month')::date WHERE released_at IS NOT NULL AND first_emi_date IS NOT NULL")
        conn.execute("UPDATE kyc_profiles p SET updated_at = h.changed_at, created_at = LEAST(p.created_at, h.changed_at), verified_on = h.changed_at::date "
                     "FROM (SELECT DISTINCT ON (profile_id) profile_id, changed_at, application_id FROM kyc_profile_history ORDER BY profile_id, version DESC) h "
                     "WHERE h.profile_id = p.id AND h.application_id IS NOT NULL")
        conn.execute("UPDATE analytics_outbox SET status = 'PENDING', sent_at = NULL, attempts = 0, last_error = NULL, next_attempt_at = now()")
        for t in TOUCHED:
            conn.execute(f"ALTER TABLE {t} ENABLE TRIGGER USER")  # noqa: S608
        conn.execute("SELECT audit_write('SYSTEM', NULL, NULL, 'DEMO_HISTORY_BACKDATED', 'database', NULL, NULL, NULL, %s::jsonb, %s)",
                     (json.dumps({"applications": len(apps), "enquiries": len(enqs), "days": days}),
                      "Seeded demo history spread over past days by the project owner (scripts/backdate_demo.py)"))
        to_working_days(conn)
    return len(apps), len(enqs)


def main() -> int:
    from app.config import settings

    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=24)
    ap.add_argument("--seed", type=int, default=20261127)
    ap.add_argument("--confirm")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--working-days", action="store_true", help="only move what is dated on a closed day to the working day before")
    a = ap.parse_args()
    ref = (re.match(r"https://([a-z0-9]+)\.supabase\.co", settings.supabase_url) or [None, None])[1]
    now = datetime.now(timezone.utc)
    with psycopg.connect(settings.supabase_db_url, row_factory=dict_row) as conn:
        apply = not a.dry_run and a.confirm == ref
        if a.working_days:
            found = to_working_days(conn, apply, ROOT / "data" / "out" / f"before_working_days_{now:%Y%m%d_%H%M%S}")
            n_apps = n_enqs = len(found.keys() - {"kyc_profiles.verified_on"})  # KYC dates are in no analytics event: nothing to re-send
        else:
            n_apps, n_enqs = backdate_database(conn, a.days, a.seed, now, apply)
        if not apply:
            print("dry run" if a.dry_run else f"Refused: pass --confirm {ref} to backdate this project's demo data.")
            return 0
        if not n_apps and not n_enqs:
            return 0
    print("database backdated; rebuilding the BigQuery events table from the shifted analytics outbox")
    from reset_demo import reset_events_table

    print("lh_raw.events:", reset_events_table())
    from app import analytics, jobs

    deps = jobs.get_job_deps()
    c = deps.connect()
    sent = 0
    while True:
        r = analytics.sync(c, deps.events)
        if r.get("failed"):
            print("analytics sync failed:", r)
            break
        if not r["loaded"] and not r["skipped"]:
            break
        sent += r["loaded"]
    print("analytics events re-sent:", sent)
    return 0


if __name__ == "__main__":
    sys.exit(main())
