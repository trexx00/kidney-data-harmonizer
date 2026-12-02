"""The raw tables must keep every value as the original text: no cleaning."""

import json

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
