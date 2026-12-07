-- Four-eyes, widened again (owner request, 2026-12-07). Whoever raised the enquiry or converted it into the application has also
-- "processed" the file, so a manager who started a file can never decide it: the other manager does. A file a Loan Officer started
-- can be decided by either manager (the Loan Officer never decides: decisions_guard allows only the two manager roles).
-- app_claim, app_take_over and decisions_guard call processed_by(), so this one change applies to claiming, taking over and deciding.

CREATE OR REPLACE FUNCTION processed_by(p_app uuid, p_user uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT p_user IS NOT NULL AND (
       EXISTS (SELECT 1 FROM applications WHERE id = p_app AND p_user IN (created_by, intake_completed_by, forwarded_by))
    OR EXISTS (SELECT 1 FROM applications ap JOIN enquiries e ON e.id = ap.enquiry_id WHERE ap.id = p_app AND e.created_by = p_user)
    OR EXISTS (SELECT 1 FROM documents WHERE application_id = p_app AND p_user IN (uploaded_by, reviewed_by, withdrawn_by))
    OR EXISTS (SELECT 1 FROM extraction_corrections c JOIN documents d ON d.id = c.document_id WHERE d.application_id = p_app AND c.corrected_by = p_user)
    OR EXISTS (SELECT 1 FROM discrepancies WHERE application_id = p_app AND resolved_by = p_user)
    OR EXISTS (SELECT 1 FROM audit_events WHERE application_id = p_app AND event_type = 'STATUS_TRANSITION' AND actor_type = 'STAFF' AND actor_id = p_user
               AND before_state ->> 'status' IN ('INTAKE', 'DOCS_PENDING', 'DISCREPANCY', 'AI_ASSESSED')))
$$;

REVOKE ALL ON FUNCTION processed_by(uuid, uuid) FROM PUBLIC;
