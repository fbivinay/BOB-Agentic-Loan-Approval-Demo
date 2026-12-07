"""Analytics: the Supabase analytics_outbox is loaded into BigQuery lh_raw.events, and the gold KPI views read it beside the synthetic history.

Sync (plan section 12):
  * events are written to the outbox in the same transaction as the change (decisions, status changes, simulated disbursements);
  * a batch takes due PENDING rows (FOR UPDATE SKIP LOCKED, so two drains never load the same rows), skips event ids BigQuery already has,
    appends the rest with one load job (the sandbox has no DML or streaming), and marks them SENT;
  * a failed batch backs off (1 min, 5 min, 30 min, 2 h, 6 h); after 6 attempts the rows are FAILED, shown in the system view with a retry.
  The gold views also de-duplicate on event_id, so even a load that succeeded but was not marked SENT is never counted twice.

KPIs (read-only, Branch Manager): read live from the app's own tables, not from BigQuery, so they never lag the workflow. Personal loans only:
applications received, decisions and approval rate, turnaround, AI recommendation against the human decision, where applications are now,
borrower segments, decision makers, and the loan book disbursed through the app. Filtered by period, customer type and employment.
"""

import json
from datetime import datetime, timezone

from app.db import staff_tx

BACKOFF_SECONDS = (60, 300, 1800, 7200, 21600)
MAX_ATTEMPTS = 6
BATCH = 500


class EventSink:
    """lh_raw.events in BigQuery, as the app identity (append-only grant on this one table)."""

    def existing(self, event_ids: list[str]) -> set[str]:
        from google.cloud import bigquery

        from app.config import settings
        from app.lakehouse import CAP_BYTES, _client

        if not event_ids:
            return set()
        cfg = bigquery.QueryJobConfig(query_parameters=[bigquery.ArrayQueryParameter("ids", "STRING", event_ids)], maximum_bytes_billed=CAP_BYTES)
        sql = f"SELECT event_id FROM `{settings.gcp_project}.lh_raw.events` WHERE event_id IN UNNEST(@ids)"
        return {r["event_id"] for r in _client().query(sql, job_config=cfg).result()}

    def append(self, rows: list[dict]) -> None:
        from google.cloud import bigquery

        from app.config import settings
        from app.lakehouse import _client

        if not rows:
            return
        ref = f"{settings.gcp_project}.lh_raw.events"
        cfg = bigquery.LoadJobConfig(write_disposition="WRITE_APPEND", create_disposition="CREATE_NEVER", source_format="NEWLINE_DELIMITED_JSON",
                                     schema=_client().get_table(ref).schema)
        _client().load_table_from_json(rows, ref, job_config=cfg).result()


def sync(conn, sink, limit: int = BATCH) -> dict:
    """Load one batch of due outbox rows. Never raises: a failure is recorded on the rows and retried later."""
    with conn.transaction():
        rows = conn.execute("SELECT id, event_id, application_id, event_type, payload, occurred_at, attempts FROM analytics_outbox "
                            "WHERE status = 'PENDING' AND next_attempt_at <= now() ORDER BY id FOR UPDATE SKIP LOCKED LIMIT %s", (limit,)).fetchall()
        if not rows:
            return {"loaded": 0, "skipped": 0, "failed": 0}
        ids = [str(r["event_id"]) for r in rows]
        try:
            have = sink.existing(ids)
            now = datetime.now(timezone.utc).isoformat()
            sink.append([{"event_id": str(r["event_id"]), "event_type": r["event_type"], "application_id": str(r["application_id"]) if r["application_id"] else None,
                          "occurred_at": r["occurred_at"].isoformat(), "payload": json.dumps(r["payload"], default=str), "loaded_at": now}
                         for r in rows if str(r["event_id"]) not in have])
        except Exception as e:  # noqa: BLE001  recorded on every row of the batch, retried with backoff
            note = f"{type(e).__name__}: {e}"[:300]
            for r in rows:
                n = r["attempts"] + 1
                delay = BACKOFF_SECONDS[min(n, len(BACKOFF_SECONDS)) - 1]
                conn.execute("UPDATE analytics_outbox SET attempts = %s, last_error = %s, status = %s, next_attempt_at = now() + make_interval(secs => %s) WHERE id = %s",
                             (n, note, "FAILED" if n >= MAX_ATTEMPTS else "PENDING", delay, r["id"]))
            return {"loaded": 0, "skipped": 0, "failed": len(rows), "error": type(e).__name__}
        conn.execute("UPDATE analytics_outbox SET status = 'SENT', sent_at = now(), attempts = attempts + 1, last_error = NULL WHERE id = ANY(%s)",
                     ([r["id"] for r in rows],))
        return {"loaded": len(rows) - len(have), "skipped": len(have), "failed": 0}


def retry_failed(conn, staff, event_ids: list | None) -> int:
    """A person puts FAILED events back in the queue (all, or the ones named). Recorded in the audit trail."""
    with staff_tx(conn, staff.user_id, staff.role):
        sql = "UPDATE analytics_outbox SET status = 'PENDING', attempts = 0, next_attempt_at = now() WHERE status = 'FAILED'"
        n = conn.execute(sql + (" AND event_id = ANY(%s)" if event_ids else ""), ((event_ids,) if event_ids else ())).rowcount
        conn.execute("SELECT audit_write('STAFF', %s, %s, 'ANALYTICS_RETRY', 'analytics_outbox', NULL, NULL, NULL, %s, NULL)",
                     (staff.user_id, staff.role, json.dumps({"requeued": n, "event_ids": [str(e) for e in event_ids or []]})))
    return n


# ---------------------------------------------------------------- KPIs (the app's own database, read live)
# The dashboard reads the same tables the workflow writes, so every enquiry, decision and release shows the moment it happens,
# and the figures always agree with the Applications and Disbursements pages. Personal loans only: the one product this app lends.

STATUSES = ("INTAKE", "DOCS_PENDING", "DISCREPANCY", "DOCS_VERIFIED", "AI_ASSESSED", "FORWARDED", "UNDER_REVIEW", "RECONSIDERATION",
            "APPROVED", "SANCTIONED", "DISBURSED", "DECLINED")
BANDS = ((200_000, "Up to ₹2 L"), (500_000, "₹2 L to ₹5 L"), (1_000_000, "₹5 L to ₹10 L"), (None, "Above ₹10 L"))
IST = "AT TIME ZONE 'Asia/Kolkata'"
LATEST_APPROVED = ("LEFT JOIN LATERAL (SELECT amount, rate_bp, tenure_months FROM application_terms t WHERE t.application_id = ap.id AND t.kind = 'APPROVED' "
                   "ORDER BY t.seq DESC LIMIT 1) t ON true")


def _where(col: str, since, until, relationship, employment) -> tuple[str, list]:
    sql, params = "", []
    for cond, v in ((f"{col} >= %s", since), (f"{col} < %s", until), ("p.bank_relationship = %s", relationship), ("p.employment_type = %s", employment)):
        if v:
            sql, params = sql + f" AND {cond}", params + [v]
    return sql, params


def overview(conn, since=None, until=None, relationship=None, employment=None) -> dict:
    """Applications by the day they were received, decisions by the day they were made, loans by the day they were released."""
    base = " FROM applications ap JOIN applicants p ON p.id = ap.applicant_id "
    w_app, p_app = _where("ap.created_at", since, until, relationship, employment)
    w_dec, p_dec = _where("d.decided_at", since, until, relationship, employment)
    w_dis, p_dis = _where("d.released_at", since, until, relationship, employment)
    with conn.pipeline():
        apps = conn.execute(f"SELECT ap.status, ap.requested_amount, p.bank_relationship, p.employment_type, to_char(ap.created_at {IST}, 'YYYY-MM') AS month"
                            + base + "WHERE true" + w_app, p_app)
        decs = conn.execute(f"SELECT d.outcome, d.decided_by_role, d.is_override, d.ai_recommendation_snapshot ->> 'recommendation' AS ai, "
                            f"to_char(d.decided_at {IST}, 'YYYY-MM') AS month, extract(epoch FROM d.decided_at - ap.created_at) / 86400 AS tat_days, "
                            "p.bank_relationship, p.employment_type, t.amount AS approved_amount FROM decisions d JOIN applications ap ON ap.id = d.application_id "
                            "JOIN applicants p ON p.id = ap.applicant_id " + LATEST_APPROVED + " WHERE true" + w_dec, p_dec)
        dis = conn.execute("SELECT d.net_amount, t.amount, t.rate_bp, t.tenure_months FROM disbursements d JOIN applications ap ON ap.id = d.application_id "
                           "JOIN applicants p ON p.id = ap.applicant_id " + LATEST_APPROVED + " WHERE d.status = 'RELEASED'" + w_dis, p_dis)
    return summarise(apps.fetchall(), decs.fetchall(), dis.fetchall())


def _rate(approved: int, declined: int):
    return approved / (approved + declined) if approved + declined else None


def summarise(apps: list[dict], decs: list[dict], dis: list[dict]) -> dict:
    """Pure: the rows in, the dashboard out. Approval rate = approved / (approved + declined); a referral to the Branch Manager is not a final decision."""
    num = lambda v: float(v or 0)  # noqa: E731
    final = [d for d in decs if d["outcome"] in ("APPROVED", "DECLINED")]
    approved = [d for d in final if d["outcome"] == "APPROVED"]
    n_app, n_dec = len(approved), len(final) - len(approved)

    months: dict[str, dict] = {}
    for a in apps:
        months.setdefault(a["month"], {"received": 0, "approved": 0, "declined": 0})["received"] += 1
    for d in final:
        months.setdefault(d["month"], {"received": 0, "approved": 0, "declined": 0})[d["outcome"].lower()] += 1
    monthly = [{"month": m, **v, "approval_rate": _rate(v["approved"], v["declined"])} for m, v in sorted(months.items())]

    def segment(field: str) -> list[dict]:
        keys = sorted({r[field] or "UNKNOWN" for r in apps} | {r[field] or "UNKNOWN" for r in final})
        out = []
        for k in keys:
            mine = [a for a in apps if (a[field] or "UNKNOWN") == k]
            ok = sum(1 for d in final if (d[field] or "UNKNOWN") == k and d["outcome"] == "APPROVED")
            no = sum(1 for d in final if (d[field] or "UNKNOWN") == k and d["outcome"] == "DECLINED")
            out.append({"key": k, "applications": len(mine), "approved": ok, "declined": no, "approval_rate": _rate(ok, no),
                        "avg_requested": sum(num(a["requested_amount"]) for a in mine) / len(mine) if mine else None})
        return out

    roles = {}
    for d in decs:
        r = roles.setdefault(d["decided_by_role"], {"role": d["decided_by_role"], "approved": 0, "declined": 0, "referred": 0, "overrides": 0})
        r[d["outcome"].lower()] += 1
        r["overrides"] += bool(d["is_override"])
    ai: dict[tuple, int] = {}
    for d in final:
        ai[(d["ai"] or "NONE", d["outcome"])] = ai.get((d["ai"] or "NONE", d["outcome"]), 0) + 1

    book_amount = sum(num(r["amount"]) for r in dis)
    bands = [{"band": label, "loans": 0, "amount": 0.0} for _, label in BANDS]
    for r in dis:
        i = next(i for i, (top, _) in enumerate(BANDS) if top is None or num(r["amount"]) <= top)
        bands[i]["loans"] += 1
        bands[i]["amount"] += num(r["amount"])
    by_status = {s: 0 for s in STATUSES}
    for a in apps:
        by_status[a["status"]] = by_status.get(a["status"], 0) + 1

    return {
        "headline": {
            "applications": len(apps), "requested_amount": sum(num(a["requested_amount"]) for a in apps),
            "approved": n_app, "declined": n_dec, "referred": sum(1 for d in decs if d["outcome"] == "REFERRED"), "approval_rate": _rate(n_app, n_dec),
            "avg_tat_days": sum(num(d["tat_days"]) for d in final) / len(final) if final else None,
            "approved_amount": sum(num(d["approved_amount"]) for d in approved),
            "override_rate": sum(1 for d in final if d["is_override"]) / len(final) if final else None,
        },
        "monthly": monthly,
        "pipeline": [{"status": s, "applications": n} for s, n in by_status.items()],
        "ai_vs_human": [{"ai_recommendation": k[0], "outcome": k[1], "decisions": n} for k, n in sorted(ai.items())],
        "by_employment": segment("employment_type"),
        "by_relationship": segment("bank_relationship"),
        "by_role": sorted(roles.values(), key=lambda r: r["role"]),
        "loan_book": {"loans": len(dis), "sanctioned": book_amount, "net_disbursed": sum(num(r["net_amount"]) for r in dis),
                      "weighted_rate": sum(num(r["amount"]) * num(r["rate_bp"]) / 100 for r in dis) / book_amount if book_amount else None,
                      "avg_tenure_months": sum(r["tenure_months"] or 0 for r in dis) / len(dis) if dis else None, "bands": bands},
        "as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
