"""Download raw pages from ClinicalTrials.gov and openFDA, byte-for-byte.

Usage (from the repo root):
    python -m kidneyharm.fetch                        # 3 pages per source/term
    python -m kidneyharm.fetch --max-pages 5
    python -m kidneyharm.fetch --term "renal failure" --term "renal impairment"

Each run gets one run_id, shared by both sources:
    data/raw/ctgov/<run_id>/page_0001.json ... manifest.json
    data/raw/openfda/<run_id>/acute-kidney-injury_page_0001.json ... manifest.json

openFDA is searched once per reaction term, up to --max-pages pages each. A report
with more than one of the terms is saved once per term; duplicates are removed
in Session 3, never in the raw files.

Pages are written with r.content (the exact bytes the server sent). Responses
are parsed only to find the next page; parsed data is never written to disk.
"""

import argparse
import hashlib
import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT / "data" / "raw"
TIMEOUT = 30
PAUSE_SECONDS = 0.3  # between requests, to be polite to the APIs

CTGOV_URL = "https://clinicaltrials.gov/api/v2/studies"
CTGOV_QUERY = {"query.cond": "chronic kidney disease", "pageSize": 100}

OPENFDA_URL = "https://api.fda.gov/drug/event.json"
OPENFDA_SEARCH_FIELD = "patient.reaction.reactionmeddrapt"
OPENFDA_LIMIT = 100
DEFAULT_TERMS = ["acute kidney injury", "chronic kidney disease"]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def new_run_id(now: datetime) -> str:
    """UTC timestamp plus a random suffix, e.g. 20261202T153000Z-a1b2c3."""
    return now.strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]


def slug(term: str) -> str:
    """'acute kidney injury' -> 'acute-kidney-injury' (for file names)."""
    return "-".join(term.lower().split())


def save_page(run_dir: Path, name: str, r: requests.Response, **extra) -> dict:
    """Write the response bytes unchanged and return its manifest entry."""
    (run_dir / name).write_bytes(r.content)
    return {
        "file": name,
        **extra,
        "request_url": r.url,
        "bytes": len(r.content),
        "sha256": hashlib.sha256(r.content).hexdigest(),
    }


def write_manifest(run_dir: Path, run_id: str, source: str, url: str,
                   query: dict, retrieved_at: datetime, files: list[dict]) -> None:
    manifest = {
        "run_id": run_id,
        "source": source,
        "url": url,
        "query": query,
        "retrieved_at": retrieved_at.isoformat(timespec="seconds"),
        "file_count": len(files),
        "files": files,
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


def make_run_dir(source: str, run_id: str) -> Path:
    run_dir = RAW_DIR / source / run_id
    run_dir.mkdir(parents=True, exist_ok=False)  # never overwrite an earlier run
    return run_dir


def fetch_ctgov(run_id: str, max_pages: int) -> Path:
    run_dir = make_run_dir("ctgov", run_id)
    retrieved_at = utc_now()
    params = dict(CTGOV_QUERY)
    files = []
    for page in range(1, max_pages + 1):
        r = requests.get(CTGOV_URL, params=params, timeout=TIMEOUT)
        r.raise_for_status()
        files.append(save_page(run_dir, f"page_{page:04d}.json", r))
        token = r.json().get("nextPageToken")
        if not token:
            break
        params["pageToken"] = token
        time.sleep(PAUSE_SECONDS)
    write_manifest(run_dir, run_id, "ctgov", CTGOV_URL, CTGOV_QUERY, retrieved_at, files)
    return run_dir


def fetch_openfda(run_id: str, terms: list[str], max_pages: int) -> Path:
    run_dir = make_run_dir("openfda", run_id)
    retrieved_at = utc_now()
    files = []
    for term in terms:
        search = f'{OPENFDA_SEARCH_FIELD}:"{term}"'
        for page in range(1, max_pages + 1):
            skip = (page - 1) * OPENFDA_LIMIT
            params = {"search": search, "limit": OPENFDA_LIMIT, "skip": skip}
            r = requests.get(OPENFDA_URL, params=params, timeout=TIMEOUT)
            time.sleep(PAUSE_SECONDS)
            if r.status_code == 404:  # openFDA's answer for "no more results"
                break
            r.raise_for_status()
            page_ordinal = len(files) + 1
            name = f"{slug(term)}_page_{page_ordinal:04d}.json"
            files.append(save_page(run_dir, name, r, term=term))
            if skip + OPENFDA_LIMIT >= r.json()["meta"]["results"]["total"]:
                break
    query = {"search_field": OPENFDA_SEARCH_FIELD, "terms": terms, "limit": OPENFDA_LIMIT}
    write_manifest(run_dir, run_id, "openfda", OPENFDA_URL, query, retrieved_at, files)
    return run_dir


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--max-pages", type=int, default=3,
                        help="pages per source, and per term for openFDA (default 3)")
    parser.add_argument("--term", action="append", dest="terms",
                        help=f"openFDA reaction term; repeat for more (default: {DEFAULT_TERMS})")
    args = parser.parse_args()
    terms = args.terms or DEFAULT_TERMS

    run_id = new_run_id(utc_now())
    print(f"run_id: {run_id}")
    run_dirs = [fetch_ctgov(run_id, args.max_pages),
                fetch_openfda(run_id, terms, args.max_pages)]
    for run_dir in run_dirs:
        manifest = json.loads((run_dir / "manifest.json").read_text())
        print(f"  {run_dir.relative_to(ROOT)}: {manifest['file_count']} file(s)")


if __name__ == "__main__":
    main()
