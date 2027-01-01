# kidney-data-harmonizer

Which drugs appear in kidney disease trials, and how many kidney-related adverse event reports mention them?

This project pulls chronic kidney disease trials from ClinicalTrials.gov and kidney-related adverse event reports from openFDA (FAERS), links the drug names in both sources to the same RxNorm concepts, and produces validated tables where every row can be traced back to the raw file it came from. Nothing is dropped silently: each record either passes validation or goes to a quarantine table with a reason.

It is a small, public-data project meant to show an approach to messy biomedical data (schema design, normalization, validation and provenance), not a production system.

> **FAERS caveat:** an adverse event report means a patient was taking a drug when something happened. It does not show that the drug caused the event, and report counts are not rates.

## Status

| Session | Scope | Status |
|---|---|---|
| 1 | Sample pulls and data profiling ([`docs/DATA_PROFILE.md`](docs/DATA_PROFILE.md)) | Done |
| 2 | Canonical schema, raw ingestion with a manifest, raw tables with provenance ([`docs/SCHEMA.md`](docs/SCHEMA.md)) | Done |
| 3 | Drug name normalization, RxNorm matching tiers, validation and quarantine ([`docs/MATCHING_RULES.md`](docs/MATCHING_RULES.md)) | Done |
| 4 | Versioned snapshots, schema evolution and lineage | Next |
| 5 | Data quality report and CI | Planned |
| 6 | Diagram, results and write-up | Planned |

## How it works

```mermaid
flowchart LR
  A[ClinicalTrials.gov API] --> R[Raw pages + manifest<br/>data/raw]
  B[openFDA FAERS API] --> R
  R --> T[Raw tables, all strings<br/>data/raw_tables]
  T --> N[Clean names +<br/>RxNorm lookup, cached]
  N --> V{Pydantic validation<br/>+ matching tiers}
  V -->|pass| C[Curated tables<br/>data/curated]
  V -->|fail| Q[Quarantine<br/>with reason code]
```

1. **Fetch.** API responses are saved byte for byte, never edited, with a `manifest.json` per run. One `run_id` covers both sources.
2. **Flatten.** Raw JSON becomes Parquet tables where every value is still a string. Each row carries its source, record ID, retrieval time, run ID and the file it came from.
3. **Normalize and match.** Drug names are cleaned (case, dose and form text, brackets, combinations) and looked up in NLM RxNorm, with every response cached locally.
4. **Validate and curate.** Rows that pass their Pydantic model go to curated tables; everything else goes to quarantine with a reason code and the raw row kept as JSON.

## The data problems it handles

[`docs/DATA_PROFILE.md`](docs/DATA_PROFILE.md) lists 12 problems found in the samples, each with evidence. The main ones:

- Brand names vs. generics: 26% of FAERS drug entries in the sample were typed as a brand name.
- No exact overlap: none of the 13 trial drug names matched any of the 114 FAERS names before normalization.
- Dose and form text in names (`Empagliflozin 10 mg`), combination products (`JANUMET`), non-English spellings (`CISPLATINE`).
- Partial dates (`YYYY-MM`), ages stored with separate unit codes, duplicate and re-versioned FAERS reports.

## Matching drug names to RxNorm

Rules are applied in order and the first that applies wins, so every match can be explained by naming its rule. Full rules and examples: [`docs/MATCHING_RULES.md`](docs/MATCHING_RULES.md).

| Order | `match_method` | Rule |
|---|---|---|
| 1 | `ingredient_exact` | Exact match on an RxNorm ingredient with the same name |
| 2 | `rxnorm_exact` | Any other exact match: brand, salt, combination, product |
| 3 | `rxnorm_approx` | Approximate match for a single-component name, score 12 or higher |
| — | none | Quarantined as `UNKNOWN_DRUG` |

Every match must link to at least one ingredient, since ingredients are what connect a drug across the two sources. The approximate-match threshold of 12 comes from a hand-labelled sample ([`docs/approx_sample_labelled.csv`](docs/approx_sample_labelled.csv)): 16 of 17 labelled matches scoring 12 or higher were correct, against 12 of 22 below it.

## Quarantine reason codes

| Code | Meaning |
|---|---|
| `MISSING_ID` | No usable record ID |
| `BAD_DATE` | A date that cannot be parsed |
| `UNKNOWN_DRUG` | No RxNorm match under the matching rules |
| `NON_DRUG_INTERVENTION` | A trial intervention that is not a drug, or is a placebo or sham |
| `DUPLICATE_REPORT` | An older or repeated copy of a FAERS report; the highest version is kept |
| `INVALID_FIELD` | Any other validation failure |

Child rows (a report's drugs, a trial's interventions) follow their parent into quarantine with the parent's reason.

## Run it

Requires Python 3.11 or later.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install -e .

python -m kidneyharm.fetch        # download raw pages (3 per source and search term by default)
python -m kidneyharm.flatten      # raw pages -> raw Parquet tables
python -m kidneyharm.rxnorm       # look up and cache drug names in RxNorm
python -m kidneyharm.matching     # optional: counts per matching tier (uses the cache only)
python -m kidneyharm.curate       # curated tables + quarantine

pytest                            # 107 tests
```

Outputs land in `data/curated/<run_id>/`: `trials`, `trial_interventions`, `adverse_event_reports`, `reported_drugs` and `quarantine`, all Parquet. Raw, intermediate and curated data are not committed; the small samples in `data/samples/` are.

## Project layout

```
src/kidneyharm/   fetch, flatten, normalize, rxnorm, matching, curate, schema
tests/            unit tests, with recorded RxNav responses as fixtures
docs/             data profile, schema, matching rules, labelled sample
scripts/          profiling and sampling helpers
data/samples/     small committed samples
```

## Data sources

- [ClinicalTrials.gov API](https://clinicaltrials.gov/data-api/api), searched for chronic kidney disease.
- [openFDA drug adverse event API](https://open.fda.gov/apis/drug/event/) (FAERS), searched for the reactions "acute kidney injury" and "chronic kidney disease".
- [RxNorm via NLM RxNav](https://lhncbc.nlm.nih.gov/RxNav/), for drug name normalization.

Public data only; no patient-identifiable data. Check each source's terms before reusing the data.

## What's next

Versioned snapshots with a manifest and a schema change that keeps old versions readable (session 4), a data quality report and GitHub Actions CI (session 5), then results and a write-up, including what would change at larger scale (session 6).

## License

MIT
