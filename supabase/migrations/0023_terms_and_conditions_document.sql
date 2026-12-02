-- A fourth loan document: the terms and conditions, generated with the sanction pack and attached (with the other three) to the
-- disbursement confirmation as well as the approval email.
ALTER TABLE generated_documents DROP CONSTRAINT IF EXISTS generated_documents_kind_check;
ALTER TABLE generated_documents ADD CONSTRAINT generated_documents_kind_check
  CHECK (kind IN ('SANCTION_LETTER', 'KFS', 'EMI_SCHEDULE', 'TERMS_AND_CONDITIONS'));
