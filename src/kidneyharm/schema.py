"""Pydantic models for the CURATED layer.

These describe what a record looks like after cleaning (Session 3), not the raw
Parquet tables, which keep every value as a string. Fields, raw source columns
and notes for each entity are in docs/SCHEMA.md.
"""

from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field


class Provenance(BaseModel):
    source: Literal["ctgov", "openfda"]
    source_record_id: str
    retrieved_at: datetime
    run_id: str
    transform_version: str


class Trial(Provenance):
    nct_id: str = Field(pattern=r"^NCT\d{8}$")
    title: str
    overall_status: Optional[str] = None
    start_date: Optional[date] = None
    conditions: list[str] = []


class TrialIntervention(Provenance):
    nct_id: str
    intervention_name_raw: str
    intervention_type: Optional[str] = None


class AdverseEventReport(Provenance):
    """TODO(you): one FAERS report. Same style as Trial.

    Key fields (docs/SCHEMA.md): safetyreportid, received_date, reaction_terms.
    Optional: report_version, age_years. Put the unit in the field name.
    Watch out: received_date arrives as 'YYYYMMDD' text.
    """


class ReportedDrug(Provenance):
    """TODO(you): one drug on a FAERS report. Same style as TrialIntervention.

    Key fields (docs/SCHEMA.md): safetyreportid, drug_name_raw, drug_role.
    drug_role should only allow "suspect", "concomitant" or "interacting".
    """
