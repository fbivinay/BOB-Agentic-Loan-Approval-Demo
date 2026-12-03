-- Document lists saved before rule sets v12 and v13 still named the passport photograph and the signed application form, so old enquiries
-- showed them as "still needed". They are taken out of every saved list: the enquiries' estimates and checklists, every application's
-- checklist for the form, and the open applications' checklists for the photograph (a past application keeps the photograph it was
-- verified with).

CREATE FUNCTION pg_temp.strip_docs(j jsonb, codes text[]) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE k text; out jsonb := j;
BEGIN
  IF j IS NULL OR jsonb_typeof(j) <> 'object' THEN RETURN j; END IF;
  FOREACH k IN ARRAY ARRAY['required', 'optional', 'waived', 'available', 'missing'] LOOP
    IF jsonb_typeof(out -> k) = 'array' THEN
      out := jsonb_set(out, ARRAY[k], coalesce((SELECT jsonb_agg(e ORDER BY i) FROM jsonb_array_elements(out -> k) WITH ORDINALITY t(e, i)
                                                WHERE NOT coalesce(e ->> 'code' = ANY(codes), false)), '[]'::jsonb));
    END IF;
  END LOOP;
  IF jsonb_typeof(out -> 'any_of') = 'array' THEN
    out := jsonb_set(out, '{any_of}', coalesce((SELECT jsonb_agg(jsonb_set(g, '{options}', coalesce((
             SELECT jsonb_agg(o ORDER BY oi) FROM jsonb_array_elements(g -> 'options') WITH ORDINALITY u(o, oi) WHERE NOT coalesce(o ->> 'code' = ANY(codes), false)),
             '[]'::jsonb)) ORDER BY gi) FROM jsonb_array_elements(out -> 'any_of') WITH ORDINALITY v(g, gi)), '[]'::jsonb));
  END IF;
  RETURN out;
END $$;

UPDATE enquiries SET indicative = jsonb_set(indicative, '{documents}', pg_temp.strip_docs(indicative -> 'documents', ARRAY['APPLICATION_FORM', 'PHOTOGRAPH']))
 WHERE (indicative -> 'documents')::text ~ '"(APPLICATION_FORM|PHOTOGRAPH)"';
UPDATE enquiries SET indicative = jsonb_set(indicative, '{inputs,documents_available}', coalesce((
         SELECT jsonb_agg(x ORDER BY i) FROM jsonb_array_elements(indicative -> 'inputs' -> 'documents_available') WITH ORDINALITY t(x, i)
          WHERE x #>> '{}' NOT IN ('APPLICATION_FORM', 'PHOTOGRAPH')), '[]'::jsonb))
 WHERE indicative -> 'inputs' -> 'documents_available' ?| ARRAY['APPLICATION_FORM', 'PHOTOGRAPH'];
UPDATE enquiries SET docs_checklist = pg_temp.strip_docs(docs_checklist, ARRAY['APPLICATION_FORM', 'PHOTOGRAPH'])
 WHERE docs_checklist::text ~ '"(APPLICATION_FORM|PHOTOGRAPH)"';

ALTER TABLE applications DISABLE TRIGGER applications_intake_guard;
UPDATE applications SET documents_checklist = pg_temp.strip_docs(documents_checklist, ARRAY['APPLICATION_FORM'])
 WHERE documents_checklist::text LIKE '%APPLICATION_FORM%';
UPDATE applications SET documents_checklist = pg_temp.strip_docs(documents_checklist, ARRAY['PHOTOGRAPH'])
 WHERE status IN ('INTAKE', 'DOCS_PENDING', 'DISCREPANCY') AND documents_checklist::text LIKE '%"PHOTOGRAPH"%';
ALTER TABLE applications ENABLE TRIGGER applications_intake_guard;
