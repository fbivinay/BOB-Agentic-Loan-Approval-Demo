-- ID proof: the PAN card is required, with one more of masked Aadhaar, passport or driving licence. The driving licence becomes a document
-- kind, accepted as identity and address proof in the application too.
ALTER TABLE documents DROP CONSTRAINT documents_doc_type_check;
ALTER TABLE documents ADD CONSTRAINT documents_doc_type_check CHECK (doc_type IN (
  'APPLICATION_FORM', 'PHOTOGRAPH', 'PAN_CARD', 'AADHAAR_MASKED', 'PASSPORT', 'VOTER_ID', 'DRIVING_LICENCE', 'SALARY_SLIP', 'ITR', 'BANK_STATEMENT',
  'BUSINESS_PROOF', 'PENSION_ORDER', 'EMPLOYMENT_PROOF', 'OTHER'));
ALTER TABLE enquiry_documents DROP CONSTRAINT enquiry_documents_doc_type_check;
ALTER TABLE enquiry_documents ADD CONSTRAINT enquiry_documents_doc_type_check
  CHECK (doc_type IN ('ITR', 'SALARY_SLIP', 'BANK_STATEMENT', 'PAN_CARD', 'AADHAAR_MASKED', 'PASSPORT', 'DRIVING_LICENCE'));
