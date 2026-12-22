"""Small helpers in curate.py: partial dates, age units, reason codes."""

from datetime import date

import pytest
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import ValidationError

from kidneyharm import curate
from kidneyharm.curate import age_in_years, parse_partial_date, reason_for
from kidneyharm.flatten import write_table
from kidneyharm.schema import AdverseEventReport, ReportedDrug

PROV = {"source": "openfda", "source_record_id": "1", "retrieved_at": "2026-12-02T06:39:48Z",
        "run_id": "r", "transform_version": "0.1.0"}


@pytest.mark.parametrize("text, expected", [
    ("2014-07-24", (date(2014, 7, 24), "day")),
    ("2006-01", (date(2006, 1, 1), "month")),
    (None, (None, None)),
])
def test_parse_partial_date(text, expected):
    assert parse_partial_date(text) == expected


def test_parse_partial_date_rejects_other_formats():
    with pytest.raises(ValueError):
        parse_partial_date("Jan 2006")


@pytest.mark.parametrize("age, unit, years", [
    ("71", "801", 71.0),      # years
    ("6", "802", 0.5),        # months
    ("7", "800", 70.0),       # decades
    ("71", None, None),       # no unit: unknown, not guessed
    (None, "801", None),
])
def test_age_in_years(age, unit, years):
    assert age_in_years(age, unit) == years


def test_reason_bad_date():
    with pytest.raises(ValidationError) as e:
        AdverseEventReport(**PROV, safetyreportid="1", received_date="2014031", reaction_terms=["x"])
    assert reason_for(e.value)[0] == "BAD_DATE"


def test_reason_missing_id():
    with pytest.raises(ValidationError) as e:
        AdverseEventReport(**PROV, safetyreportid=None, received_date="20140312", reaction_terms=["x"])
    assert reason_for(e.value)[0] == "MISSING_ID"


def test_reason_invalid_field():
    with pytest.raises(ValidationError) as e:
        ReportedDrug(**PROV, safetyreportid="1", drug_name_raw="X", drug_role=None)
    assert reason_for(e.value) == ("INVALID_FIELD", "drug_role: Input should be 'suspect', 'concomitant' or 'interacting'")


def _faers_tables(tmp_path, reports, reactions, drugs):
    for name, rows in [("reports", reports), ("reactions", reactions), ("drugs", drugs)]:
        write_table(rows, tmp_path / f"faers_{name}.parquet")


def _report(**fields):
    return {"source": "openfda", "retrieved_at": PROV["retrieved_at"], "run_id": "r",
            "_source_file": "page", "_record_index": "0", "search_term": "kidney",
            "safetyreportid": "1", "receivedate": "20140312", **fields}


def _child(**fields):
    return {"source": "openfda", "run_id": "r", "_source_file": "page",
            "_record_index": "0", "safetyreportid": "1", **fields}


@pytest.mark.parametrize("reactions", [[], [_child()]])
def test_missing_reactions_quarantine_parent_and_drug(tmp_path, rxnorm_client, reactions):
    _faers_tables(tmp_path, [_report()], reactions, [_child(medicinalproduct="FUROSEMIDE")])
    cur = curate.Curator()
    curate.curate_faers(tmp_path, cur, rxnorm_client)
    assert [r["reason_code"] for r in cur.quarantine] == ["INVALID_FIELD", "INVALID_FIELD"]
    assert not cur.curated


def test_missing_version_and_id_columns(tmp_path, rxnorm_client):
    report = _report()
    del report["safetyreportid"]
    _faers_tables(tmp_path, [report], [_child(reactionmeddrapt="reaction")], [])
    cur = curate.Curator()
    curate.curate_faers(tmp_path, cur, rxnorm_client)
    assert cur.quarantine[0]["reason_code"] == "MISSING_ID"

    _faers_tables(tmp_path, [_report()], [_child(reactionmeddrapt="reaction")], [])
    cur = curate.Curator()
    curate.curate_faers(tmp_path, cur, rxnorm_client)
    assert cur.curated["adverse_event_reports"][0]["report_version"] is None


def test_invalid_age_quarantines_only_its_report_and_drug(tmp_path, rxnorm_client):
    bad = _report(**{"patient.patientonsetage": "unknown", "patient.patientonsetageunit": "801"})
    good = _report(_record_index="1", safetyreportid="2")
    _faers_tables(tmp_path, [bad, good],
                  [_child(reactionmeddrapt="reaction"),
                   _child(_record_index="1", safetyreportid="2", reactionmeddrapt="reaction")],
                  [_child(medicinalproduct="FUROSEMIDE")])
    cur = curate.Curator()
    curate.curate_faers(tmp_path, cur, rxnorm_client)
    assert [r["reason_code"] for r in cur.quarantine] == ["INVALID_FIELD", "INVALID_FIELD"]
    assert cur.curated["adverse_event_reports"][0]["safetyreportid"] == "2"


def test_empty_curated_tables_replace_stale_files(tmp_path, monkeypatch):
    out = tmp_path / "curated" / "r"
    out.mkdir(parents=True)
    models = {"trials": curate.Trial, "trial_interventions": curate.MatchedTrialIntervention,
              "adverse_event_reports": curate.AdverseEventReport, "reported_drugs": curate.MatchedReportedDrug}
    for table in models:
        pd.DataFrame({"stale": [1]}).to_parquet(out / f"{table}.parquet")
    monkeypatch.setattr(curate, "ROOT", tmp_path)
    monkeypatch.setattr(curate, "CURATED_DIR", tmp_path / "curated")
    monkeypatch.setattr(curate, "RxNormClient", lambda: type("Client", (), {"live_calls": 0})())
    monkeypatch.setattr(curate, "curate_ctgov", lambda *args: None)
    monkeypatch.setattr(curate, "curate_faers", lambda *args: None)
    curate.main(["r"])
    for table, model in models.items():
        result = pq.read_table(out / f"{table}.parquet")
        assert result.num_rows == 0
        assert result.column_names == list(model.model_fields)
        assert all(not field.type.equals(pa.null()) for field in result.schema)


def test_curated_output_preserves_nonempty_values(tmp_path, monkeypatch):
    report = AdverseEventReport(**PROV, safetyreportid="1", received_date="20140312",
                                reaction_terms=["reaction"])
    monkeypatch.setattr(curate, "ROOT", tmp_path)
    monkeypatch.setattr(curate, "CURATED_DIR", tmp_path / "curated")
    monkeypatch.setattr(curate, "RxNormClient", lambda: type("Client", (), {"live_calls": 0})())
    monkeypatch.setattr(curate, "curate_ctgov", lambda *args: None)
    monkeypatch.setattr(curate, "curate_faers",
                        lambda run_dir, cur, client: cur.keep("adverse_event_reports", report))
    curate.main(["r"])
    result = pq.read_table(tmp_path / "curated" / "r" / "adverse_event_reports.parquet")
    assert result.to_pylist() == [report.model_dump()]
