-- The loan that goes ahead is the one the customer asked for, not the smaller one the engine recommends. A human may approve up to the
-- requested amount (and never above the scheme's largest loan); above the recommended amount only with a written reason.
-- A Branch Manager's recorded change of terms carries its own reason.

CREATE OR REPLACE FUNCTION terms_within_limits(p_app uuid, p_amount numeric, p_rate integer, p_tenure integer) RETURNS text LANGUAGE plpgsql STABLE AS $$
DECLARE v_cap numeric; v_basis text := 'eligible';
BEGIN
  SELECT amount INTO v_cap FROM application_terms WHERE application_id = p_app AND kind = 'ELIGIBLE' ORDER BY seq DESC LIMIT 1;
  IF v_cap IS NULL THEN
    SELECT requested_amount INTO v_cap FROM applications WHERE id = p_app;
    v_basis := 'requested';
  END IF;
  IF p_amount IS NULL OR p_rate IS NULL OR p_tenure IS NULL THEN RETURN 'amount, rate and tenure are all required'; END IF;
  IF p_amount <= 0 THEN RETURN 'amount must be positive'; END IF;
  -- the customer may be given what they asked for, up to the scheme's largest loan, even when the engine recommends less
  SELECT greatest(v_cap * demo_limit('terms.max_pct_of_eligible') / 100,
                  least(a.requested_amount, (SELECT (r.content #>> '{parameters,loan.max_amount,value}')::numeric FROM policy_rule_sets r WHERE r.id = a.policy_rule_set_id)))
    INTO v_cap FROM applications a WHERE a.id = p_app;
  IF p_amount > v_cap THEN RETURN format('amount exceeds the %s cap', v_basis); END IF;
  IF p_rate < demo_limit('terms.rate_min_bp') OR p_rate > demo_limit('terms.rate_max_bp') THEN RETURN 'rate is outside the configured band'; END IF;
  IF p_tenure < demo_limit('terms.tenure_min_months') OR p_tenure > demo_limit('terms.tenure_max_months') THEN RETURN 'tenure is outside the configured range'; END IF;
  RETURN NULL;
END $$;

CREATE OR REPLACE FUNCTION application_terms_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_problem text; v_eligible numeric;
BEGIN
  IF NEW.kind = 'ELIGIBLE' THEN
    IF NEW.policy_rule_set_id IS NULL THEN RAISE EXCEPTION 'eligible terms must cite the policy rule set they were computed under' USING ERRCODE = 'check_violation'; END IF;
    IF NEW.created_by IS NOT NULL OR current_setting('app.actor_type', true) IS DISTINCT FROM 'SYSTEM' THEN
      RAISE EXCEPTION 'eligible terms are computed by the policy engine, not entered by a person' USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM applications a WHERE a.id = NEW.application_id AND a.status = 'DOCS_VERIFIED') THEN
      RAISE EXCEPTION 'eligible terms are recorded only with an assessment of a documents-verified application' USING ERRCODE = 'check_violation';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM agent_runs r
                   WHERE r.application_id = NEW.application_id AND r.graph = 'ASSESSMENT' AND r.status = 'DONE' AND r.policy_rule_set_id = NEW.policy_rule_set_id
                     AND (r.output #>> '{assessment,figures,recommended_amount}')::numeric = NEW.amount
                     AND (r.output #>> '{assessment,figures,indicative_rate_bp}')::integer = NEW.rate_bp
                     AND (r.output #>> '{assessment,figures,recommended_tenure_months}')::integer = NEW.tenure_months) THEN
      RAISE EXCEPTION 'eligible terms must match a finished assessment run for this application' USING ERRCODE = 'check_violation';
    END IF;
  ELSIF NEW.kind = 'REQUESTED' THEN
    IF NEW.created_by IS NULL OR NOT has_permission(NEW.created_by, 'application.intake') THEN
      RAISE EXCEPTION 'requested terms are entered by a Loan Officer' USING ERRCODE = 'insufficient_privilege';
    END IF;
  ELSE  -- APPROVED: human only, inside demo limits, tied to a human decision or a recorded term change
    IF NEW.created_by IS NULL OR NOT has_permission(NEW.created_by, 'decision.make') THEN
      RAISE EXCEPTION 'approved terms can only be set by a human reviewer' USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NOT (EXISTS (SELECT 1 FROM decisions d WHERE d.id = NEW.decision_id AND d.application_id = NEW.application_id AND d.outcome = 'APPROVED' AND d.decided_by = NEW.created_by)
         OR EXISTS (SELECT 1 FROM term_changes c WHERE c.id = NEW.term_change_id AND c.application_id = NEW.application_id AND c.changed_by = NEW.created_by)) THEN
      RAISE EXCEPTION 'approved terms must reference the approving decision or a recorded term change' USING ERRCODE = 'insufficient_privilege';
    END IF;
    v_problem := terms_within_limits(NEW.application_id, NEW.amount, NEW.rate_bp, NEW.tenure_months);
    IF v_problem IS NOT NULL THEN RAISE EXCEPTION 'approved terms rejected: %', v_problem USING ERRCODE = 'check_violation'; END IF;
    SELECT amount INTO v_eligible FROM application_terms WHERE application_id = NEW.application_id AND kind = 'ELIGIBLE' ORDER BY seq DESC LIMIT 1;
    IF NEW.amount > v_eligible AND NEW.term_change_id IS NULL
       AND NOT EXISTS (SELECT 1 FROM decisions d WHERE d.id = NEW.decision_id AND length(btrim(coalesce(d.reason, ''))) >= 10) THEN
      RAISE EXCEPTION 'a written reason of at least 10 characters is required to approve more than the recommended amount' USING ERRCODE = 'check_violation';
    END IF;
  END IF;
  RETURN NEW;
END $$;

REVOKE ALL ON FUNCTION terms_within_limits(uuid, numeric, integer, integer) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION application_terms_guard() FROM PUBLIC, anon, authenticated;
