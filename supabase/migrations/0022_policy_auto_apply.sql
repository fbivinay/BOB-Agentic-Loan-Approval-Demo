-- Proposals from the official policy monitor now apply themselves: the system drafts a rule set for each open proposal, runs the
-- golden cases against it and activates it only if they pass; otherwise the proposal is closed as NOT_APPLIED with the reason.
-- People no longer review proposals or rule sets in the app. Everything else holds: activation still needs passing golden cases and a
-- reason, an activated rule set stays immutable, applications in progress keep the rule set frozen at their intake, and every step is
-- audited (as SYSTEM). A short AI summary of each proposal is stored for the public policy page.

ALTER TABLE policy_change_proposals ADD COLUMN IF NOT EXISTS summary text;     -- one short line: what changed (AI, or a plain fallback)
ALTER TABLE policy_change_proposals ADD COLUMN IF NOT EXISTS apply_note text;  -- why it was not applied, or which rule set applied it

ALTER TABLE policy_change_proposals DROP CONSTRAINT IF EXISTS policy_change_proposals_status_check;
ALTER TABLE policy_change_proposals ADD CONSTRAINT policy_change_proposals_status_check
  CHECK (status IN ('OPEN', 'DRAFTED', 'ACTIVATED', 'REJECTED', 'NOT_APPLIED'));
ALTER TABLE policy_change_proposals DROP CONSTRAINT IF EXISTS decided_is_complete;
ALTER TABLE policy_change_proposals ADD CONSTRAINT decided_is_complete CHECK (status = 'OPEN' OR decided_at IS NOT NULL);

ALTER TABLE policy_activation_log ALTER COLUMN activated_by DROP NOT NULL;

CREATE OR REPLACE FUNCTION is_system_actor() RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT coalesce(nullif(current_setting('app.actor_type', true), ''), '') = 'SYSTEM'
$$;

CREATE OR REPLACE FUNCTION policy_change_proposals_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'proposals are kept' USING ERRCODE = 'insufficient_privilege'; END IF;
  IF TG_OP = 'INSERT' THEN
    IF NEW.status <> 'OPEN' THEN RAISE EXCEPTION 'a proposal starts OPEN' USING ERRCODE = 'check_violation'; END IF;
    RETURN NEW;
  END IF;
  IF (to_jsonb(NEW) - ARRAY['status', 'drafted_rule_set_id', 'decided_by', 'decided_at', 'decision_note', 'summary', 'apply_note'])
     IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['status', 'drafted_rule_set_id', 'decided_by', 'decided_at', 'decision_note', 'summary', 'apply_note']) THEN
    RAISE EXCEPTION 'a proposal''s evidence is fixed' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF NEW.status = OLD.status AND NEW.drafted_rule_set_id IS NOT DISTINCT FROM OLD.drafted_rule_set_id THEN
    IF NOT is_system_actor() THEN RAISE EXCEPTION 'only the system writes a proposal''s summary' USING ERRCODE = 'insufficient_privilege'; END IF;
    RETURN NEW;  -- the summary or note only
  END IF;
  IF OLD.status IN ('ACTIVATED', 'REJECTED', 'NOT_APPLIED') THEN RAISE EXCEPTION 'this proposal is closed' USING ERRCODE = 'check_violation'; END IF;
  IF NOT is_system_actor() AND (NEW.decided_by IS NULL OR NOT has_permission(NEW.decided_by, 'policy.activate')) THEN
    RAISE EXCEPTION 'proposals are decided by the system or a human with the policy.activate permission' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF NEW.status = 'NOT_APPLIED' AND length(btrim(coalesce(NEW.apply_note, ''))) < 10 THEN
    RAISE EXCEPTION 'a proposal that is not applied says why' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status = 'DRAFTED' AND NOT EXISTS (SELECT 1 FROM policy_rule_sets r WHERE r.id = NEW.drafted_rule_set_id AND r.status = 'DRAFT') THEN
    RAISE EXCEPTION 'a drafted proposal points at a DRAFT rule set' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status = 'ACTIVATED' AND NOT EXISTS (SELECT 1 FROM policy_rule_sets r WHERE r.id = NEW.drafted_rule_set_id AND r.status = 'ACTIVE') THEN
    RAISE EXCEPTION 'a proposal is ACTIVATED only when its rule set has been activated' USING ERRCODE = 'check_violation';
  END IF;
  NEW.decided_at := now();
  RETURN NEW;
END $$;

CREATE OR REPLACE FUNCTION policy_rule_sets_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.status <> 'DRAFT' THEN RAISE EXCEPTION 'rule sets are created as DRAFT; activation is a separate step' USING ERRCODE = 'insufficient_privilege'; END IF;
    RETURN NEW;
  END IF;
  IF OLD.status <> 'DRAFT' AND (NEW.content IS DISTINCT FROM OLD.content OR NEW.scheme IS DISTINCT FROM OLD.scheme OR NEW.version IS DISTINCT FROM OLD.version
                                OR NEW.content_sha256 IS DISTINCT FROM OLD.content_sha256) THEN
    RAISE EXCEPTION 'a rule set that has been activated is immutable' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF NEW.status = 'ACTIVE' AND OLD.status = 'DRAFT' THEN
    IF NOT (is_system_actor() AND NEW.approved_by IS NULL)
       AND (NEW.approved_by IS NULL OR NOT has_permission(NEW.approved_by, 'policy.activate')) THEN
      RAISE EXCEPTION 'activating a rule set needs the system or a human with the policy.activate permission' USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF length(btrim(coalesce(NEW.activation_reason, ''))) < 10 THEN
      RAISE EXCEPTION 'a reason of at least 10 characters is required to activate a rule set' USING ERRCODE = 'check_violation';
    END IF;
    IF coalesce(NEW.test_result ->> 'passed', 'false') <> 'true' THEN
      RAISE EXCEPTION 'the golden-case tests must pass before a rule set can be activated' USING ERRCODE = 'check_violation';
    END IF;
    NEW.approved_at := now();
    NEW.effective_from := coalesce(NEW.effective_from, now());
    UPDATE policy_rule_sets SET status = 'RETIRED' WHERE scheme = NEW.scheme AND status = 'ACTIVE' AND id <> NEW.id;
  ELSIF NEW.status IS DISTINCT FROM OLD.status AND NOT (OLD.status = 'ACTIVE' AND NEW.status = 'RETIRED') AND NOT (OLD.status = 'DRAFT' AND NEW.status = 'RETIRED') THEN
    RAISE EXCEPTION 'rule set status cannot go % -> %', OLD.status, NEW.status USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;

CREATE OR REPLACE FUNCTION policy_rule_sets_after() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_type text := CASE WHEN NEW.approved_by IS NULL THEN 'SYSTEM' ELSE 'STAFF' END;
BEGIN
  IF NEW.status = 'ACTIVE' AND OLD.status = 'DRAFT' THEN
    INSERT INTO policy_activation_log (rule_set_id, scheme, version, activated_by, activated_by_role, reason, test_result)
    VALUES (NEW.id, NEW.scheme, NEW.version, NEW.approved_by, coalesce(staff_role(NEW.approved_by), 'SYSTEM'), NEW.activation_reason, NEW.test_result);
    PERFORM audit_write(v_type, NEW.approved_by, staff_role(NEW.approved_by), 'POLICY_ACTIVATED', 'policy_rule_sets', NEW.id::text, NULL,
                        jsonb_build_object('status', 'DRAFT'), jsonb_build_object('status', 'ACTIVE', 'scheme', NEW.scheme, 'version', NEW.version), NEW.activation_reason);
  END IF;
  RETURN NULL;
END $$;

REVOKE ALL ON FUNCTION is_system_actor() FROM PUBLIC;
REVOKE ALL ON FUNCTION policy_change_proposals_guard() FROM PUBLIC;
REVOKE ALL ON FUNCTION policy_rule_sets_guard() FROM PUBLIC;
REVOKE ALL ON FUNCTION policy_rule_sets_after() FROM PUBLIC;
