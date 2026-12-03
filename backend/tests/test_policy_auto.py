from app import policy_auto
from app.policy import ruleset

ACTIVE = ruleset.unverified(ruleset.load().content)  # the rules before any official figure was confirmed
EV = {"url": "https://example.org/policy", "version": 3, "quote": "Minimum age 21 years", "condition": None}


def proposal(kind, value, segments=None, name="age.min_years"):
    return {"id": "p1", "kind": kind, "parameter": name, "current_value": ACTIVE["parameters"][name]["value"],
            "official_value": {"number": str(value), "printed": f"{value} years"}, "evidence": EV | {"segments": segments}}


def test_a_rule_change_sets_the_official_value_as_verified_for_every_segment():
    content, why = policy_auto.candidate(ACTIVE, proposal("RULE_CHANGE", 23))
    assert why is None
    rs = ruleset.validate(content | {"version": 99})
    assert all(rs.param("age.min_years", s).value == 23 and rs.param("age.min_years", s).confidence == "VERIFIED" for s in ruleset.SEGMENTS)
    assert content["parameters"]["age.min_years"]["source"]["proposal_id"] == "p1"
    assert ACTIVE["parameters"]["age.min_years"]["value"] == 21 and ACTIVE["parameters"]["age.min_years"]["confidence"] == "DEMO_ASSUMPTION"  # the input is not changed


def test_a_change_for_some_segments_only_overrides_those():
    content, _ = policy_auto.candidate(ACTIVE, proposal("RULE_CHANGE", 23, ["NTB_NTC"]))
    rs = ruleset.validate(content | {"version": 99})
    assert rs.param("age.min_years", "NTB_NTC").value == 23
    assert rs.param("age.min_years", "ETB_EST").value == ACTIVE["parameters"]["age.min_years"]["value"]


def test_nothing_to_change_is_reported_not_applied():
    same = ACTIVE["parameters"]["age.min_years"]["value"]
    content, _ = policy_auto.candidate(ACTIVE, proposal("VERIFY_VALUE", same))
    again, why = policy_auto.candidate(content, proposal("VERIFY_VALUE", same))
    assert again is None and "already match" in why
    assert policy_auto.candidate(ACTIVE, proposal("RULE_CHANGE", "21 to 58"))[1] == "the official figure is not a single number"


def test_the_plain_summary_says_before_and_after():
    p = proposal("RULE_CHANGE", 23)
    assert policy_auto.plain(p) == f"Age min years: {p['current_value']} to 23 years"


def test_a_figure_for_a_group_is_applied_only_to_that_groups_rule():
    from app.monitor import fact_map

    fmap = fact_map()
    age = lambda name, cond: {"parameter": name, "evidence": {"fact": "age_max_at_maturity_years", "condition": cond}}
    assert policy_auto.fits(age("age.max_at_maturity.salaried", "salaried"), fmap) is None
    assert policy_auto.fits(age("age.max_at_maturity.non_salaried", "non-salaried persons"), fmap) is None
    assert policy_auto.fits(age("age.max_at_maturity.salaried", "non-salaried persons"), fmap)  # 'salaried' inside 'non-salaried'
    assert policy_auto.fits(age("age.max_at_maturity.non_salaried", "salaried"), fmap)
    branch = {"parameter": "loan.min_amount", "evidence": {"fact": "loan_amount_min", "condition": "Metro & Urban Branch"}}
    assert policy_auto.fits(branch, fmap) == "Not applied: the official figure is only for Metro & Urban Branch"
    assert policy_auto.fits({"parameter": "age.min_years", "evidence": {"fact": "age_min_years", "condition": None}}, fmap) is None


def test_the_public_link_jumps_to_the_quoted_sentence():
    from app.routers.policy import deep_link

    u = "https://bank.example/page"
    assert deep_link(u, "84 Months") == u + "#:~:text=84%20Months"
    assert deep_link(u, "Pre-payment charges under fixed rate loan is as under: - @ 3% + GST on amount") ==         u + "#:~:text=Pre%2Dpayment%20charges%20under%20fixed%20rate,GST%20on%20amount"
    assert deep_link(u, None) == u and deep_link(None, "x") is None
