from datetime import date

import pytest
from pydantic import ValidationError

from kidneyharm.schema import AdverseEventReport, Provenance, ReportedDrug, Trial, TrialIntervention

PROV = {
    "source": "ctgov",
    "source_record_id": "NCT00633646",
    "retrieved_at": "2026-12-02T04:11:39+00:00",
    "run_id": "20261202T041138Z-a1b2c3",
    "transform_version": "0.1.0",
}


def make_trial(**overrides):
    fields = {
        **PROV,
        "nct_id": "NCT00633646",
        "title": "A trial in chronic kidney disease",
        "overall_status": "COMPLETED",
        "start_date": "2006-01-15",
        "conditions": ["Chronic Kidney Disease"],
    }
    return Trial(**{**fields, **overrides})

def make_adverse_event_report(**overrides):
    fields = {
        **PROV,
        "source": "openfda",
        "source_record_id": "123456",
        "safetyreportid": "123456",
        "received_date": "20140312",
        "reaction_terms": ["Acute kidney injury"],
        "report_version": "21",
        "age_years": "67.5"
    }
    return AdverseEventReport(**{**fields, **overrides})


# --- Trial (guide Step 6: one valid, one invalid) ---------------------------

def test_valid_trial():
    trial = make_trial()
    assert trial.nct_id == "NCT00633646"
    assert trial.start_date == date(2006, 1, 15)
    assert trial.source == "ctgov"


def test_invalid_trial_bad_nct_id():
    with pytest.raises(ValidationError):
        make_trial(nct_id="NCT123")


def test_trial_requires_title():
    fields = make_trial().model_dump(exclude={"title"})
    with pytest.raises(ValidationError):
        Trial(**fields)


def test_trial_rejects_month_only_date():
    # DATA_PROFILE #6: raw dates like "2006-01" must be handled before this model.
    with pytest.raises(ValidationError):
        make_trial(start_date="2006-01")


# --- Provenance -------------------------------------------------------------

def test_provenance_rejects_unknown_source():
    with pytest.raises(ValidationError):
        Provenance(**{**PROV, "source": "chembl"})


def test_provenance_fields_are_required():
    for field in PROV:
        with pytest.raises(ValidationError):
            Provenance(**{k: v for k, v in PROV.items() if k != field})


# --- TrialIntervention ------------------------------------------------------

def test_intervention_keeps_raw_name():
    item = TrialIntervention(**PROV, nct_id="NCT00633646",
                             intervention_name_raw="Empagliflozin 10 mg",
                             intervention_type="DRUG")
    assert item.intervention_name_raw == "Empagliflozin 10 mg"


# --- FAERS models: yours to write --------------------------------------------

#@pytest.mark.skip(reason="TODO: write once AdverseEventReport has fields")
def test_adverse_event_report():
    """Ideas: valid report passes; received_date '20140312' becomes 2014-03-12
    (not a 1970 Unix timestamp); a bad date like '2014-13-01' fails."""
    item = make_adverse_event_report()
    assert item.safetyreportid == "123456"
    assert item.received_date == date(2014, 3, 12)
    assert item.report_version == 21
    assert item.age_years == 67.5
    assert item.source == "openfda"

def test_adverse_event_report_rejects_bad_date():
    with pytest.raises(ValidationError):
        make_adverse_event_report(received_date="2014-13-01")

def test_adverse_event_report_rejects_bad_age():
    with pytest.raises(ValidationError):
        make_adverse_event_report(age_years="not-a-number")




#@pytest.mark.skip(reason="TODO: write once ReportedDrug has fields")
def test_reported_drug_keeps_raw_name():
    """Ideas: drug_role 'suspect' passes; 'unknown' fails; drug_name_raw kept unchanged."""
    item = ReportedDrug(**PROV, safetyreportid="123456",
                        drug_name_raw="Empagliflozin 10 mg",
                        drug_role="suspect")
    assert item.drug_name_raw == "Empagliflozin 10 mg"  

def test_reported_drug_rejects_unknown_role():
    with pytest.raises(ValidationError):
        ReportedDrug(**PROV, safetyreportid="123456",
                     drug_name_raw="Empagliflozin 10 mg",
                     drug_role="unknown")       