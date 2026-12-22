# Matching rules: drug name → RxNorm

How a raw drug name from FAERS (`medicinalproduct`) or ClinicalTrials.gov (a
DRUG or BIOLOGICAL intervention name) is linked to an RxNorm concept. The rules
are applied **in order** and the first one that applies wins, so every match can
be explained by naming its rule.

Code: `src/kidneyharm/matching.py` (rules), `src/kidneyharm/rxnorm.py` (RxNav
lookups and cache), `src/kidneyharm/normalize.py` (name cleaning).

## Before matching

1. The raw name is kept unchanged (`drug_name_raw` / `intervention_name_raw`).
2. `clean_drug_name()` makes `drug_name_clean`: lowercase, no dose or form
   text, no bracketed text, combination separators turned into ` / `
   (rules and examples in `normalize.py` and `tests/test_normalize.py`).
3. Each cleaned name is looked up once in RxNav and every response is cached
   in `data/cache/rxnorm.sqlite`. Retired concepts are filled in from RxNav's
   history, so obsolete brands such as Lortab still roll up to ingredients.

## The tiers

| Order | `match_method` | Rule | `match_confidence` |
|---|---|---|---|
| 1 | `ingredient_exact` | RxNorm exact match (`rxcui.json?name=`) on the cleaned name, and the concept is an ingredient (term type `IN`) whose name equals the cleaned name | 1.0 |
| 2 | `rxnorm_exact` | Any other RxNorm exact match on the cleaned name: brand (`BN`), salt (`PIN`), combination (`MIN`), product | 0.95 |
| 3 | `rxnorm_approx` | RxNorm approximate match (`approximateTerm.json`) for a single-component name, accepted only if the score is **≥ 12** | 0.8 |
| — | *(none)* | Anything else → quarantine with reason `UNKNOWN_DRUG` | — |

Applies to every tier:

- **The concept must have at least one ingredient.** Ingredients are what
  link a drug across the two sources. A match with none is treated as no
  match. This rejects dose forms (`Drug Implant`), product groups, and
  concepts RxNav only knows from a licensed source and shows as
  `PROPRIETARY` (status `NotCurrent`).
- **Bracket fallback.** If the cleaned name fails all three tiers, the
  generic name FAERS often puts in brackets is tried next, through the same
  tiers: `INEXIUM [ESOMEPRAZOLE SODIUM]` → `esomeprazole sodium`. The column
  `matched_on` records which string matched. For combination names, bracket
  fallback is not used because it may omit components.
- Approximate combination matches are quarantined: a score alone cannot
  establish that every component is represented in the ingredient links.

`match_confidence` is a fixed value per tier. It orders the methods by how much
to trust them; it is **not a probability**. The approximate score is kept in
its own column (`approx_score`).

Columns on every matched row: `drug_rxcui` (the concept the rule matched),
`match_method`, `match_confidence`, `approx_score`, `rxnorm_name`,
`rxnorm_tty`, `rxnorm_status`, `ingredient_rxcuis`, `ingredient_names`,
`matched_on`. Linking across sources uses `ingredient_rxcuis`, so the brand
Januvia and the ingredient sitagliptin end up on the same ingredient.

## Examples

Real names from run `20261202T063948Z-24b420`. Each one is a test in
`tests/test_matching.py`, run against the saved RxNav responses in
`tests/fixtures/rxnorm_responses.json`.

**Matched**

| Raw name | Cleaned | Outcome | Matched concept | Ingredient(s) | Why |
|---|---|---|---|---|---|
| `FUROSEMIDE.` | furosemide | `ingredient_exact` (1.0) | 4603 furosemide (`IN`) | furosemide | Tier 1: the cleaned name is an RxNorm ingredient |
| `JANUVIA` | januvia | `rxnorm_exact` (0.95) | 638596 Januvia (`BN`) | sitagliptin | Tier 2: **a brand name that matched**, rolled up to its ingredient |
| `METFORMIN HYDROCHLORIDE.` | metformin hydrochloride | `rxnorm_exact` (0.95) | 235743 metformin hydrochloride (`PIN`) | metformin | Tier 2: exact match on a salt, so not tier 1 |
| `SANDIMMUN` | sandimmun | `rxnorm_approx` (0.8) | 202816 Sandimmune (`BN`) | cyclosporine | Tier 3: European spelling of the brand, score 13.8 ≥ 12 |
| `INEXIUM [ESOMEPRAZOLE SODIUM]` | inexium | `rxnorm_exact` (0.95) on `esomeprazole sodium` | 1294569 esomeprazole sodium (`PIN`) | esomeprazole | `inexium` → Nexium scores only 8.26, so the bracket fallback is tried and matches in tier 2 |

**Not matched → quarantine as `UNKNOWN_DRUG`**

| Raw name | Cleaned | Why |
|---|---|---|
| `LASILIX` | lasilix | **A name that didn't match:** French brand of furosemide; RxNav has no candidate at all |
| `PEPCID AC` | pepcid ac | Candidate scores 15.2 but is `PROPRIETARY` / `NotCurrent` with no ingredients |
| `LORTAB` | lortab | Real retired US brand (acetaminophen + hydrocodone), found through RxNav history, but the approximate score is 8.37 < 12. This is the threshold's cost |
| `HYDROCODONE BITARTRATE AND ACETAMINOPHEN` | hydrocodone bitartrate / acetaminophen | Combination; the whole string has no candidate with ingredients (see Known limitations) |

## Choosing the approximate threshold

RxNav's approximate score is a relevance number, not a percentage, and NLM
does not publish its formula. In this data the 688 approximate-only names
scored from 0.24 to 35.9 (median 10.4), with no visible gap between good and
bad matches. So the threshold was chosen by checking real matches by hand:

1. `scripts/sample_approx.py` drew 10 approximate-only names from each score
   band (fixed seed, cache only).
2. Each match was labelled correct (`y`) or not (`n`) by comparing the raw
   name with the matched ingredients. Rows with no ingredients were left
   blank, since rule "must have an ingredient" rejects them anyway.
   The labelled file is `docs/approx_sample_labelled.csv`.

Labelled rows with ingredients (39 of 70):

| Score band | Correct | Wrong | Share correct |
|---|---|---|---|
| 0–6 | 2 | 4 | 0.33 |
| 6–8 | 3 | 2 | 0.60 |
| 8–10 | 5 | 1 | 0.83 |
| 10–12 | 2 | 3 | 0.40 |
| 12–14 | 8 | 1 | 0.89 |
| 14–16 | 6 | 0 | 1.00 |
| 16+ | 2 | 0 | 1.00 |

At 12 or above, 16 of 17 labelled matches were correct; the exception was
`leflunomide / prednisone / d` → leflunomide, which omits prednisone and is
now rejected by the combination rule. Below 12, 12 of 22 were correct.
Wrong matches below 12 include `kivexa` → minoxidil,
`lendormin` → Tenormin (atenolol) and `prothiazine` → pipothiazine.

**Threshold: 12.** The cost is some correct matches below 12 that are now
quarantined, such as `calcitrol` → calcitriol and `pregablin` → pregabalin.
For data other people will use, a missing link is better than a wrong one.

Caveats:

- The sample is small: 5–9 labelled rows per band. 16/17 above 12 does not
  mean every match above 12 is right.
- Labels need drug knowledge (many names are non-US brands) and were made by
  one person.
- Scores are not comparable between queries; longer names tend to score
  higher. The threshold should be rechecked if the queries or the data change.

## Results on run `20261202T063948Z-24b420`

These counts predate the rule rejecting approximate combination matches.

Distinct raw drug names (FAERS + trial DRUG/BIOLOGICAL interventions): 1,868.

| Outcome | Names |
|---|---|
| `ingredient_exact` | 528 |
| `rxnorm_exact` | 558 |
| `rxnorm_approx` | 117 |
| `UNKNOWN_DRUG` | 665 |

26 of the matches came through the bracket fallback.

Why the 665 did not match:

| Reason | Names | Examples |
|---|---|---|
| Approximate score below 12 | 246 | HIRUDOID, REQUIP, PREDNISOLON |
| Candidate has no ingredients (mostly `PROPRIETARY` / `NotCurrent`) | 228 | WARAN, CORTANCYL, CALCIUM VITAMIN D |
| No candidate at all | 157 | DIAMICRON, PRAVADUAL, LASILIX |
| Combination, whole string unmatched | 33 | HYDROCODONE BITARTRATE AND ACETAMINOPHEN |
| Nothing left after cleaning | 1 | [THERAPY UNSPECIFIED] |

Most are non-US brands, which RxNorm (a US vocabulary) does not cover. Some
trial names here are placebos or study labels; Step 4 quarantines those as
`NON_DRUG_INTERVENTION` instead.

## Known limitations

- Combination names are only tried as a whole string and require an exact match. Matching each part
  separately would link names like `HYDROCODONE BITARTRATE AND ACETAMINOPHEN`.
- A manufacturer name written between carets is not removed by the cleaner
  (`ATORVASTATIN ^TEVA^` → `atorvastatin ^teva^`). Only one entry in this run
  has one, so there is no rule for it yet. Manufacturer names in brackets,
  such as `(MYLAN)`, are already removed with the other bracketed text.
- Non-US brands depend on RxNorm. A national drug vocabulary would be needed
  to go further.
