"""Draw a stratified sample of approximate-only RxNorm matches for hand labelling.

Usage (from the repo root, after `python -m kidneyharm.rxnorm` has filled the cache):
    python scripts/sample_approx.py

Reads only the local cache (offline client, no API calls). Takes up to PER_BAND
names from each approximate-score band, fixed seed so reruns give the same sample, and
writes data/cache/approx_sample.csv with an empty `correct` column. Fill it in
with y/n; the share of y per band is the evidence for the Step 3 score cutoff.
"""

from pathlib import Path

import pandas as pd

from kidneyharm.flatten import TABLES_DIR
from kidneyharm.rxnorm import RxNormClient, names_to_look_up

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "cache" / "approx_sample.csv"
BANDS = [0, 6, 8, 10, 12, 14, 16, 40]
PER_BAND = 10
SEED = 42


def main() -> None:
    run_dir = sorted(p for p in TABLES_DIR.iterdir() if p.is_dir())[-1]
    client = RxNormClient(offline=True)
    rows = [client.lookup(n) for n in names_to_look_up(run_dir)]

    df = pd.DataFrame([
        {
            "name": r["name"],
            "score": round(r["approx_score"], 2),
            "rxcui": r["approx_rxcui"],
            "matched": (r["concept"] or {}).get("name"),
            "tty": (r["concept"] or {}).get("tty"),
            "status": (r["concept"] or {}).get("status"),
            "ingredients": ", ".join(i["name"] for i in r["ingredients"]),
        }
        for r in rows
        if r["exact_rxcui"] is None and r["approx_rxcui"]
    ], columns=["name", "score", "rxcui", "matched", "tty", "status", "ingredients"])
    df["band"] = pd.cut(df["score"], BANDS)

    groups = [group.sample(n=min(PER_BAND, len(group)), random_state=SEED)
              for _, group in df.groupby("band", observed=True)]
    sample = (pd.concat(groups) if groups else df.iloc[0:0].copy()).sort_values("score")
    sample["correct"] = ""
    sample.to_csv(OUT, index=False)

    print(f"run: {run_dir.name} | approximate-only names: {len(df)} | live calls: {client.live_calls}")
    print("\nall approximate-only names, band x term type:")
    print(pd.crosstab(df["band"], df["tty"].fillna("(none)")).to_string())
    print("\nall approximate-only names, band x concept status:")
    print(pd.crosstab(df["band"], df["status"].fillna("(none)")).to_string())
    print(f"\nsample of {len(sample)} written to {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
