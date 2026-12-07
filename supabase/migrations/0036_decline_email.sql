-- The customer is told by email when a manager declines the loan, as they are when it is approved.
ALTER TABLE email_outbox DROP CONSTRAINT email_outbox_kind_check;
ALTER TABLE email_outbox ADD CONSTRAINT email_outbox_kind_check CHECK (kind IN ('APPROVAL', 'DECLINE', 'DISBURSEMENT_CONFIRMATION'));

CREATE OR REPLACE FUNCTION email_outbox_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'outbox rows are kept as the record of what was sent' USING ERRCODE = 'insufficient_privilege'; END IF;
  IF TG_OP = 'UPDATE' AND (NEW.application_id IS DISTINCT FROM OLD.application_id OR NEW.kind IS DISTINCT FROM OLD.kind
                           OR NEW.attachment_ids IS DISTINCT FROM OLD.attachment_ids OR NEW.subject IS DISTINCT FROM OLD.subject) THEN
    RAISE EXCEPTION 'an email''s application, kind, subject and attachments are fixed once queued' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF NEW.kind = 'APPROVAL' AND NOT EXISTS (SELECT 1 FROM decisions d WHERE d.application_id = NEW.application_id AND d.outcome = 'APPROVED') THEN
    RAISE EXCEPTION 'an approval email needs a human APPROVED decision' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF NEW.kind = 'DECLINE' AND NOT EXISTS (SELECT 1 FROM decisions d WHERE d.application_id = NEW.application_id AND d.outcome = 'DECLINED') THEN
    RAISE EXCEPTION 'a decline email needs a human DECLINED decision' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF NEW.kind = 'DISBURSEMENT_CONFIRMATION' AND NOT EXISTS (SELECT 1 FROM disbursements x WHERE x.application_id = NEW.application_id AND x.status = 'RELEASED') THEN
    RAISE EXCEPTION 'a disbursement confirmation needs a released disbursement' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF EXISTS (SELECT 1 FROM unnest(NEW.attachment_ids) x WHERE NOT EXISTS (SELECT 1 FROM generated_documents g WHERE g.id = x AND g.application_id = NEW.application_id)) THEN
    RAISE EXCEPTION 'an email may attach only this application''s own generated documents' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;

REVOKE ALL ON FUNCTION email_outbox_guard() FROM PUBLIC, anon, authenticated;
