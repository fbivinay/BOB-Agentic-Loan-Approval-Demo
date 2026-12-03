-- 1. The signed loan application form is no longer asked for anywhere (rule set v13). Its records are removed for good, on the owner's
--    instruction: the no-delete protection is lifted for this one statement set and put back straight after.
-- 2. The AI verifies a document itself when it reads it cleanly (every field read, nothing flagged, nothing differing from the applicant);
--    anything else waits for a person, as before. Such a document is marked auto_verified, with no reviewer.

ALTER TABLE documents DISABLE TRIGGER documents_no_delete;
ALTER TABLE document_fields DISABLE TRIGGER document_fields_no_delete;
ALTER TABLE discrepancies DISABLE TRIGGER discrepancies_no_delete;
CREATE TEMP TABLE gone ON COMMIT DROP AS SELECT id FROM documents WHERE doc_type = 'APPLICATION_FORM' OR requirement = 'APPLICATION_FORM';
DELETE FROM extraction_corrections WHERE document_id IN (SELECT id FROM gone);
DELETE FROM document_fields WHERE document_id IN (SELECT id FROM gone);
DELETE FROM discrepancies WHERE document_id IN (SELECT id FROM gone);
DELETE FROM documents WHERE id IN (SELECT id FROM gone);
ALTER TABLE documents ENABLE TRIGGER documents_no_delete;
ALTER TABLE document_fields ENABLE TRIGGER document_fields_no_delete;
ALTER TABLE discrepancies ENABLE TRIGGER discrepancies_no_delete;

-- open applications and draft enquiries stop listing it (the checklist lock is lifted for this one change)
ALTER TABLE applications DISABLE TRIGGER applications_intake_guard;
UPDATE applications SET documents_checklist = jsonb_set(documents_checklist, '{required}',
       coalesce((SELECT jsonb_agg(r) FROM jsonb_array_elements(documents_checklist -> 'required') r WHERE r ->> 'code' <> 'APPLICATION_FORM'), '[]'::jsonb))
 WHERE documents_checklist ? 'required' AND documents_checklist -> 'required' @> '[{"code": "APPLICATION_FORM"}]';
ALTER TABLE applications ENABLE TRIGGER applications_intake_guard;
UPDATE enquiries SET docs_checklist = jsonb_set(docs_checklist, '{required}',
       coalesce((SELECT jsonb_agg(r) FROM jsonb_array_elements(docs_checklist -> 'required') r WHERE r ->> 'code' <> 'APPLICATION_FORM'), '[]'::jsonb))
 WHERE docs_checklist ? 'required' AND docs_checklist -> 'required' @> '[{"code": "APPLICATION_FORM"}]';

ALTER TABLE documents DROP CONSTRAINT documents_doc_type_check;
ALTER TABLE documents ADD CONSTRAINT documents_doc_type_check CHECK (doc_type IN (
  'PHOTOGRAPH', 'PAN_CARD', 'AADHAAR_MASKED', 'PASSPORT', 'VOTER_ID', 'DRIVING_LICENCE', 'SALARY_SLIP', 'ITR', 'BANK_STATEMENT',
  'BUSINESS_PROOF', 'PENSION_ORDER', 'EMPLOYMENT_PROOF', 'OTHER'));
ALTER TABLE documents DROP CONSTRAINT documents_requirement_check;
ALTER TABLE documents ADD CONSTRAINT documents_requirement_check CHECK (requirement IN ('PHOTOGRAPH', 'PAN_CARD', 'ADDRESS_PROOF',
  'SALARY_SLIPS_3M', 'ITR_1Y', 'ITR_2Y', 'BUSINESS_PROOF', 'PENSION_PROOF', 'BANK_STATEMENT_6M', 'SUPPORTING'));

-- verified by the AI: no reviewer, the time it was verified
ALTER TABLE documents ADD COLUMN auto_verified boolean NOT NULL DEFAULT false;
ALTER TABLE documents DROP CONSTRAINT reviewed_is_complete;
ALTER TABLE documents ADD CONSTRAINT reviewed_is_complete CHECK (status NOT IN ('VERIFIED', 'REJECTED')
  OR (reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL) OR (status = 'VERIFIED' AND auto_verified AND reviewed_at IS NOT NULL));

CREATE OR REPLACE FUNCTION public.documents_guard()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE v_status text; v_actor_type text := coalesce(nullif(current_setting('app.actor_type', true), ''), 'SYSTEM');
BEGIN
  SELECT status INTO v_status FROM applications WHERE id = NEW.application_id;
  IF TG_OP = 'INSERT' THEN
    IF v_status NOT IN ('INTAKE', 'DOCS_PENDING', 'DISCREPANCY') THEN
      RAISE EXCEPTION 'documents can be added only during intake or document collection (status is %)', v_status USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.status <> 'UPLOADED' OR NEW.withdrawn_at IS NOT NULL OR NEW.reviewed_by IS NOT NULL OR NEW.auto_verified THEN
      RAISE EXCEPTION 'a new document starts as UPLOADED' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
  END IF;
  IF (NEW.application_id, NEW.requirement, NEW.doc_type, NEW.storage_path, NEW.original_name, NEW.mime_type, NEW.size_bytes, NEW.sha256, NEW.uploaded_by, NEW.uploaded_at)
     IS DISTINCT FROM (OLD.application_id, OLD.requirement, OLD.doc_type, OLD.storage_path, OLD.original_name, OLD.mime_type, OLD.size_bytes, OLD.sha256, OLD.uploaded_by, OLD.uploaded_at) THEN
    RAISE EXCEPTION 'an uploaded document is immutable; withdraw it and upload a new one' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF OLD.status IN ('WITHDRAWN', 'VERIFIED', 'REJECTED') AND NEW IS DISTINCT FROM OLD THEN
    RAISE EXCEPTION 'a % document is final', lower(OLD.status) USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF NEW.auto_verified AND NEW.status <> 'VERIFIED' THEN
    RAISE EXCEPTION 'auto_verified marks only a document the AI verified' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status = OLD.status THEN
    RETURN NEW;
  END IF;
  IF v_status NOT IN ('INTAKE', 'DOCS_PENDING', 'DISCREPANCY') THEN
    RAISE EXCEPTION 'documents cannot change while the application is %', v_status USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status = 'WITHDRAWN' THEN
    IF NEW.withdrawn_by IS NULL OR NOT has_permission(NEW.withdrawn_by, 'application.intake') THEN
      RAISE EXCEPTION 'withdrawing a document needs a human with permission application.intake' USING ERRCODE = 'insufficient_privilege';
    END IF;
  ELSIF NEW.status IN ('VERIFIED', 'REJECTED') THEN
    IF NEW.status = 'VERIFIED' AND NEW.auto_verified THEN
      -- the AI verifies only a document it read cleanly itself: straight from EXTRACTED, no reviewer, AI-read fields only
      IF v_actor_type <> 'AGENT' OR NEW.reviewed_by IS NOT NULL OR OLD.status <> 'EXTRACTED' THEN
        RAISE EXCEPTION 'only the AI reading, straight after extraction, can verify a document without a reviewer' USING ERRCODE = 'insufficient_privilege';
      END IF;
      IF EXISTS (SELECT 1 FROM document_fields WHERE document_id = NEW.id AND (source <> 'AI_EXTRACTED' OR check_note IS NOT NULL)) THEN
        RAISE EXCEPTION 'a document with flagged or non-AI fields needs a person to verify it' USING ERRCODE = 'check_violation';
      END IF;
    ELSIF v_actor_type <> 'STAFF' OR NEW.reviewed_by IS NULL OR NOT has_permission(NEW.reviewed_by, 'document.verify') THEN
      RAISE EXCEPTION 'only a person with document.verify can verify or reject a document' USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NEW.status = 'VERIFIED' THEN
      IF OLD.status NOT IN ('EXTRACTED', 'NEEDS_MANUAL_REVIEW') THEN
        RAISE EXCEPTION 'a document is verified after its fields are extracted or keyed in (status is %)', OLD.status USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.doc_type <> 'PHOTOGRAPH' AND NOT EXISTS (SELECT 1 FROM document_fields WHERE document_id = NEW.id) THEN  -- a photograph is checked by eye
        RAISE EXCEPTION 'a document with no fields cannot be verified' USING ERRCODE = 'check_violation';
      END IF;
      IF EXISTS (SELECT 1 FROM document_fields WHERE document_id = NEW.id AND source = 'PREPARED_DEMO_TEXT') THEN
        RAISE EXCEPTION 'prepared demo data is not evidence: confirm or re-key each value from the document first' USING ERRCODE = 'check_violation';
      END IF;
    END IF;
  ELSIF NEW.status IN ('AWAITING_OCR', 'EXTRACTED', 'NEEDS_MANUAL_REVIEW') THEN
    IF OLD.status NOT IN ('UPLOADED', 'AWAITING_OCR', 'EXTRACTED', 'NEEDS_MANUAL_REVIEW') THEN
      RAISE EXCEPTION 'document cannot go % -> %', OLD.status, NEW.status USING ERRCODE = 'check_violation';
    END IF;
  ELSE
    RAISE EXCEPTION 'document cannot go % -> %', OLD.status, NEW.status USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $function$;

-- 3. The "not OCR" wording is dropped from stored notes (labels only; the values themselves are untouched)
ALTER TABLE documents DISABLE TRIGGER documents_guard;
UPDATE documents SET processing_note = replace(replace(processing_note, ' — not OCR', ''), ' (not OCR)', '') WHERE processing_note LIKE '%not OCR%';
ALTER TABLE documents ENABLE TRIGGER documents_guard;
ALTER TABLE document_fields DISABLE TRIGGER document_fields_guard;
UPDATE document_fields SET check_note = replace(replace(check_note, ' — not OCR', ''), ' (not OCR)', '') WHERE check_note LIKE '%not OCR%';
ALTER TABLE document_fields ENABLE TRIGGER document_fields_guard;
