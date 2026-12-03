-- Income proof on the enquiry (section 4): the ITR, salary slip or bank statement is uploaded at the enquiry, read by the AI for its main
-- figures (unverified until the application), and carried into the application when the enquiry is converted, so it is not uploaded twice.

CREATE TABLE enquiry_documents (
  id                     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  enquiry_id             uuid NOT NULL REFERENCES enquiries(id),
  doc_type               text NOT NULL CHECK (doc_type IN ('ITR', 'SALARY_SLIP', 'BANK_STATEMENT')),
  original_name          text NOT NULL,
  mime_type              text NOT NULL,
  size_bytes             integer NOT NULL CHECK (size_bytes > 0),
  sha256                 text NOT NULL,
  storage_path           text NOT NULL,
  reading                jsonb,                      -- what the AI read: the main figures, with how each was read
  uploaded_by            uuid NOT NULL REFERENCES staff_profiles(user_id),
  uploaded_at            timestamptz NOT NULL DEFAULT now(),
  carried_to_document_id uuid REFERENCES documents(id) -- the application's copy, once converted
);
CREATE INDEX enquiry_documents_enquiry_idx ON enquiry_documents (enquiry_id);
CREATE TRIGGER enquiry_documents_audit AFTER INSERT OR UPDATE ON enquiry_documents FOR EACH ROW EXECUTE FUNCTION audit_row('ENQUIRY_DOCUMENT');
CREATE TRIGGER enquiry_documents_no_delete BEFORE DELETE ON enquiry_documents FOR EACH ROW EXECUTE FUNCTION audit_reject_change();

ALTER TABLE enquiry_documents ENABLE ROW LEVEL SECURITY;
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN REVOKE ALL ON enquiry_documents FROM anon; END IF;
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN REVOKE ALL ON enquiry_documents FROM authenticated; END IF;
END $$;
