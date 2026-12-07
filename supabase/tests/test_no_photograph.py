"""Migration 0039 on an old, finished application: its photograph and checklist entry go, its other documents and its status stay."""

import json

import pytest

from conftest import ROOT
from helpers import application, force, staff

ADD = ("INSERT INTO documents (application_id, requirement, doc_type, storage_path, original_name, mime_type, size_bytes, sha256, uploaded_by) "
       "VALUES (%s, %s, %s, %s, 'file.png', 'image/png', 1000, %s, %s)")


def test_the_photograph_is_removed_from_past_applications(conn):
    lo = staff(conn, "LOAN_OFFICER")
    app = application(conn, lo)
    conn.execute("ALTER TABLE documents DROP CONSTRAINT documents_doc_type_check, DROP CONSTRAINT documents_requirement_check")  # as before 0039
    for kind in ("PHOTOGRAPH", "PAN_CARD"):
        conn.execute(ADD, (app, kind, kind, f"{app}/{kind}", ("c" if kind == "PAN_CARD" else "d") * 64, lo))
    conn.execute("ALTER TABLE applications DISABLE TRIGGER applications_intake_guard")
    conn.execute("UPDATE applications SET documents_checklist = %s WHERE id = %s",
                 (json.dumps({"required": [{"code": "PHOTOGRAPH", "label": "Photo"}, {"code": "PAN_CARD", "label": "PAN card"}], "waived": []}), app))
    conn.execute("ALTER TABLE applications ENABLE TRIGGER applications_intake_guard")
    force(conn, app, "DECLINED", "POTENTIALLY_INELIGIBLE")

    conn.execute((ROOT / "supabase" / "migrations" / "0039_no_photograph.sql").read_text(encoding="utf-8"))

    assert [d["doc_type"] for d in conn.execute("SELECT doc_type FROM documents WHERE application_id = %s", (app,)).fetchall()] == ["PAN_CARD"]
    a = conn.execute("SELECT status, documents_checklist FROM applications WHERE id = %s", (app,)).fetchone()
    assert a["status"] == "DECLINED" and [r["code"] for r in a["documents_checklist"]["required"]] == ["PAN_CARD"]
    assert conn.execute("SELECT count(*) AS n FROM audit_events WHERE application_id = %s AND event_type = 'DOCUMENT_REMOVED'", (app,)).fetchone()["n"] == 1
    with pytest.raises(Exception, match="append-only"):  # the protection is back on
        with conn.transaction():
            conn.execute("DELETE FROM documents WHERE application_id = %s", (app,))
    rules = conn.execute("SELECT pg_get_constraintdef(oid) AS d FROM pg_constraint WHERE conname IN ('documents_doc_type_check', 'documents_requirement_check')").fetchall()
    assert len(rules) == 2 and not any("PHOTOGRAPH" in r["d"] for r in rules)  # and none can be added again
