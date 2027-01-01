"""clean_drug_name: raw -> clean examples taken from the real data (DATA_PROFILE.md
and data/raw_tables). The problem number (#) refers to DATA_PROFILE.md."""

import pytest

from kidneyharm.normalize import bracketed_text, clean_drug_name, split_combination


@pytest.mark.parametrize("raw, clean", [
    # case and punctuation (#2)
    ("METFORMIN HYDROCHLORIDE.", "metformin hydrochloride"),
    ("Epoetin Alfa", "epoetin alfa"),
    ("  FUROSEMIDE.  ", "furosemide"),
    # dose and form text (#3)
    ("Empagliflozin 10 mg", "empagliflozin"),
    ("Empagliflozin 25mg", "empagliflozin"),
    ("Semaglutide Pen", "semaglutide"),
    ("RENITEC 20MG, TABLET", "renitec"),
    ("paricalcitol capsule", "paricalcitol"),
    ("Difelikefalin Injection", "difelikefalin"),
    ("ESCITALOPRAM 20 MG", "escitalopram"),
    # bracketed text
    ("CALCIUM (UNSPECIFIED)", "calcium"),
    ("HD-003 (800mg/day)", "hd-003"),
    ("Lanthanum carbonate Chewable Tablets (Fosrenol)", "lanthanum carbonate"),
    ("ACETYLSALICYLIC ACID({=100 MG)", "acetylsalicylic acid"),
    ("INEXIUM [ESOMEPRAZOLE SODIUM]", "inexium"),
    # combination products (#4)
    ("Telmisartan/Rosuvastatin 40/10mg", "telmisartan / rosuvastatin"),
    ("ACETAMINOPHEN W/HYDROCODONE", "acetaminophen / hydrocodone"),
    ("HYDROCODONE BITARTRATE AND ACETAMINOPHEN", "hydrocodone bitartrate / acetaminophen"),
    ("COOLMETEC 40 MG/ 12.5 MG", "coolmetec"),
    ("VITAMIN D NOS/CALCIUM CARBONATE", "vitamin d / calcium carbonate"),
    ("CYCLOPHOSPHAMIDE FOR INJECTION, USP", "cyclophosphamide"),
    # salt abbreviation, FAERS codes, trademark symbols
    ("TRAMADOL HCL", "tramadol hydrochloride"),
    ("ACYCLOVIR                          /00587301/", "acyclovir"),
    ("Sensipar®", "sensipar"),
    # names that should pass through unchanged apart from case (#1, #11)
    ("JANUVIA", "januvia"),
    ("CISPLATINE", "cisplatine"),
])
def test_clean_drug_name(raw, clean):
    assert clean_drug_name(raw) == clean


@pytest.mark.parametrize("raw", [None, "", "   ", "20 mg", "(UNSPECIFIED)", "Tablet"])
def test_nothing_left_returns_none(raw):
    assert clean_drug_name(raw) is None


@pytest.mark.xfail(reason="known limitation: bracket removal breaks chemical names like this")
def test_vitamin_d_chemical_name():
    assert clean_drug_name("1,25(OH)2 Vitamin D3") == "1,25(oh)2 vitamin d3"


def test_split_combination():
    assert split_combination("acetaminophen / hydrocodone") == ["acetaminophen", "hydrocodone"]
    assert split_combination("furosemide") == ["furosemide"]
    assert split_combination(None) == []


@pytest.mark.parametrize("raw, found", [
    ("INEXIUM [ESOMEPRAZOLE SODIUM]", ["esomeprazole sodium"]),
    ("ACYCLOVIR [ACICLOVIR]", ["aciclovir"]),
    ("GOLTOR 10/40 MG (SIMVASTATINE)", ["simvastatine"]),
    ("CALCIUM (UNSPECIFIED)", []),
    ("TRIMETHOPRIM (UNKNOWN)", []),
    ("FUROSEMIDE.", []),
])
def test_bracketed_text(raw, found):
    assert bracketed_text(raw) == found
