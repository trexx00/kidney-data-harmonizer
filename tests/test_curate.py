"""Small helpers in curate.py: partial dates, age units, reason codes."""

from datetime import date

import pytest
from pydantic import ValidationError

from kidneyharm.curate import age_in_years, parse_partial_date, reason_for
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
