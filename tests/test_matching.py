"""Tier logic (docs/MATCHING_RULES.md) on real cached RxNav responses.
Each case is one of the documented examples; none calls the live API."""

import pytest
from pydantic import ValidationError

from kidneyharm import matching
from kidneyharm.matching import match_clean_name, match_raw_name


@pytest.mark.parametrize("raw, method, rxcui, ingredients", [
    # tier 1: the cleaned name is an RxNorm ingredient
    ("FUROSEMIDE.", "ingredient_exact", "4603", ["furosemide"]),
    # tier 2: exact match on a brand, rolled up to the ingredient
    ("JANUVIA", "rxnorm_exact", "638596", ["sitagliptin"]),
    # tier 2: exact match on a salt (PIN), not tier 1
    ("METFORMIN HYDROCHLORIDE.", "rxnorm_exact", "235743", ["metformin"]),
    # tier 3: approximate match above the threshold (score 13.8)
    ("SANDIMMUN", "rxnorm_approx", "202816", ["cyclosporine"]),
])
def test_tiers(rxnorm_client, raw, method, rxcui, ingredients):
    m = match_raw_name(raw, rxnorm_client)
    assert m["reason_code"] is None
    assert m["match_method"] == method
    assert m["match_confidence"] == matching.CONFIDENCE[method]
    assert m["drug_rxcui"] == rxcui
    assert m["ingredient_names"] == ingredients


def test_tier_order_ingredient_beats_exact(rxnorm_client):
    # furosemide also is an exact match; tier 1 must win
    assert match_clean_name("furosemide", rxnorm_client)["match_method"] == "ingredient_exact"


def test_approx_score_is_kept_only_for_tier_3(rxnorm_client):
    assert match_raw_name("SANDIMMUN", rxnorm_client)["approx_score"] == pytest.approx(13.80, abs=0.01)
    assert match_raw_name("JANUVIA", rxnorm_client)["approx_score"] is None


def test_approx_below_threshold_is_rejected(rxnorm_client, monkeypatch):
    # inexium -> Nexium scores 8.26: correct, but under the threshold of 12
    assert match_clean_name("inexium", rxnorm_client) is None
    monkeypatch.setattr(matching, "APPROX_MIN_SCORE", 8.0)
    assert match_clean_name("inexium", rxnorm_client)["match_method"] == "rxnorm_approx"


def test_bracket_fallback(rxnorm_client):
    # the brand fails, the generic in brackets matches through tier 2
    m = match_raw_name("INEXIUM [ESOMEPRAZOLE SODIUM]", rxnorm_client)
    assert m["drug_name_clean"] == "inexium"
    assert m["matched_on"] == "esomeprazole sodium"
    assert m["match_method"] == "rxnorm_exact"
    assert m["ingredient_names"] == ["esomeprazole"]


@pytest.mark.parametrize("raw, why", [
    ("LASILIX", "no candidate at all"),
    ("PEPCID AC", "candidate is PROPRIETARY / NotCurrent, no ingredients"),
    ("LORTAB", "retired brand with ingredients, but approximate score 8.37 < 12"),
    ("HYDROCODONE BITARTRATE AND ACETAMINOPHEN", "combination: whole string has no usable candidate"),
])
def test_unknown_drug(rxnorm_client, raw, why):
    m = match_raw_name(raw, rxnorm_client)
    assert m["reason_code"] == "UNKNOWN_DRUG", why
    assert m["matched_on"] is None and "drug_rxcui" not in m


def test_nothing_left_after_cleaning(rxnorm_client):
    m = match_raw_name("(UNSPECIFIED)", rxnorm_client)
    assert m == {"drug_name_clean": None, "matched_on": None, "reason_code": "UNKNOWN_DRUG"}


@pytest.mark.parametrize("separator", [" / ", " ; ", "\\"])
def test_approximate_combination_is_rejected_even_with_bracket_fallback(rxnorm_client, separator):
    class Client:
        def lookup(self, name):
            if name == "furosemide":
                return rxnorm_client.lookup(name)
            return {"concept": {"name": "leflunomide", "tty": "IN", "status": "Active"},
                    "ingredients": [{"rxcui": "27169", "name": "leflunomide"}],
                    "exact_rxcui": None, "approx_rxcui": "27169", "approx_score": 13.49}

    raw = f"leflunomide{separator}prednisone{separator}d [FUROSEMIDE]"
    assert match_raw_name(raw, Client())["reason_code"] == "UNKNOWN_DRUG"


def test_exact_combination_still_matches():
    class Client:
        def lookup(self, name):
            return {"concept": {"name": name, "tty": "MIN", "status": "Active"},
                    "ingredients": [{"rxcui": "1", "name": "a"}, {"rxcui": "2", "name": "b"}],
                    "exact_rxcui": "3", "approx_rxcui": None, "approx_score": None}

    assert match_raw_name("a / b", Client())["ingredient_names"] == ["a", "b"]


def test_bracket_only_name_validates(rxnorm_client):
    from kidneyharm.schema import MatchedReportedDrug

    match = match_raw_name("[FUROSEMIDE]", rxnorm_client)
    assert match.pop("reason_code") is None
    row = MatchedReportedDrug(
        source="openfda", source_record_id="1", retrieved_at="2026-12-02T06:39:48Z",
        run_id="r", transform_version="0.1.0", safetyreportid="1",
        drug_name_raw="[FUROSEMIDE]", drug_role="suspect", **match,
    )
    assert row.drug_name_clean is None
    assert row.matched_on == "furosemide"
    with pytest.raises(ValidationError) as exc:
        MatchedReportedDrug(**row.model_dump(exclude={"matched_on"}))
    assert "matched_on" in str(exc.value)
