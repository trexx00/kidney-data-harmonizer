"""Raw tables -> curated tables + quarantine.

Usage (from the repo root, after flatten and the RxNorm lookup):
    python -m kidneyharm.curate            # latest run
    python -m kidneyharm.curate RUN_ID

Every raw row ends up in exactly one place: a curated table, validated by its
Pydantic model in schema.py, or the quarantine table with a reason_code and the
raw row kept as JSON. Nothing is dropped silently.

Reason codes:
  MISSING_ID             no usable record ID
  BAD_DATE               a date that cannot be parsed
  UNKNOWN_DRUG           no RxNorm match under docs/MATCHING_RULES.md
  NON_DRUG_INTERVENTION  trial intervention that is not a drug (behavioral,
                         device, dietary, procedure, ...) or is a placebo/sham
  DUPLICATE_REPORT       an older or repeated copy of a FAERS report; the
                         highest safetyreportversion is kept
  INVALID_FIELD          any other validation failure
Child rows (a report's drugs, a trial's interventions) follow their parent
into quarantine with the parent's reason.

Output: data/curated/<run_id>/{trials, trial_interventions,
adverse_event_reports, reported_drugs, quarantine}.parquet
"""

import json
import re
import sys
from datetime import date
from datetime import datetime
from types import UnionType
from typing import Literal, Union, get_args, get_origin

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import BaseModel, ValidationError

from kidneyharm.flatten import ROOT, TABLES_DIR, TRANSFORM_VERSION, latest_run_id
from kidneyharm.matching import match_raw_name
from kidneyharm.rxnorm import RxNormClient
from kidneyharm.schema import (
    AdverseEventReport,
    MatchedReportedDrug,
    MatchedTrialIntervention,
    Trial,
)

CURATED_DIR = ROOT / "data" / "curated"

DRUG_TYPES = {"DRUG", "BIOLOGICAL"}
_PLACEBO = re.compile(r"\b(?:placebos?|sham)\b", re.IGNORECASE)

DRUG_ROLES = {"1": "suspect", "2": "concomitant", "3": "interacting"}
# FAERS patientonsetageunit codes -> years
AGE_UNIT_YEARS = {"800": 10.0, "801": 1.0, "802": 1 / 12, "803": 7 / 365.25,
                  "804": 1 / 365.25, "805": 1 / 8766}

_DATE_FIELDS = {"received_date", "start_date"}
_ID_FIELDS = {"nct_id", "safetyreportid", "source_record_id"}

STUDY = "protocolSection."


# --- small helpers -----------------------------------------------------------------

def _value(row: pd.Series, column: str) -> str | None:
    """A raw cell as text, or None when missing/empty."""
    v = row.get(column)
    if v is None or (isinstance(v, float) and pd.isna(v)) or v == "":
        return None
    return v


def parse_partial_date(text: str | None) -> tuple[date | None, str | None]:
    """'2014-07-24' -> (date, 'day'); '2006-01' -> (1st of month, 'month')."""
    if text is None:
        return None, None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return date.fromisoformat(text), "day"
    if re.fullmatch(r"\d{4}-\d{2}", text):
        return date.fromisoformat(text + "-01"), "month"
    raise ValueError(f"unrecognised date {text!r}")


def age_in_years(age: str | None, unit: str | None) -> float | None:
    if age is None or unit not in AGE_UNIT_YEARS:
        return None
    return round(float(age) * AGE_UNIT_YEARS[unit], 3)


def reason_for(error: ValidationError) -> tuple[str, str]:
    """Map a Pydantic error to (reason_code, detail) using the first failing field."""
    first = error.errors()[0]
    field = str(first["loc"][0]) if first["loc"] else ""
    if field in _DATE_FIELDS:
        code = "BAD_DATE"
    elif field in _ID_FIELDS:
        code = "MISSING_ID"
    else:
        code = "INVALID_FIELD"
    return code, f"{field}: {first['msg']}"


def provenance(row: pd.Series, record_id: str | None) -> dict:
    return {
        "source": row["source"],
        "source_record_id": record_id,
        "retrieved_at": row["retrieved_at"],
        "run_id": row["run_id"],
        "transform_version": TRANSFORM_VERSION,
    }


class Curator:
    """Collects curated rows per table and quarantine rows."""

    def __init__(self) -> None:
        self.curated: dict[str, list[dict]] = {}
        self.quarantine: list[dict] = []

    def keep(self, table: str, model: BaseModel) -> None:
        self.curated.setdefault(table, []).append(model.model_dump())

    def reject(self, entity: str, row: pd.Series, record_id, code: str, detail: str) -> None:
        raw = {k: (None if isinstance(v, float) and pd.isna(v) else v) for k, v in row.items()}
        self.quarantine.append({
            "entity": entity,
            "source": row["source"],
            "source_record_id": record_id,
            "run_id": row["run_id"],
            "reason_code": code,
            "reason_detail": detail,
            "raw_record": json.dumps(raw, ensure_ascii=False),
        })

    def validate(self, table: str, entity: str, model_cls, fields: dict, row: pd.Series,
                 record_id) -> str | None:
        """Keep the row if it validates; otherwise quarantine it. Returns the reason
        code on failure (so children can follow), None on success."""
        try:
            self.keep(table, model_cls(**fields))
            return None
        except ValidationError as e:
            code, detail = reason_for(e)
            self.reject(entity, row, record_id, code, detail)
            return code


# --- ClinicalTrials.gov ------------------------------------------------------------

def curate_ctgov(run_dir, cur: Curator, client: RxNormClient) -> None:
    studies = pd.read_parquet(run_dir / "ctgov_studies.parquet")
    failed: dict[str, str] = {}                     # nct_id -> reason, for child rows

    for _, row in studies.iterrows():
        nct_id = _value(row, STUDY + "identificationModule.nctId")
        try:
            start, precision = parse_partial_date(_value(row, STUDY + "statusModule.startDateStruct.date"))
        except ValueError as e:
            cur.reject("trial", row, nct_id, "BAD_DATE", f"start_date: {e}")
            failed[nct_id] = "BAD_DATE"
            continue
        conditions = _value(row, STUDY + "conditionsModule.conditions")
        fields = {
            **provenance(row, nct_id),
            "nct_id": nct_id,
            "title": _value(row, STUDY + "identificationModule.briefTitle"),
            "overall_status": _value(row, STUDY + "statusModule.overallStatus"),
            "start_date": start,
            "start_date_precision": precision,
            "conditions": json.loads(conditions) if conditions else [],
        }
        code = cur.validate("trials", "trial", Trial, fields, row, nct_id)
        if code:
            failed[nct_id] = code

    interventions = pd.read_parquet(run_dir / "ctgov_interventions.parquet")
    for _, row in interventions.iterrows():
        nct_id, name, kind = _value(row, "nct_id"), _value(row, "name"), _value(row, "type")
        if nct_id in failed:
            cur.reject("trial_intervention", row, nct_id, failed[nct_id], "parent trial quarantined")
        elif kind not in DRUG_TYPES:
            cur.reject("trial_intervention", row, nct_id, "NON_DRUG_INTERVENTION", f"type {kind}")
        elif name and _PLACEBO.search(name):
            cur.reject("trial_intervention", row, nct_id, "NON_DRUG_INTERVENTION", "placebo or sham")
        else:
            _curate_drug(cur, client, "trial_interventions", "trial_intervention",
                         MatchedTrialIntervention, row, nct_id, name,
                         {"nct_id": nct_id, "intervention_name_raw": name, "intervention_type": kind})


# --- openFDA FAERS -----------------------------------------------------------------

def curate_faers(run_dir, cur: Curator, client: RxNormClient) -> None:
    reports = pd.read_parquet(run_dir / "faers_reports.parquet")
    reactions = pd.read_parquet(run_dir / "faers_reactions.parquet")
    drugs = pd.read_parquet(run_dir / "faers_drugs.parquet")
    key = ["_source_file", "_record_index"]         # one copy of one report in the raw pages

    terms = {}
    if "reactionmeddrapt" in reactions:
        terms = (reactions.dropna(subset=["reactionmeddrapt"])
                 .groupby(key)["reactionmeddrapt"].apply(list).to_dict())

    # Duplicates: keep the highest version; on a tie, the first copy retrieved.
    for column in [*key, "safetyreportversion", "safetyreportid"]:
        if column not in reports:
            reports[column] = None
    reports["_version"] = pd.to_numeric(reports["safetyreportversion"], errors="coerce")
    ordered = reports.sort_values("_version", ascending=False, kind="stable")
    kept_copy = ordered.dropna(subset=["safetyreportid"]).drop_duplicates("safetyreportid")
    kept_keys = set(zip(kept_copy["_source_file"], kept_copy["_record_index"]))

    failed: dict[tuple, str] = {}                   # copy key -> reason, for child rows
    for _, row in reports.iterrows():
        rid, copy_key = _value(row, "safetyreportid"), (row["_source_file"], row["_record_index"])
        if rid is not None and copy_key not in kept_keys:
            kept = kept_copy.loc[kept_copy["safetyreportid"] == rid].iloc[0]
            detail = (f"version {row['safetyreportversion']} from search term "
                      f"{row['search_term']!r}; kept version {kept['safetyreportversion']} "
                      f"from {kept['search_term']!r}")
            cur.reject("adverse_event_report", row, rid, "DUPLICATE_REPORT", detail)
            failed[copy_key] = "DUPLICATE_REPORT"
            continue
        version = _value(row, "safetyreportversion")
        try:
            age = age_in_years(_value(row, "patient.patientonsetage"),
                               _value(row, "patient.patientonsetageunit"))
        except (ValueError, TypeError) as e:
            cur.reject("adverse_event_report", row, rid, "INVALID_FIELD", f"age_years: {e}")
            failed[copy_key] = "INVALID_FIELD"
            continue
        fields = {
            **provenance(row, rid),
            "safetyreportid": rid,
            "received_date": _value(row, "receivedate"),
            "reaction_terms": terms.get(copy_key, []),
            "report_version": int(version) if version and version.isdigit() else None,
            "age_years": age,
        }
        code = cur.validate("adverse_event_reports", "adverse_event_report",
                            AdverseEventReport, fields, row, rid)
        if code:
            failed[copy_key] = code

    for _, row in drugs.iterrows():
        rid, name = _value(row, "safetyreportid"), _value(row, "medicinalproduct")
        copy_key = (row["_source_file"], row["_record_index"])
        if copy_key in failed:
            cur.reject("reported_drug", row, rid, failed[copy_key], "parent report quarantined")
            continue
        _curate_drug(cur, client, "reported_drugs", "reported_drug", MatchedReportedDrug,
                     row, rid, name,
                     {"safetyreportid": rid, "drug_name_raw": name,
                      "drug_role": DRUG_ROLES.get(_value(row, "drugcharacterization"))})


# --- shared drug step ----------------------------------------------------------------

def _curate_drug(cur, client, table, entity, model_cls, row, record_id, name, fields) -> None:
    """Match one drug name; matched rows are validated, unmatched ones quarantined."""
    match = match_raw_name(name, client)
    if match["reason_code"]:
        cur.reject(entity, row, record_id, match["reason_code"],
                   f"clean name {match['drug_name_clean']!r}")
        return
    match = {k: v for k, v in match.items() if k != "reason_code"}
    cur.validate(table, entity, model_cls,
                 {**provenance(row, record_id), **fields, **match}, row, record_id)


# --- run -------------------------------------------------------------------------------

def _arrow_type(annotation):
    origin = get_origin(annotation)
    if origin in (Union, UnionType):
        return _arrow_type(next(arg for arg in get_args(annotation) if arg is not type(None)))
    if origin is Literal:
        return pa.string()
    if origin is list:
        return pa.list_(_arrow_type(get_args(annotation)[0]))
    return {
        str: pa.string(), int: pa.int64(), float: pa.float64(),
        date: pa.date32(), datetime: pa.timestamp("us", tz="UTC"),
    }[annotation]


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    run_id = argv[0] if argv else latest_run_id()
    run_dir = TABLES_DIR / run_id
    out_dir = CURATED_DIR / run_id
    out_dir.mkdir(parents=True, exist_ok=True)

    cur, client = Curator(), RxNormClient()
    curate_ctgov(run_dir, cur, client)
    curate_faers(run_dir, cur, client)

    print(f"run: {run_id} | RxNav live calls: {client.live_calls}")
    models = {
        "trials": Trial, "trial_interventions": MatchedTrialIntervention,
        "adverse_event_reports": AdverseEventReport, "reported_drugs": MatchedReportedDrug,
    }
    for table, model in sorted(models.items()):
        rows = cur.curated.get(table, [])
        schema = pa.schema([(name, _arrow_type(field.annotation))
                            for name, field in model.model_fields.items()])
        pq.write_table(pa.Table.from_pylist(rows, schema=schema), out_dir / f"{table}.parquet")
        print(f"  curated {table:<24} {len(rows):>6}")
    quarantine = pd.DataFrame(cur.quarantine, columns=[
        "entity", "source", "source_record_id", "run_id", "reason_code", "reason_detail", "raw_record"])
    quarantine.to_parquet(out_dir / "quarantine.parquet", index=False)
    print(f"  quarantine {len(quarantine):>27}")
    if len(quarantine):
        counts = quarantine.groupby(["reason_code", "entity"]).size()
        print("\nquarantine by reason:")
        print(counts.to_string())
    print(f"\nwritten to {out_dir.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
