"""RxNorm lookups from a fixture cache: real RxNav responses saved in
tests/fixtures/rxnorm_responses.json. These tests never call the live API."""

import json
from pathlib import Path

import pytest

from kidneyharm.rxnorm import RxNormClient

FIXTURE = Path(__file__).parent / "fixtures" / "rxnorm_responses.json"


@pytest.fixture
def client(tmp_path):
    """An offline client whose cache holds only the fixture responses."""
    c = RxNormClient(tmp_path / "rxnorm.sqlite", offline=True)
    rows = json.loads(FIXTURE.read_text())
    c.db.executemany(
        "INSERT INTO responses VALUES (?, ?, ?, 'fixture')",
        [(r["endpoint"], r["query"], r["body"]) for r in rows],
    )
    return c


def test_exact_match_brand_rolls_up_to_ingredient(client):
    r = client.lookup("januvia")
    assert r["exact_rxcui"] == "638596"
    assert r["concept"] == {"name": "Januvia", "tty": "BN", "status": "Active"}
    assert [i["name"] for i in r["ingredients"]] == ["sitagliptin"]


def test_salt_rolls_up_to_ingredient(client):
    r = client.lookup("metformin hydrochloride")
    assert r["concept"]["tty"] == "PIN"
    assert [i["name"] for i in r["ingredients"]] == ["metformin"]


def test_combination_has_several_ingredients(client):
    r = client.lookup("acetaminophen / hydrocodone")
    assert r["concept"]["tty"] == "MIN"
    assert {i["name"] for i in r["ingredients"]} == {"acetaminophen", "hydrocodone"}


def test_approximate_match_has_a_score(client):
    r = client.lookup("inexium")
    assert r["exact_rxcui"] is None
    assert r["approx_rxcui"] == "284799"
    assert r["approx_score"] == pytest.approx(8.26, abs=0.01)
    assert r["concept"]["name"] == "Nexium"


def test_retired_brand_rolls_up_through_history(client):
    # properties.json is empty for Lortab; historystatus.json still has its ingredients
    r = client.lookup("lortab")
    assert r["approx_rxcui"] == "144254"
    assert r["concept"] == {"name": "Lortab", "tty": "BN", "status": "Obsolete"}
    assert {i["name"] for i in r["ingredients"]} == {"acetaminophen", "hydrocodone"}


def test_no_match_at_all(client):
    r = client.lookup("lasilix")
    assert r["exact_rxcui"] is None and r["approx_rxcui"] is None
    assert r["concept"] is None and r["ingredients"] == []


def test_offline_client_never_calls_the_api(client):
    with pytest.raises(LookupError, match="not in cache"):
        client.lookup("a name that is not in the fixture")
    assert client.live_calls == 0
