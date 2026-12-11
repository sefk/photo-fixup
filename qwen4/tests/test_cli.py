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
    # All three files have no capture date in their metadata: date_missing.
    assert s["findings_total"] == 3
    assert s["by_issue"] == {"date_missing": 3}

    lines = [json.loads(l) for l in findings.read_text().splitlines() if l.strip()]
    assert {f["issue"] for f in lines} == {"date_missing"}
    by_id = {f["asset_id"]: f for f in lines}
    # The file name carries a full date with time: it is proposed.
    assert by_id["IMG_20110704_031209.jpg"]["proposed"]["date"].startswith("2011-07-04T03:12:09")
    assert by_id["nodate.jpg"]["proposed"] is None
    assert by_id["sub/x.jpg"]["proposed"] is None

    lines = [json.loads(l) for l in assets.read_text().splitlines() if l.strip()]
    assert {d["asset_id"] for d in lines} == {
        "IMG_20110704_031209.jpg", "nodate.jpg", "sub/x.jpg"
    }


def test_review_without_findings_exits_2(tmp_path, capsys):
    assert main(["review", "--out", str(tmp_path / "out")]) == 2
    assert "findings" in capsys.readouterr().err


def test_folder_and_library_mutually_exclusive(tmp_path):
    import pytest

    with pytest.raises(SystemExit):
        main(["analyze", "--folder", str(tmp_path), "--library", "/x",
              "--out", str(tmp_path / "out")])