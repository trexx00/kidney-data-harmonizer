"""RxNorm lookups through RxNav, with a local SQLite cache.

Usage (from the repo root):
    python -m kidneyharm.rxnorm          # look up every distinct cleaned name
                                         # in the latest data/raw_tables run

Every RxNav response is stored in data/cache/rxnorm.sqlite exactly as returned,
keyed by endpoint + query, so no name is ever looked up twice. "No match"
answers are cached too. Failed requests (non-200) are not cached; they raise.

RxNav allows 20 requests/second without an API key; this client pauses 0.1 s
between live calls (about 10/second).

Concepts RxNorm has retired (properties.json returns nothing) are filled in
from historystatus.json, so obsolete brands still roll up to ingredients.

This module only records facts (exact ID, approximate candidate and score,
concept type and status, ingredients). Deciding which match tier applies is in
matching.py.
"""

import json
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
CACHE_PATH = ROOT / "data" / "cache" / "rxnorm.sqlite"
BASE_URL = "https://rxnav.nlm.nih.gov/REST"
PAUSE_SECONDS = 0.1
TIMEOUT = 30


class RxNormClient:
    def __init__(self, cache_path: Path = CACHE_PATH, offline: bool = False):
        """offline=True never calls the API: a name missing from the cache raises.
        Tests use this with a small fixture cache."""
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(cache_path)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS responses ("
            " endpoint TEXT, query TEXT, body TEXT, fetched_at TEXT,"
            " PRIMARY KEY (endpoint, query))"
        )
        self.offline = offline
        self.live_calls = 0

    # --- raw access ----------------------------------------------------------

    def get(self, endpoint: str, **params) -> dict:
        """GET BASE_URL/endpoint, from the cache when possible."""
        query = json.dumps(params, sort_keys=True)
        row = self.db.execute(
            "SELECT body FROM responses WHERE endpoint = ? AND query = ?", (endpoint, query)
        ).fetchone()
        if row:
            return json.loads(row[0])
        if self.offline:
            raise LookupError(f"not in cache (offline): {endpoint} {query}")
        r = requests.get(f"{BASE_URL}/{endpoint}", params=params, timeout=TIMEOUT)
        self.live_calls += 1
        time.sleep(PAUSE_SECONDS)
        r.raise_for_status()
        self.db.execute(
            "INSERT INTO responses VALUES (?, ?, ?, ?)",
            (endpoint, query, r.text, datetime.now(timezone.utc).isoformat(timespec="seconds")),
        )
        self.db.commit()
        return r.json()

    # --- the RxNav calls the guide uses ---------------------------------------

    def exact(self, name: str) -> str | None:
        """rxcui.json?name=<name>: the concept ID for an exact (normalized) name match."""
        ids = self.get("rxcui.json", name=name).get("idGroup", {}).get("rxnormId", [])
        return ids[0] if ids else None

    def approximate(self, name: str) -> dict | None:
        """approximateTerm.json?term=<name>&maxEntries=1: the top candidate and its score."""
        group = self.get("approximateTerm.json", term=name, maxEntries=1).get("approximateGroup", {})
        candidates = group.get("candidate", [])
        if not candidates:
            return None
        top = candidates[0]
        return {"rxcui": top["rxcui"], "score": float(top["score"])}

    def properties(self, rxcui: str) -> dict:
        """rxcui/<id>/properties.json: the concept's name and term type (IN, BN, PIN, MIN, ...)."""
        props = self.get(f"rxcui/{rxcui}/properties.json").get("properties") or {}
        return {"name": props.get("name"), "tty": props.get("tty")}

    def ingredients(self, rxcui: str) -> list[dict]:
        """rxcui/<id>/related.json?tty=IN: the active ingredient(s), so brands and
        salts roll up to the ingredient. A combination returns several."""
        groups = self.get(f"rxcui/{rxcui}/related.json", tty="IN").get("relatedGroup", {})
        return [
            {"rxcui": c["rxcui"], "name": c["name"]}
            for g in groups.get("conceptGroup", [])
            for c in g.get("conceptProperties", [])
        ]

    def history(self, rxcui: str) -> dict:
        """rxcui/<id>/historystatus.json: for concepts properties.json no longer
        returns. Retired brands like Lortab (status Obsolete) still list their
        ingredients here; a Remapped concept points to its replacement ID(s)."""
        h = self.get(f"rxcui/{rxcui}/historystatus.json").get("rxcuiStatusHistory") or {}
        attrs = h.get("attributes") or {}
        derived = h.get("derivedConcepts") or {}
        name = attrs.get("name") or None
        return {
            "status": (h.get("metaData") or {}).get("status"),
            # NLM may not republish names from licensed sources (MMSL): placeholder only
            "name": None if name == "PROPRIETARY" else name,
            "tty": attrs.get("tty") or None,
            "ingredients": [
                {"rxcui": c["ingredientRxcui"], "name": c["ingredientName"]}
                for c in derived.get("ingredientConcept") or []
            ],
            "remapped_to": [c["remappedRxCui"] for c in derived.get("remappedConcept") or []],
        }

    # --- one record per cleaned name -------------------------------------------

    def lookup(self, name: str) -> dict:
        """Everything Step 3 needs to choose a tier for one cleaned name."""
        result = {"name": name, "exact_rxcui": self.exact(name), "approx_rxcui": None,
                  "approx_score": None, "concept": None, "ingredients": []}
        rxcui = result["exact_rxcui"]
        if rxcui is None:
            approx = self.approximate(name)
            if approx:
                result["approx_rxcui"], result["approx_score"] = approx["rxcui"], approx["score"]
                rxcui = approx["rxcui"]
        if rxcui:
            concept = self.properties(rxcui)
            if concept["tty"]:                       # a concept RxNorm currently uses
                result["concept"] = {**concept, "status": "Active"}
                result["ingredients"] = self.ingredients(rxcui)
            else:                                    # retired: fall back to its history
                h = self.history(rxcui)
                result["concept"] = {"name": h["name"], "tty": h["tty"], "status": h["status"]}
                ingredients = h["ingredients"]
                if not ingredients:
                    ingredients = [i for new in h["remapped_to"] for i in self.ingredients(new)]
                result["ingredients"] = list({i["rxcui"]: i for i in ingredients}.values())
        return result


def names_to_look_up(run_dir: Path) -> list[str]:
    """Distinct cleaned names from the raw tables: FAERS drugs and DRUG/BIOLOGICAL
    trial interventions, plus bracket fallbacks and combination parts."""
    import pandas as pd

    from kidneyharm.normalize import bracketed_text, clean_drug_name, split_combination

    drugs = pd.read_parquet(run_dir / "faers_drugs.parquet", columns=["medicinalproduct"])
    trials = pd.read_parquet(run_dir / "ctgov_interventions.parquet", columns=["type", "name"])
    raw = pd.concat([
        drugs["medicinalproduct"],
        trials.loc[trials["type"].isin(["DRUG", "BIOLOGICAL"]), "name"],
    ]).dropna().drop_duplicates()

    names = set()
    for value in raw:
        clean = clean_drug_name(value)
        names.update(split_combination(clean))
        if clean:
            names.add(clean)
        names.update(bracketed_text(value))
    return sorted(names)


def main() -> None:
    from kidneyharm.flatten import TABLES_DIR

    run_dir = sorted(p for p in TABLES_DIR.iterdir() if p.is_dir())[-1]
    names = names_to_look_up(run_dir)
    client = RxNormClient()
    print(f"run: {run_dir.name} | distinct names to look up: {len(names)}", flush=True)

    exact = approx = none = 0
    statuses: dict[str, int] = {}
    for i, name in enumerate(names, 1):
        result = client.lookup(name)
        exact += result["exact_rxcui"] is not None
        approx += result["exact_rxcui"] is None and result["approx_rxcui"] is not None
        none += result["exact_rxcui"] is None and result["approx_rxcui"] is None
        if result["concept"]:
            status = result["concept"]["status"] or "(none)"
            statuses[status] = statuses.get(status, 0) + 1
        if i % 100 == 0 or i == len(names):
            print(f"  {i}/{len(names)} names, {client.live_calls} live calls", flush=True)
    print(f"exact: {exact} | approximate only: {approx} | nothing: {none}")
    print("concept status: " + " | ".join(f"{k}: {v}" for k, v in sorted(statuses.items())))
    print(f"cache: {CACHE_PATH.relative_to(ROOT)}")


if __name__ == "__main__":
    sys.exit(main())
