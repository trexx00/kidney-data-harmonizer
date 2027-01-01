"""Clean raw drug names before RxNorm lookup.

clean_drug_name() never changes the raw value; the pipeline keeps the raw name
in its own column (drug_name_raw / intervention_name_raw) and stores the result
of this function next to it as drug_name_clean.

Rules, in order (examples from data/raw_tables, see tests/test_normalize.py):
  1. empty or missing -> None
  2. lowercase; drop trademark symbols and FAERS codes like /00587301/
  3. drop bracketed text: (...), [...], {...}
  4. drop dose text: 20mg, 40/10 mg, 800mg/day, 1 ml/ml, 0.1 %
  5. drop dosage-form words (tablet, capsule, injection, ...) and tags (usp, nos)
  6. expand the salt abbreviation hcl -> hydrochloride (RxNorm's spelling)
  7. combination separators (/, w/, and, +, &, ", ") -> " / "; empty parts dropped
  8. trim leftover punctuation and spaces
"""

import re

_TRADEMARKS = re.compile(r"[®™©]")
_FAERS_CODE = re.compile(r"/\s*\d{5,}\s*/")
_BRACKETED = re.compile(r"\([^()]*\)|\[[^\[\]]*\]|\{[^{}]*\}")
_BRACKET_CONTENT = re.compile(r"[\(\[\{]([^()\[\]{}]*)[\)\]\}]")

_NUMBER = r"\d+(?:[.,]\d+)?"
_UNIT = r"(?:mg|mcg|µg|μg|ug|g|kg|ml|l|iu|units?|meq|mmol|%)"
_DOSE = re.compile(
    rf"{_NUMBER}(?:\s*/\s*{_NUMBER})*\s*{_UNIT}"          # 20mg, 40/10 mg, 0.1 %
    rf"(?:\s*/\s*(?:{_NUMBER}\s*)?(?:{_UNIT}|day|d|h|hr|dose))?"  # /ml, /day, /5 ml
    r"(?![a-z])"
)

_FORMS = re.compile(r"\b(?:" + "|".join([
    r"film[- ]coated", r"extended[- ]release", r"delayed[- ]release", r"modified[- ]release",
    r"prefilled syringes?", r"pre-filled syringes?", r"chewable",
    r"tablets?", r"tabs?", r"capsules?", r"caps", r"injections?", r"injectable", r"infusion",
    r"solution", r"suspension", r"syrup", r"oral", r"cream", r"ointment", r"gel", r"patch",
    r"drops", r"inhaler", r"pen", r"vials?", r"powder", r"for injection",
]) + r")\b")

# Pharmacopoeia and "not otherwise specified" tags: CYCLOPHOSPHAMIDE ..., USP
_TAGS = re.compile(r"\b(?:usp|bp|nos|ph\.?\s?eur\.?)(?![a-z])")

_SEPARATORS = re.compile(r"\s*(?:/|\bw/|\+|&|,\s|\band\b|\bwith\b)\s*")


def clean_drug_name(raw: str | None) -> str | None:
    """Return a cleaned name for RxNorm lookup, or None if nothing is left."""
    if raw is None:
        return None
    name = raw.lower()
    name = _TRADEMARKS.sub("", name)
    name = _FAERS_CODE.sub(" ", name)
    previous = None
    while previous != name:                      # nested brackets: remove innermost first
        previous, name = name, _BRACKETED.sub(" ", name)
    name = _DOSE.sub(" ", name)
    name = _FORMS.sub(" ", name)
    name = _TAGS.sub(" ", name)
    name = re.sub(r"\bhcl\b", "hydrochloride", name)
    parts = [_tidy(p) for p in _SEPARATORS.split(name)]
    parts = list(dict.fromkeys(p for p in parts if p))   # drop empty and repeated parts
    return " / ".join(parts) or None


def split_combination(clean: str | None) -> list[str]:
    """'acetaminophen / hydrocodone' -> ['acetaminophen', 'hydrocodone']."""
    return clean.split(" / ") if clean else []


def bracketed_text(raw: str | None) -> list[str]:
    """Text inside brackets, cleaned. FAERS often puts the generic name there:
    'INEXIUM [ESOMEPRAZOLE SODIUM]' -> ['esomeprazole sodium']. Used as a
    fallback lookup when the main cleaned name doesn't match."""
    if not raw:
        return []
    found = (clean_drug_name(text) for text in _BRACKET_CONTENT.findall(raw))
    return [name for name in found if name and name not in _FILLER]


# Bracket contents in FAERS that say nothing about the drug.
_FILLER = {"unspecified", "unknown", "nos", "not specified", "generic"}


def _tidy(part: str) -> str:
    part = re.sub(r"\s+", " ", part)
    return part.strip(" .,;:-/")
