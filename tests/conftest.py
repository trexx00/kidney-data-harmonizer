"""Shared fixtures. `rxnorm_client` is an offline RxNormClient whose cache holds
only the real RxNav responses saved in tests/fixtures/rxnorm_responses.json,
so no test ever calls the live API."""

import json
from pathlib import Path

import pytest

from kidneyharm.rxnorm import RxNormClient

FIXTURE = Path(__file__).parent / "fixtures" / "rxnorm_responses.json"


@pytest.fixture
def rxnorm_client(tmp_path):
    c = RxNormClient(tmp_path / "rxnorm.sqlite", offline=True)
    rows = json.loads(FIXTURE.read_text())
    c.db.executemany(
        "INSERT INTO responses VALUES (?, ?, ?, 'fixture')",
        [(r["endpoint"], r["query"], r["body"]) for r in rows],
    )
    return c
