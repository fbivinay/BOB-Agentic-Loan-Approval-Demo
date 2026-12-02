"""Proposals from the official policy monitor apply themselves (migration 0022).

summarise   each proposal gets one short line saying what changed: written by Gemini from the proposal's own fields, or a plain
            "parameter: before -> after" line when Gemini is not configured, over budget or fails.
apply_open  each OPEN proposal, oldest first, becomes a candidate rule set (the active one with that single change). The golden cases run
            against it; if they pass it is activated as SYSTEM and the proposal is ACTIVATED, otherwise the proposal is NOT_APPLIED with
            the reason. New applications use the new rules from their intake; applications in progress keep theirs.
"""

import copy
import hashlib
import json
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, Field

from app.db import staff_tx
from app.policy import golden, ruleset

SCHEME = "baroda_personal_loan"


class Summary(BaseModel):
    summary: str = Field(description="at most 14 words, plain English, e.g. 'Maximum tenure for salaried borrowers raised to 84 months'")


def plain(p: dict) -> str:
    name = p["parameter"].replace(".", " ").replace("_", " ")
    before, after = p["current_value"], (p["official_value"] or {}).get("printed") or (p["official_value"] or {}).get("number")
    if p["kind"] == "VERIFY_VALUE":
        return f"{name[0].upper()}{name[1:]} {before} confirmed by the official source"
    return f"{name[0].upper()}{name[1:]}: {before} to {after}"


def _prompt(p: dict) -> str:
    ev = p["evidence"]
    return ("Write one short line (at most 14 words) for a public table of lending-policy updates, saying what this change means. "
            "No preamble, no quotes, no jargon.\n"
            f"Rule parameter: {p['parameter']}\nCurrent value in our rules: {p['current_value']}\n"
            f"Official value: {(p['official_value'] or {}).get('printed')}\nApplies to: {ev.get('condition') or 'everyone'}\n"
            f"Kind: {'the official source confirms our value' if p['kind'] == 'VERIFY_VALUE' else 'the official source states a different value'}\n"
            f"Official sentence: {ev.get('quote', '')[:600]}")


def summarise(conn, deps) -> int:
    """Fills the summary of every proposal that has none. Returns how many were written."""
    rows = conn.execute("SELECT * FROM policy_change_proposals WHERE summary IS NULL ORDER BY created_at").fetchall()
    for p in rows:
        text = None
        if deps.gemini is not None and conn.execute("SELECT take_budget('gemini', %s) AS ok", (deps.gemini_cap,)).fetchone()["ok"]:
            try:
                text = " ".join(deps.gemini.generate(_prompt(p), Summary).summary.split())[:160] or None
            except Exception:  # noqa: BLE001  the plain line is used instead
                text = None
        with staff_tx(conn, actor_type="SYSTEM"):
            conn.execute("UPDATE policy_change_proposals SET summary = %s WHERE id = %s", (text or plain(p), p["id"]))
    return len(rows)


def _number(current: object, official: str):
    d = Decimal(str(official))
    return int(d) if isinstance(current, int) and d == d.to_integral_value() else float(d)


def candidate(active: dict, p: dict) -> tuple[dict | None, str | None]:
    """(content, None), or (None, why) when there is nothing to change."""
    content = copy.deepcopy(active)
    name, ev = p["parameter"], p["evidence"]
    if name not in content["parameters"]:
        return None, f"{name} is not a parameter of the current rules"
    segs = list(ev.get("segments") or ruleset.SEGMENTS)
    rs = ruleset.validate(active)
    try:
        value = _number(rs.param(name, segs[0]).value, p["official_value"]["number"]) if p["kind"] == "RULE_CHANGE" else None
    except (InvalidOperation, KeyError, TypeError, ValueError):
        return None, "the official figure is not a single number"
    changed = False
    for seg in segs:
        cur = rs.param(name, seg)
        new_value = cur.value if value is None else value
        if cur.value == new_value and cur.confidence == "VERIFIED":
            continue
        base = content.get("segment_overrides", {}).get(seg, {}).get(name) or content["parameters"][name]
        entry = {**base, "value": new_value, "confidence": "VERIFIED",
                 "source": {"url": ev["url"], "version": ev["version"], "quote": ev["quote"][:500], "condition": ev.get("condition"), "proposal_id": str(p["id"])}}
        if len(segs) == len(ruleset.SEGMENTS):
            content["parameters"][name] = entry
            for over in content.get("segment_overrides", {}).values():
                over.pop(name, None)  # one value for every segment
        else:
            content.setdefault("segment_overrides", {}).setdefault(seg, {})[name] = entry
        changed = True
    return (content, None) if changed else (None, "the rules already match the official source")


def fits(p: dict, fmap: dict) -> str | None:
    """None when the official figure is for everyone, or for exactly the group this parameter covers (the human-maintained fact map's
    when/unless); otherwise why it may not be applied. A figure for a group the rules cannot express (e.g. metro branches) is never applied."""
    from app.monitor import squash

    ev = p["evidence"]
    cond = squash(ev.get("condition"))
    if not cond:
        return None
    spec = next((e for e in fmap.get(ev.get("fact"), {}).get("params", []) if isinstance(e, dict) and e["name"] == p["parameter"]), None)
    if spec and any(w in cond for w in spec.get("when", [])) and not any(u in cond for u in spec.get("unless", [])):
        return None
    return f"Not applied: the official figure is only for {ev['condition']}"[:300]


def _close(conn, pid, note: str) -> None:
    with staff_tx(conn, actor_type="SYSTEM"):
        conn.execute("UPDATE policy_change_proposals SET status = 'NOT_APPLIED', apply_note = %s WHERE id = %s", (note[:300], pid))


def apply_open(conn) -> list[dict]:
    """Applies every OPEN proposal that passes the golden cases, one rule set each. Returns what happened to each."""
    from app.monitor import fact_map

    out, fmap = [], fact_map()
    rows = conn.execute("SELECT * FROM policy_change_proposals WHERE status = 'OPEN' ORDER BY created_at").fetchall()
    # two open proposals that state different figures for the same rule: neither is applied
    figures: dict = {}
    for p in rows:
        if fits(p, fmap) is None:
            figures.setdefault(p["parameter"], set()).add(str((p["official_value"] or {}).get("number")))
    for p in rows:
        active = conn.execute("SELECT * FROM policy_rule_sets WHERE scheme = %s AND status = 'ACTIVE'", (SCHEME,)).fetchone()
        why = fits(p, fmap) or (f"Not applied: the official sources give different figures for this rule ({', '.join(sorted(figures[p['parameter']]))})"
                                if len(figures.get(p["parameter"], ())) > 1 else None)
        content, why = (None, why) if why else candidate(active["content"], p)
        if content is None:
            _close(conn, p["id"], why)
            out.append({"id": str(p["id"]), "status": "NOT_APPLIED", "note": why})
            continue
        version = conn.execute("SELECT coalesce(max(version), 0) + 1 AS v FROM policy_rule_sets WHERE scheme = %s", (SCHEME,)).fetchone()["v"]
        content["version"] = version
        result = golden.run(content)
        if not result.get("passed"):
            bad = [c["case"] for c in result.get("cases", []) if not c["passed"]][:3]
            why = (f"Not applied: the test cases failed ({', '.join(bad)})" if bad
                   else "Not applied: the official source quotes too little to confirm the figure" if "quote" in str(result.get("schema"))
                   else "Not applied: the change failed the rule checks")
            _close(conn, p["id"], why)
            out.append({"id": str(p["id"]), "status": "NOT_APPLIED", "note": why})
            continue
        sha = hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        reason = f"Applied automatically from the official source ({p['parameter']}); the test cases passed."
        with staff_tx(conn, actor_type="SYSTEM"):
            rs_id = conn.execute("INSERT INTO policy_rule_sets (scheme, version, content, content_sha256, source_references, test_result) "
                                 "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                                 (SCHEME, version, json.dumps(content), sha, json.dumps([{"proposal_id": str(p["id"]), "url": p["evidence"]["url"],
                                                                                         "version": p["evidence"]["version"]}]), json.dumps(result))).fetchone()["id"]
            conn.execute("UPDATE policy_change_proposals SET status = 'DRAFTED', drafted_rule_set_id = %s WHERE id = %s", (rs_id, p["id"]))
            conn.execute("UPDATE policy_rule_sets SET status = 'ACTIVE', activation_reason = %s WHERE id = %s", (reason, rs_id))
            conn.execute("UPDATE policy_change_proposals SET status = 'ACTIVATED', apply_note = %s WHERE id = %s", (f"Applied in rule set {version}", p["id"]))
        out.append({"id": str(p["id"]), "status": "ACTIVATED", "version": version})
    return out
