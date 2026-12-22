"""Ordered matching rules: cleaned drug name -> RxNorm concept.

See docs/MATCHING_RULES.md for the rules, the threshold evidence and examples.
Tiers are tried in order and the first that applies wins:

  1. ingredient_exact  exact match, and the concept is an ingredient (IN) whose
                       name equals the cleaned name
  2. rxnorm_exact      any other exact match (brand, salt, combination, ...)
  3. rxnorm_approx     single-component approximate match with score >= APPROX_MIN_SCORE
  -  no match          UNKNOWN_DRUG (quarantined in Step 4)

Every tier also requires at least one ingredient, because ingredients are what
link a drug across the two sources. If the cleaned name gets no match, the
generic names FAERS puts in brackets ('INEXIUM [ESOMEPRAZOLE SODIUM]') are
tried next, through the same tiers, unless the cleaned name is a combination.

This module only reads RxNorm facts through RxNormClient.lookup(); it never
decides anything from the raw API responses directly.
"""

import sys

from kidneyharm.normalize import bracketed_text, clean_drug_name, split_combination
from kidneyharm.rxnorm import RxNormClient

# Chosen from the hand-labelled sample in docs/approx_sample_labelled.csv:
# 16/17 labelled matches scoring >= 12 were correct; below 12, 12/22.
APPROX_MIN_SCORE = 12.0

# Fixed per tier. An ordering of how much to trust each method, not a
# probability: RxNav's approximate score is not calibrated.
CONFIDENCE = {"ingredient_exact": 1.0, "rxnorm_exact": 0.95, "rxnorm_approx": 0.8}

UNKNOWN_DRUG = "UNKNOWN_DRUG"


def _is_combination(name: str | None) -> bool:
    return bool(name and (len(split_combination(name)) > 1 or ";" in name or "\\" in name))


def match_clean_name(name: str, client: RxNormClient) -> dict | None:
    """Apply the tiers to one cleaned name. Returns the match, or None."""
    r = client.lookup(name)
    concept = r["concept"]
    if not concept or not r["ingredients"]:
        return None

    if r["exact_rxcui"]:
        is_ingredient = concept["tty"] == "IN" and (concept["name"] or "").lower() == name
        method, rxcui = ("ingredient_exact" if is_ingredient else "rxnorm_exact"), r["exact_rxcui"]
    elif (not _is_combination(name)
          and r["approx_score"] is not None and r["approx_score"] >= APPROX_MIN_SCORE):
        method, rxcui = "rxnorm_approx", r["approx_rxcui"]
    else:
        return None

    return {
        "drug_rxcui": rxcui,
        "match_method": method,
        "match_confidence": CONFIDENCE[method],
        "approx_score": r["approx_score"],
        "rxnorm_name": concept["name"],
        "rxnorm_tty": concept["tty"],
        "rxnorm_status": concept["status"],
        "ingredient_rxcuis": [i["rxcui"] for i in r["ingredients"]],
        "ingredient_names": [i["name"] for i in r["ingredients"]],
    }


def match_raw_name(raw: str | None, client: RxNormClient) -> dict:
    """Clean a raw name and match it: the cleaned name first, then bracket text.

    Always returns a dict with drug_name_clean and matched_on (the string that
    matched, or None). On no match, reason_code is UNKNOWN_DRUG and the match
    fields are absent."""
    clean = clean_drug_name(raw)
    candidates = [clean]
    if not _is_combination(clean):
        candidates.extend(bracketed_text(raw))
    for candidate in candidates:
        if candidate:
            match = match_clean_name(candidate, client)
            if match:
                return {"drug_name_clean": clean, "matched_on": candidate, "reason_code": None, **match}
    return {"drug_name_clean": clean, "matched_on": None, "reason_code": UNKNOWN_DRUG}


def main() -> None:
    """Tier counts over the distinct raw drug names of the latest run (cache only)."""
    import pandas as pd

    from kidneyharm.flatten import TABLES_DIR

    run_dir = sorted(p for p in TABLES_DIR.iterdir() if p.is_dir())[-1]
    drugs = pd.read_parquet(run_dir / "faers_drugs.parquet", columns=["medicinalproduct"])
    trials = pd.read_parquet(run_dir / "ctgov_interventions.parquet", columns=["type", "name"])
    raw = pd.concat([
        drugs["medicinalproduct"],
        trials.loc[trials["type"].isin(["DRUG", "BIOLOGICAL"]), "name"],
    ]).dropna().drop_duplicates()

    client = RxNormClient(offline=True)
    results = pd.DataFrame([match_raw_name(v, client) for v in raw])
    outcome = results["match_method"].fillna(results["reason_code"])
    print(f"run: {run_dir.name} | distinct raw names: {len(raw)}")
    print(outcome.value_counts().to_string())
    via_bracket = results["matched_on"].notna() & (results["matched_on"] != results["drug_name_clean"])
    print(f"matched through bracket text: {via_bracket.sum()}")


if __name__ == "__main__":
    sys.exit(main())
