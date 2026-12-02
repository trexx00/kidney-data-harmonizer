# Schema

The entities this project produces, the fields on each, and where each field comes from in the raw data. Problem numbers (#) refer to [`DATA_PROFILE.md`](DATA_PROFILE.md).

## Data layers

| Layer | Location | What it holds |
|---|---|---|
| Raw files | `data/raw/<source>/<run_id>/` | API responses saved exactly as returned, plus `manifest.json`. Never edited. Not committed. |
| Raw tables | `data/raw_tables/<run_id>/` | Raw JSON flattened to Parquet. Every value is a string, with no cleaning. Not committed. |
| Curated | *(Session 3)* | Cleaned records that pass the Pydantic models in `src/kidneyharm/schema.py`. |

The models in this document describe the **curated** layer.

## Provenance

Every row in every table carries these fields:

| Field | Type | Meaning |
|---|---|---|
| `source` | `"ctgov"` or `"openfda"` | Which API the record came from |
| `source_record_id` | text | The record's ID in that source: the NCT ID or the `safetyreportid` |
| `retrieved_at` | UTC datetime | When the raw page was downloaded (from `manifest.json`) |
| `run_id` | text | The fetch run, for example `20261202T041138Z-a1b2c3` (UTC time plus a random suffix). One run covers both sources. |
| `transform_version` | text | Version of the code that produced the row, so output can be traced to the code that made it |

The raw tables also carry:

| Column | Meaning |
|---|---|
| `search_term` | FAERS rows only: the reaction term whose search returned this row. A report found by more than one term appears once per term. |
| `_source_file` | The raw page the row came from, for example `openfda/<run_id>/acute-kidney-injury_page_0001.json` |
| `_record_index` | The record's position in that page |
| `_item_index` | Child rows only (interventions, drugs, reactions): position within the parent record |

Later, normalized tables will add `drug_rxcui`, `match_method` and `match_confidence` (Session 3).

## Entities

Fields marked **key** are the ones the guide requires. Fields marked optional are suggested because a data-profile problem needs them later.

### Trial

One row per ClinicalTrials.gov study. Source: `ctgov_studies`.

| Field | Type | Raw column | Notes |
|---|---|---|---|
| `nct_id` (key) | text, `NCT` + 8 digits | `protocolSection.identificationModule.nctId` | Also the `source_record_id` |
| `title` (key) | text | `protocolSection.identificationModule.briefTitle` | |
| `overall_status` (key) | text, optional | `protocolSection.statusModule.overallStatus` | For example, `COMPLETED`, `RECRUITING` |
| `start_date` (key) | date, optional | `protocolSection.statusModule.startDateStruct.date` | Some are month only, `YYYY-MM` (#6) |
| `conditions` (key) | list of text | `protocolSection.conditionsModule.conditions` | Often more than one per trial (#9) |
| `start_date_precision` | `"day"` or `"month"`, optional | *(derived from `start_date`)* | Records whether a month-only date was filled in (#6) |

### TrialIntervention

One row per intervention in a trial. Source: `ctgov_interventions`.

| Field | Type | Raw column | Notes |
|---|---|---|---|
| `nct_id` (key) | text | `nct_id` | Links to `Trial` |
| `intervention_name_raw` (key) | text | `name` | Kept exactly as written; may include dose or form text (#3) |
| `intervention_type` (key) | text, optional | `type` | Only `DRUG` (and possibly `BIOLOGICAL`) go on to drug matching (#8) |

### AdverseEventReport

One row per FAERS report. Source: `faers_reports` and `faers_reactions`.

> A report means a patient was taking a drug when something happened. It does not show that the drug caused it.

| Field | Type | Raw column | Notes |
|---|---|---|---|
| `safetyreportid` (key) | text | `safetyreportid` | Also the `source_record_id` |
| `received_date` (key) | date | `receivedate` | Raw value is `YYYYMMDD` text (#6) |
| `reaction_terms` (key) | list of text | `faers_reactions.reactionmeddrapt` | MedDRA preferred terms for the report |
| `report_version` | integer, optional | `safetyreportversion` | Used to keep one version per report (#10) |
| `age_years` | number, optional | `patient.patientonsetage` + `patient.patientonsetageunit` | Convert from the unit code (`801` = years, `802` = months, ...) (#7) |

### ReportedDrug

One row per drug on a FAERS report. Source: `faers_drugs`.

| Field | Type | Raw column | Notes |
|---|---|---|---|
| `safetyreportid` (key) | text | `safetyreportid` | Links to `AdverseEventReport` |
| `drug_name_raw` (key) | text | `medicinalproduct` | Kept exactly as typed by the reporter; brand or generic, any language (#1, #2, #11) |
| `drug_role` (key) | `"suspect"`, `"concomitant"` or `"interacting"` | `drugcharacterization` | Raw codes are `1`, `2`, `3` |

## Field naming rules

- Raw, unchanged text ends in `_raw`, such as `drug_name_raw`.
- Fields with a unit include it in the name, such as `age_years`.
