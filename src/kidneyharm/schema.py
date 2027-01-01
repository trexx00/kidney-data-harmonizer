"""Pydantic models for the CURATED layer.

These describe what a record looks like after cleaning (Session 3), not the raw
Parquet tables, which keep every value as a string. Fields, raw source columns
and notes for each entity are in docs/SCHEMA.md.
"""

from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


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
    # ClinicalTrials.gov sometimes gives only a month ('2006-01'); start_date is
    # then the 1st of that month and this says so.
    start_date_precision: Optional[Literal["day", "month"]] = None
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
#     | Field | Type | Raw column | Notes |
# |---|---|---|---|
# | `safetyreportid` (key) | text | `safetyreportid` | Also the `source_record_id` |
# | `received_date` (key) | date | `receivedate` | Raw value is `YYYYMMDD` text (#6) |
# | `reaction_terms` (key) | list of text | `faers_reactions.reactionmeddrapt` | MedDRA preferred terms for the report |
# | `report_version` | integer, optional | `safetyreportversion` | Used to keep one version per report (#10) |
# | `age_years` | number, optional | `patient.patientonsetage` + `patient.patientonsetageunit` | Convert from the unit code (`801` = years, `802` = months, ...) (#7) |
    safetyreportid: str
    received_date: date
    reaction_terms: list[str] = Field(min_length=1)
    report_version: Optional[int] = None
    age_years: Optional[float] = None

    @field_validator("received_date", mode="before")
    @classmethod
    def parse_yyyymmdd(cls, value):
        """FAERS dates are 'YYYYMMDD' text. Without this, Pydantic reads
        '20140312' as a Unix timestamp (seconds since 1970)."""
        if isinstance(value, str):
            # strptime alone accepts '2014031' (7 digits), so check the length first.
            if len(value) != 8 or not value.isdigit():
                raise ValueError(f"expected YYYYMMDD, got {value!r}")
            return datetime.strptime(value, "%Y%m%d").date()  # ValueError if not a real date
        return value

class ReportedDrug(Provenance):
    """TODO(you): one drug on a FAERS report. Same style as TrialIntervention.

    Key fields (docs/SCHEMA.md): safetyreportid, drug_name_raw, drug_role.
    drug_role should only allow "suspect", "concomitant" or "interacting".
    """
# | Field | Type | Raw column | Notes |
# |---|---|---|---|
# | `safetyreportid` (key) | text | `safetyreportid` | Links to `AdverseEventReport` |
# | `drug_name_raw` (key) | text | `medicinalproduct` | Kept exactly as typed by the reporter; brand or generic, any language (#1, #2, #11) |
# | `drug_role` (key) | `"suspect"`, `"concomitant"` or `"interacting"` | `drugcharacterization` | Raw codes are `1`, `2`, `3` |
    safetyreportid: str
    drug_name_raw: str
    drug_role: Literal["suspect", "concomitant", "interacting"]

# --- matched drugs (Session 3) ---------------------------------------------------
# Rules in docs/MATCHING_RULES.md. Only rows that matched are curated; the rest
# go to quarantine with reason UNKNOWN_DRUG or NON_DRUG_INTERVENTION.

class DrugMatch(BaseModel):
    drug_name_clean: Optional[str]
    matched_on: str                     # the string that matched: clean name or bracket text
    drug_rxcui: str
    match_method: Literal["ingredient_exact", "rxnorm_exact", "rxnorm_approx"]
    match_confidence: float = Field(ge=0, le=1)
    approx_score: Optional[float] = None
    rxnorm_name: Optional[str] = None
    rxnorm_tty: Optional[str] = None
    rxnorm_status: Optional[str] = None
    ingredient_rxcuis: list[str] = Field(min_length=1)
    ingredient_names: list[str] = Field(min_length=1)


class MatchedTrialIntervention(TrialIntervention, DrugMatch):
    pass


class MatchedReportedDrug(ReportedDrug, DrugMatch):
    pass
