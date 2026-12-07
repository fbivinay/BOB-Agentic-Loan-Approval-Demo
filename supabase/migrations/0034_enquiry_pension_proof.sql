-- A pensioner's pension payment order is uploaded at the enquiry, with the other income proof.
ALTER TABLE enquiry_documents DROP CONSTRAINT enquiry_documents_doc_type_check;
ALTER TABLE enquiry_documents ADD CONSTRAINT enquiry_documents_doc_type_check
  CHECK (doc_type IN ('ITR', 'SALARY_SLIP', 'BANK_STATEMENT', 'PAN_CARD', 'AADHAAR_MASKED', 'PASSPORT', 'DRIVING_LICENCE', 'PENSION_ORDER'));
