-- The PAN card and masked Aadhaar can be uploaded at the enquiry too, so a name, date of birth or PAN that differs from the customer's
-- shows before the application is created.
ALTER TABLE enquiry_documents DROP CONSTRAINT enquiry_documents_doc_type_check;
ALTER TABLE enquiry_documents ADD CONSTRAINT enquiry_documents_doc_type_check
  CHECK (doc_type IN ('ITR', 'SALARY_SLIP', 'BANK_STATEMENT', 'PAN_CARD', 'AADHAAR_MASKED'));
