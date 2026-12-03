-- Income proof (rule set v10). Being an existing customer does not mean the salary is paid into the Bank of Baroda account, so staff
-- now say so with a tick, and the bank's own salary records are used only when it is ticked. The income proof is one of: income tax
-- returns for the last two years, or a six-month statement of the account the income is credited to (not needed when that is this
-- bank's account); salary slips go alongside the statement when the customer has them.

-- the tick, copied from the enquiry at conversion; staff may change it until intake is complete, then it is frozen with the checklist
ALTER TABLE applications ADD COLUMN income_credited_here boolean NOT NULL DEFAULT false;
-- applications made before the tick keep the basis they were processed on: before v10 the bank assumed it whenever it saw salary credits
UPDATE applications ap SET income_credited_here = true
  FROM enquiries e
 WHERE e.id = ap.enquiry_id
   AND (ap.documents_checklist -> 'basis' ->> 'income_at_bob' = 'true'
        OR (ap.documents_checklist IS NULL AND e.indicative -> 'inputs' -> 'bank_facts' ->> 'income_at_bob' = 'true'));

CREATE FUNCTION applications_income_account_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.income_credited_here IS DISTINCT FROM OLD.income_credited_here AND (OLD.status <> 'INTAKE' OR OLD.intake_completed_at IS NOT NULL) THEN
    RAISE EXCEPTION 'where the income is credited is fixed once intake is complete' USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER applications_income_account_guard BEFORE UPDATE ON applications FOR EACH ROW EXECUTE FUNCTION applications_income_account_guard();

-- the two-year ITR requirement (ITR_1Y stays valid for documents already filed under it)
ALTER TABLE documents DROP CONSTRAINT documents_requirement_check;
ALTER TABLE documents ADD CONSTRAINT documents_requirement_check CHECK (requirement IN ('APPLICATION_FORM', 'PHOTOGRAPH', 'PAN_CARD', 'ADDRESS_PROOF',
  'SALARY_SLIPS_3M', 'ITR_1Y', 'ITR_2Y', 'BUSINESS_PROOF', 'PENSION_PROOF', 'BANK_STATEMENT_6M', 'SUPPORTING'));

-- Documents verified: as before every `required` item needs a verified document, and now each `any_of` group needs one verified
-- document for at least one of its options (checklists frozen before v10 have no groups, so they are checked exactly as before).
CREATE OR REPLACE FUNCTION applications_docs_verified_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_missing text;
BEGIN
  IF NEW.status <> 'DOCS_VERIFIED' OR OLD.status = 'DOCS_VERIFIED' THEN RETURN NEW; END IF;
  SELECT string_agg(r ->> 'code', ', ') INTO v_missing FROM jsonb_array_elements(NEW.documents_checklist -> 'required') r
   WHERE NOT EXISTS (SELECT 1 FROM documents d WHERE d.application_id = NEW.id AND d.requirement = r ->> 'code' AND d.status = 'VERIFIED');
  IF v_missing IS NOT NULL THEN
    RAISE EXCEPTION 'requirements without a verified document: %', v_missing USING ERRCODE = 'check_violation';
  END IF;
  SELECT string_agg(g ->> 'label', ', ') INTO v_missing FROM jsonb_array_elements(coalesce(NEW.documents_checklist -> 'any_of', '[]'::jsonb)) g
   WHERE NOT EXISTS (SELECT 1 FROM documents d, jsonb_array_elements(g -> 'options') o
                      WHERE d.application_id = NEW.id AND d.requirement = o ->> 'code' AND d.status = 'VERIFIED');
  IF v_missing IS NOT NULL THEN
    RAISE EXCEPTION 'no verified document for: %', v_missing USING ERRCODE = 'check_violation';
  END IF;
  IF EXISTS (SELECT 1 FROM documents WHERE application_id = NEW.id AND status IN ('UPLOADED', 'AWAITING_OCR', 'EXTRACTED', 'NEEDS_MANUAL_REVIEW')) THEN
    RAISE EXCEPTION 'every document must be verified, rejected or withdrawn first' USING ERRCODE = 'check_violation';
  END IF;
  IF EXISTS (SELECT 1 FROM discrepancies WHERE application_id = NEW.id AND status = 'OPEN') THEN
    RAISE EXCEPTION 'open discrepancies must be resolved first' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
