import json

from photofix.cli import main

from fixtures import make_image


def test_analyze_folder(tmp_path):
    root = tmp_path / "photos"
    out = tmp_path / "out"
    make_image(root / "IMG_20110704_031209.jpg", date=None)
    make_image(root / "nodate.jpg")
    make_image(root / "sub" / "x.jpg", color="blue")

    rc = main(["analyze", "--folder", str(root), "--out", str(out)])
    assert rc == 0

    findings = out / "findings.jsonl"
    summary = out / "summary.json"
    assets = out / "assets.jsonl"
    assert findings.exists()
    assert summary.exists()
    assert assets.exists()

    s = json.loads(summary.read_text())
    assert s["assets_scanned"] == 3
    assert s["mode"] == "folder"
    assert s["source"] == str(root)
    assert s["findings_total"] == 0

    lines = [json.loads(l) for l in assets.read_text().splitlines() if l.strip()]
    assert {d["asset_id"] for d in lines} == {
        "IMG_20110704_031209.jpg", "nodate.jpg", "sub/x.jpg"
    }


def test_review_not_implemented(tmp_path):
    assert main(["review", "--out", str(tmp_path / "out")]) == 1


def test_folder_and_library_mutually_exclusive(tmp_path):
    import pytest

    with pytest.raises(SystemExit):
        main(["analyze", "--folder", str(tmp_path), "--library", "/x",
              "--out", str(tmp_path / "out")])