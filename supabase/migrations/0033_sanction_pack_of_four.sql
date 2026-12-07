-- The sanction pack has had a fourth document (terms and conditions) since 0023, but app_transition still wanted exactly three kinds, so every
-- approval since then stopped before SANCTIONED. It now asks that the three required documents are there; more may come with them.
-- The rest of the function is unchanged.
CREATE OR REPLACE FUNCTION public.app_transition(p_app uuid, p_to text, p_expected_version integer, p_actor_type text, p_actor uuid, p_reason text DEFAULT NULL::text)
 RETURNS applications
 LANGUAGE plpgsql
AS $function$
DECLARE
  a applications;
  t status_transitions;
  v_role text;
BEGIN
  SELECT * INTO a FROM applications WHERE id = p_app FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'application not found'; END IF;
  IF a.version <> p_expected_version THEN PERFORM stale_version(); END IF;
  SELECT * INTO t FROM status_transitions WHERE from_status = a.status AND to_status = p_to;
  IF NOT FOUND THEN RAISE EXCEPTION 'transition % -> % is not allowed', a.status, p_to USING ERRCODE = 'check_violation'; END IF;

  IF p_actor_type = 'STAFF' THEN
    IF t.actors = 'SYSTEM' THEN RAISE EXCEPTION 'transition % -> % is system-only', a.status, p_to USING ERRCODE = 'insufficient_privilege'; END IF;
    IF p_actor IS NULL OR NOT has_permission(p_actor, t.permission) THEN
      RAISE EXCEPTION 'actor lacks permission % for % -> %', t.permission, a.status, p_to USING ERRCODE = 'insufficient_privilege';
    END IF;
    v_role := staff_role(p_actor);
  ELSIF p_actor_type = 'SYSTEM' THEN
    IF t.actors = 'STAFF' THEN RAISE EXCEPTION 'transition % -> % needs a human actor', a.status, p_to USING ERRCODE = 'insufficient_privilege'; END IF;
    IF p_actor IS NOT NULL THEN RAISE EXCEPTION 'system actor must not carry a user id'; END IF;
  ELSE
    RAISE EXCEPTION 'unknown actor type %', p_actor_type;
  END IF;
  IF t.needs_reason AND length(btrim(coalesce(p_reason, ''))) < 10 THEN
    RAISE EXCEPTION 'a reason of at least 10 characters is required for % -> %', a.status, p_to USING ERRCODE = 'check_violation';
  END IF;

  -- preconditions
  IF p_to IN ('APPROVED', 'DECLINED', 'RECONSIDERATION') THEN
    IF NOT EXISTS (SELECT 1 FROM decisions d WHERE d.application_id = p_app AND d.application_version = p_expected_version
                   AND d.outcome = CASE p_to WHEN 'APPROVED' THEN 'APPROVED' WHEN 'DECLINED' THEN 'DECLINED' ELSE 'REFERRED' END) THEN
      RAISE EXCEPTION 'no matching human decision recorded for % -> %', a.status, p_to USING ERRCODE = 'insufficient_privilege';
    END IF;
  ELSIF p_to = 'SANCTIONED' THEN
    IF NOT EXISTS (SELECT 1 FROM decisions d WHERE d.application_id = p_app AND d.outcome = 'APPROVED') THEN
      RAISE EXCEPTION 'sanction requires a human APPROVED decision' USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF (SELECT count(DISTINCT kind) FROM generated_documents WHERE application_id = p_app AND kind IN ('SANCTION_LETTER', 'KFS', 'EMI_SCHEDULE')) <> 3 THEN
      RAISE EXCEPTION 'sanction requires the sanction letter, KFS and EMI schedule' USING ERRCODE = 'check_violation';
    END IF;
  ELSIF p_to = 'DISBURSED' THEN
    IF NOT EXISTS (SELECT 1 FROM disbursements WHERE application_id = p_app AND status = 'RELEASED' AND released_by IS NOT NULL) THEN
      RAISE EXCEPTION 'disbursement requires a human release' USING ERRCODE = 'insufficient_privilege';
    END IF;
  ELSIF p_to = 'AI_ASSESSED' THEN
    IF a.ai_recommendation IS NULL THEN RAISE EXCEPTION 'record the assessment with app_record_assessment' USING ERRCODE = 'check_violation'; END IF;
  END IF;

  PERFORM set_config('app.in_workflow_fn', 'on', true);
  UPDATE applications SET status = p_to, version = version + 1, updated_at = now(),
         forwarded_by = CASE WHEN p_to = 'FORWARDED' THEN p_actor ELSE forwarded_by END,
         forwarded_at = CASE WHEN p_to = 'FORWARDED' THEN now() ELSE forwarded_at END
   WHERE id = p_app RETURNING * INTO a;
  PERFORM set_config('app.in_workflow_fn', 'off', true);
  PERFORM audit_write(p_actor_type, p_actor, v_role, 'STATUS_TRANSITION', 'applications', p_app::text, p_app,
                      jsonb_build_object('status', t.from_status, 'version', p_expected_version), jsonb_build_object('status', p_to, 'version', a.version), p_reason);
  RETURN a;
END $function$;
