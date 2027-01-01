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

Matched drug rows also carry `drug_rxcui`, `match_method` and `match_confidence`; see [Matched drugs](#matched-drugs).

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

### Matched drugs

`TrialIntervention` and `ReportedDrug` rows are curated only when the drug
matched RxNorm (models `MatchedTrialIntervention` and `MatchedReportedDrug`).
They add these fields; the rules are in `MATCHING_RULES.md`.

| Field | Type | Notes |
|---|---|---|
| `drug_name_clean` | text, optional | Output of `clean_drug_name()`; null for bracket-only names |
| `matched_on` | text | The string that matched: the clean name, or generic name from brackets |
| `drug_rxcui` | text | RxNorm concept the rule matched (brand, salt, ingredient, ...) |
| `match_method` | `ingredient_exact`, `rxnorm_exact` or `rxnorm_approx` | Which tier matched |
| `match_confidence` | number 0–1 | Fixed per tier (1.0 / 0.95 / 0.8); an ordering, not a probability |
| `approx_score` | number, optional | RxNav's approximate score, tier 3 only |
| `rxnorm_name`, `rxnorm_tty`, `rxnorm_status` | text, optional | Name, term type and status of the matched concept |
| `ingredient_rxcuis`, `ingredient_names` | list of text, at least one | Active ingredient(s); used to link drugs across sources |

## Quarantine

Rows that fail are not dropped: they go to `quarantine.parquet` with the raw
row kept as JSON. Code: `src/kidneyharm/curate.py`.

| Field | Notes |
|---|---|
| `entity` | `trial`, `trial_intervention`, `adverse_event_report` or `reported_drug` |
| `source`, `source_record_id`, `run_id` | Provenance, as above |
| `reason_code` | One of the codes below |
| `reason_detail` | Short human-readable explanation, such as `type DEVICE` |
| `raw_record` | The whole raw-table row as JSON text |

| `reason_code` | Meaning |
|---|---|
| `MISSING_ID` | No usable record ID |
| `BAD_DATE` | A date that cannot be parsed |
| `UNKNOWN_DRUG` | No RxNorm match under the matching rules |
| `NON_DRUG_INTERVENTION` | Trial intervention that is not a drug or biological (behavioral, device, dietary, procedure, ...), or a placebo/sham |
| `DUPLICATE_REPORT` | An older or repeated copy of a FAERS report; the highest `safetyreportversion` is kept, the first copy on a tie |
| `INVALID_FIELD` | Any other validation failure |

A report's drugs and a trial's interventions follow their parent into
quarantine with the parent's reason code.

## Field naming rules

- Raw, unchanged text ends in `_raw`, such as `drug_name_raw`.
- Fields with a unit include it in the name, such as `age_years`.
