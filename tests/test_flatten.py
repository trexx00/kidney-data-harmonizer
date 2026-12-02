"""The raw tables must keep every value as the original text (no cleaning),
and every row must carry provenance."""

import json

import pytest

from kidneyharm import flatten as flatten_mod
from kidneyharm.flatten import flatten, load_raw


def roundtrip(tmp_path, text):
    path = tmp_path / "page.json"
    path.write_text(text)
    return flatten(load_raw(path))


def test_numbers_keep_original_text(tmp_path):
    row = roundtrip(tmp_path, '{"a": 0.50, "b": 1e5, "c": 7.0, "d": 12}')
    assert row == {"a": "0.50", "b": "1e5", "c": "7.0", "d": "12"}


def test_booleans_and_nulls(tmp_path):
    row = roundtrip(tmp_path, '{"yes": true, "no": false, "missing": null}')
    assert row == {"yes": "true", "no": "false", "missing": None}


def test_nested_objects_become_dotted_columns(tmp_path):
    row = roundtrip(tmp_path, '{"patient": {"age": {"value": 67, "unit": "801"}}}')
    assert row == {"patient.age.value": "67", "patient.age.unit": "801"}


def test_lists_stay_as_json_text_with_original_numbers(tmp_path):
    row = roundtrip(tmp_path, '{"names": ["É", 2.50, true, null]}')
    assert row["names"] == '["É",2.50,true,null]'
    assert json.loads(row["names"])[0] == "É"


def test_strings_are_not_trimmed(tmp_path):
    row = roundtrip(tmp_path, '{"name": "  METFORMIN HYDROCHLORIDE. "}')
    assert row["name"] == "  METFORMIN HYDROCHLORIDE. "


# --- Provenance columns -------------------------------------------------------

RUN_ID = "20261202T063948Z-24b420"
PAGE = b'{"meta": {}, "results": [{"safetyreportid": "10005425", "patient": {' \
       b'"drug": [{"medicinalproduct": "JANUVIA"}], ' \
       b'"reaction": [{"reactionmeddrapt": "Acute kidney injury"}]}}]}'


@pytest.fixture
def fake_run(tmp_path, monkeypatch):
    run_dir = tmp_path / "openfda" / RUN_ID
    run_dir.mkdir(parents=True)
    (run_dir / "acute-kidney-injury_page_0001.json").write_bytes(PAGE)
    (run_dir / "manifest.json").write_text(json.dumps({
        "run_id": RUN_ID,
        "retrieved_at": "2026-12-02T06:39:48+00:00",
        "files": [{"file": "acute-kidney-injury_page_0001.json", "term": "acute kidney injury"}],
    }))
    monkeypatch.setattr(flatten_mod, "RAW_DIR", tmp_path)
    return flatten_mod.flatten_openfda(RUN_ID)


def test_every_faers_table_has_provenance(fake_run):
    for name, rows in fake_run.items():
        row = rows[0]
        assert row["source"] == "openfda", name
        assert row["source_record_id"] == "10005425", name
        assert row["retrieved_at"] == "2026-12-02T06:39:48+00:00", name
        assert row["run_id"] == RUN_ID, name
        assert row["transform_version"] == flatten_mod.TRANSFORM_VERSION, name
        assert row["search_term"] == "acute kidney injury", name
        assert row["_source_file"] == f"openfda/{RUN_ID}/acute-kidney-injury_page_0001.json"


def test_child_rows_link_to_parent(fake_run):
    drug = fake_run["faers_drugs"][0]
    assert drug["safetyreportid"] == "10005425"
    assert drug["medicinalproduct"] == "JANUVIA"
    assert drug["_item_index"] == "0"


def test_raw_field_cannot_overwrite_provenance():
    page_info = {"source": "openfda", "run_id": RUN_ID}
    with pytest.raises(ValueError, match="clash"):
        flatten_mod.make_row(page_info, "1", 0, {"source": "raw value"})


def test_latest_run_requires_both_source_manifests(tmp_path, monkeypatch):
    ctgov_dir = tmp_path / "ctgov"
    openfda_dir = tmp_path / "openfda"
    for source_dir in (ctgov_dir, openfda_dir):
        source_dir.mkdir()
    for run_id in ("20261201T000000Z-older", "20261202T000000Z-incomplete"):
        (ctgov_dir / run_id).mkdir()
        (ctgov_dir / run_id / "manifest.json").touch()
    (openfda_dir / "20261201T000000Z-older").mkdir()
    (openfda_dir / "20261201T000000Z-older" / "manifest.json").touch()

    monkeypatch.setattr(flatten_mod, "RAW_DIR", tmp_path)

    assert flatten_mod.latest_run_id() == "20261201T000000Z-older"


def test_latest_run_requires_openfda_manifest(tmp_path, monkeypatch):
    ctgov_dir = tmp_path / "ctgov"
    ctgov_dir.mkdir(parents=True)
    run_id = "20261202T000000Z-incomplete"
    run_dir = ctgov_dir / run_id
    run_dir.mkdir()
    (run_dir / "manifest.json").touch()
    (tmp_path / "openfda").mkdir()

    monkeypatch.setattr(flatten_mod, "RAW_DIR", tmp_path)

    with pytest.raises(SystemExit, match="No complete runs"):
        flatten_mod.latest_run_id()
