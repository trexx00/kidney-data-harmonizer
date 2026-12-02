"""Flatten one raw run into Parquet tables where every value is a string.

Usage (from the repo root):
    python -m kidneyharm.flatten              # latest run in data/raw/
    python -m kidneyharm.flatten 20261202T063948Z-24b420

Output: data/raw_tables/<run_id>/<table>.parquet

No cleaning happens here. Numbers keep their original text (0.50 stays "0.50"),
booleans stay "true"/"false", nulls stay null, and lists are kept as JSON text.
Nested objects become dotted column names.

Every row carries the provenance columns from docs/SCHEMA.md: source,
source_record_id, retrieved_at, run_id, transform_version. FAERS rows also get
search_term. _source_file, _record_index and _item_index (child rows) point to
the exact page and position the row came from.
"""

import argparse
import json
from importlib.metadata import version
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT / "data" / "raw"
TABLES_DIR = ROOT / "data" / "raw_tables"


class RawNumber(str):
    """A JSON number kept exactly as it appeared in the file."""


def load_raw(path: Path):
    return json.loads(path.read_bytes(), parse_int=RawNumber, parse_float=RawNumber)


def to_json_text(value) -> str:
    """Re-emit a parsed value as JSON, keeping numbers as their original text."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, RawNumber):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ",".join(to_json_text(v) for v in value) + "]"
    return "{" + ",".join(f"{json.dumps(k, ensure_ascii=False)}:{to_json_text(v)}"
                          for k, v in value.items()) + "}"


def to_text(value) -> str | None:
    """A scalar as text; lists as JSON text; None stays None."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):  # includes RawNumber
        return str(value)
    return to_json_text(value)


def flatten(obj: dict, prefix: str = "", out: dict | None = None) -> dict:
    """{"a": {"b": 1}} -> {"a.b": "1"}. Lists are not exploded."""
    out = {} if out is None else out
    for key, value in obj.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict):
            flatten(value, f"{name}.", out)
        else:
            out[name] = to_text(value)
    return out


def get_path(obj: dict, path: str):
    for key in path.split("."):
        obj = (obj or {}).get(key)
    return obj


TRANSFORM_VERSION = version("kidneyharm")  # from pyproject.toml


def make_row(page_info: dict, record_id, record_index: int, fields: dict,
             item_index=None, **link) -> dict:
    """Provenance columns first, then any link column (nct_id / safetyreportid),
    then the flattened raw fields. Stops if a raw field name would overwrite
    a provenance column."""
    row = {**page_info, "source_record_id": record_id, "_record_index": str(record_index)}
    if item_index is not None:
        row["_item_index"] = str(item_index)
    row.update(link)
    clash = row.keys() & fields.keys()
    if clash:
        raise ValueError(f"raw field(s) {sorted(clash)} clash with provenance columns")
    return {**row, **fields}


def write_table(rows: list[dict], path: Path) -> None:
    columns = list(dict.fromkeys(col for row in rows for col in row))  # first-seen order
    schema = pa.schema([(col, pa.string()) for col in columns])
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), path)


def iter_pages(source: str, run_id: str):
    """Yield (page_info, parsed page) for each file in the run's manifest.
    page_info holds the provenance columns shared by every row on that page."""
    run_dir = RAW_DIR / source / run_id
    manifest = json.loads((run_dir / "manifest.json").read_text())
    for entry in manifest["files"]:
        page_info = {
            "source": source,
            "retrieved_at": manifest["retrieved_at"],
            "run_id": manifest["run_id"],
            "transform_version": TRANSFORM_VERSION,
            "_source_file": f"{source}/{run_id}/{entry['file']}",
        }
        if "term" in entry:  # openFDA: the reaction term this page was searched for
            page_info["search_term"] = entry["term"]
        yield page_info, load_raw(run_dir / entry["file"])


def flatten_ctgov(run_id: str) -> dict[str, list[dict]]:
    studies, interventions = [], []
    for page_info, page in iter_pages("ctgov", run_id):
        for i, study in enumerate(page.get("studies", [])):
            nct_id = to_text(get_path(study, "protocolSection.identificationModule.nctId"))
            studies.append(make_row(page_info, nct_id, i, flatten(study)))
            items = get_path(study, "protocolSection.armsInterventionsModule.interventions") or []
            for j, item in enumerate(items):
                interventions.append(make_row(page_info, nct_id, i, flatten(item),
                                              item_index=j, nct_id=nct_id))
    return {"ctgov_studies": studies, "ctgov_interventions": interventions}


def flatten_openfda(run_id: str) -> dict[str, list[dict]]:
    reports, drugs, reactions = [], [], []
    for page_info, page in iter_pages("openfda", run_id):
        for i, report in enumerate(page.get("results", [])):
            report_id = to_text(report.get("safetyreportid"))
            reports.append(make_row(page_info, report_id, i, flatten(report)))
            for table, key in ((drugs, "drug"), (reactions, "reaction")):
                for j, item in enumerate(get_path(report, f"patient.{key}") or []):
                    table.append(make_row(page_info, report_id, i, flatten(item),
                                          item_index=j, safetyreportid=report_id))
    return {"faers_reports": reports, "faers_drugs": drugs, "faers_reactions": reactions}


def latest_run_id() -> str:
    runs = sorted(
        p.name for p in (RAW_DIR / "ctgov").iterdir()
        if (p / "manifest.json").exists()
        and (RAW_DIR / "openfda" / p.name / "manifest.json").exists()
    )
    if not runs:
        raise SystemExit("No complete runs in data/raw/. Run python -m kidneyharm.fetch first.")
    return runs[-1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run_id", nargs="?", help="defaults to the latest complete run")
    run_id = parser.parse_args().run_id or latest_run_id()

    out_dir = TABLES_DIR / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"run_id: {run_id}")
    for tables in (flatten_ctgov(run_id), flatten_openfda(run_id)):
        for name, rows in tables.items():
            write_table(rows, out_dir / f"{name}.parquet")
            print(f"  {name}: {len(rows)} rows")


if __name__ == "__main__":
    main()
