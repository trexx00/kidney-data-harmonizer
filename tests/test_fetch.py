import json

from kidneyharm import fetch as fetch_mod


class FakeResponse:
    status_code = 200
    url = "https://api.fda.gov/drug/event.json"
    content = b'{"meta":{"results":{"total":1}}}'

    def raise_for_status(self):
        pass

    def json(self):
        return {"meta": {"results": {"total": 1}}}


def test_openfda_page_filenames_are_unique_for_slug_collisions(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_mod, "RAW_DIR", tmp_path)
    monkeypatch.setattr(fetch_mod, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(fetch_mod.requests, "get", lambda *args, **kwargs: FakeResponse())

    run_id = "20261202T000000Z-test"
    run_dir = fetch_mod.fetch_openfda(
        run_id, ["acute kidney injury", "acute-kidney-injury"], max_pages=1
    )

    manifest = json.loads((run_dir / "manifest.json").read_text())
    filenames = [entry["file"] for entry in manifest["files"]]
    assert filenames == [
        "acute-kidney-injury_page_0001.json",
        "acute-kidney-injury_page_0002.json",
    ]
    assert all((run_dir / filename).exists() for filename in filenames)
