import importlib.util
from pathlib import Path

import pandas as pd
import pytest

spec = importlib.util.spec_from_file_location(
    "sample_approx", Path(__file__).resolve().parents[1] / "scripts" / "sample_approx.py"
)
sample_approx = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sample_approx)


@pytest.mark.parametrize("scores, expected", [
    ([2.0, 3.0] + [7.0] * 12, 12),
    ([], 0),
])
def test_sample_limits_each_band_and_handles_no_candidates(tmp_path, monkeypatch, scores, expected):
    (tmp_path / "run").mkdir()

    class Client:
        live_calls = 0

        def __init__(self, offline):
            assert offline

        def lookup(self, name):
            return {"name": name, "approx_score": scores[int(name)], "exact_rxcui": None,
                    "approx_rxcui": name, "concept": {"name": name, "tty": "IN", "status": "Active"},
                    "ingredients": [{"name": name}]}

    monkeypatch.setattr(sample_approx, "TABLES_DIR", tmp_path)
    monkeypatch.setattr(sample_approx, "ROOT", tmp_path)
    monkeypatch.setattr(sample_approx, "OUT", tmp_path / "sample.csv")
    monkeypatch.setattr(sample_approx, "RxNormClient", Client)
    monkeypatch.setattr(sample_approx, "names_to_look_up", lambda run_dir: map(str, range(len(scores))))
    sample_approx.main()
    result = pd.read_csv(tmp_path / "sample.csv")
    assert len(result) == expected
    if scores:
        assert (result["score"] < 6).sum() == 2
        assert (result["score"] > 6).sum() == 10
