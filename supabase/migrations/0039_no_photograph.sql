-- The passport-size photograph is gone everywhere, past applications included (owner request, 2026-12-08). Rule sets stopped asking for it
-- at v12 and 0032 cleared it from open applications; this removes the photographs already uploaded and the checklist entries that remained.
-- As in 0030, the no-delete protection is lifted for these statements only and put back straight after. The removal itself is recorded.

ALTER TABLE documents DISABLE TRIGGER documents_no_delete;
ALTER TABLE document_fields DISABLE TRIGGER document_fields_no_delete;
ALTER TABLE discrepancies DISABLE TRIGGER discrepancies_no_delete;
CREATE TEMP TABLE gone ON COMMIT DROP AS SELECT id, application_id FROM documents WHERE doc_type = 'PHOTOGRAPH' OR requirement = 'PHOTOGRAPH';
DELETE FROM extraction_corrections WHERE document_id IN (SELECT id FROM gone);
DELETE FROM document_fields WHERE document_id IN (SELECT id FROM gone);
DELETE FROM discrepancies WHERE document_id IN (SELECT id FROM gone);
DELETE FROM documents WHERE id IN (SELECT id FROM gone);
ALTER TABLE documents ENABLE TRIGGER documents_no_delete;
ALTER TABLE document_fields ENABLE TRIGGER document_fields_no_delete;
ALTER TABLE discrepancies ENABLE TRIGGER discrepancies_no_delete;
SELECT audit_write('SYSTEM', NULL, NULL, 'DOCUMENT_REMOVED', 'documents', id::text, application_id, NULL, NULL, 'Document no longer kept (owner request, migration 0039)') FROM gone;

ALTER TABLE applications DISABLE TRIGGER applications_intake_guard;
UPDATE applications SET documents_checklist = documents_checklist
       || jsonb_build_object('required', coalesce((SELECT jsonb_agg(r ORDER BY i) FROM jsonb_array_elements(documents_checklist -> 'required') WITH ORDINALITY t(r, i)
                                                   WHERE r ->> 'code' <> 'PHOTOGRAPH'), '[]'::jsonb))
 WHERE documents_checklist -> 'required' @> '[{"code": "PHOTOGRAPH"}]';
ALTER TABLE applications ENABLE TRIGGER applications_intake_guard;

ALTER TABLE documents DROP CONSTRAINT IF EXISTS documents_doc_type_check;
ALTER TABLE documents ADD CONSTRAINT documents_doc_type_check CHECK (doc_type IN (
  'PAN_CARD', 'AADHAAR_MASKED', 'PASSPORT', 'VOTER_ID', 'DRIVING_LICENCE', 'SALARY_SLIP', 'ITR', 'BANK_STATEMENT',
  'BUSINESS_PROOF', 'PENSION_ORDER', 'EMPLOYMENT_PROOF', 'OTHER'));
ALTER TABLE documents DROP CONSTRAINT IF EXISTS documents_requirement_check;
ALTER TABLE documents ADD CONSTRAINT documents_requirement_check CHECK (requirement IN ('PAN_CARD', 'ADDRESS_PROOF',
  'SALARY_SLIPS_3M', 'ITR_1Y', 'ITR_2Y', 'BUSINESS_PROOF', 'PENSION_PROOF', 'BANK_STATEMENT_6M', 'SUPPORTING'));
