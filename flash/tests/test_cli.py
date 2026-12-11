import json
import os

from fixturegen import make_photo
from photofix.cli import main


def test_analyze_folder_writes_outputs(tmp_path):
    folder = tmp_path / "pics"
    out = tmp_path / "out"
    make_photo(str(folder / "a.jpg"), date="2011-07-04T03:12:09", offset="-07:00")
    make_photo(str(folder / "sub" / "b.jpg"), date=None)

    code = main(["analyze", "--folder", str(folder), "--out", str(out), "--no-progress"])

    assert code == 0
    for name in ("findings.jsonl", "assets.jsonl", "summary.json"):
        assert (out / name).exists(), name

    with open(out / "summary.json", encoding="utf-8") as handle:
        summary = json.load(handle)
    assert summary["mode"] == "folder"
    assert summary["source"] == os.path.abspath(str(folder))
    assert summary["assets_scanned"] == 2
    # a.jpg has a consistent capture date; b.jpg has none, so its shown date
    # is the file's modification time - that is one date_missing finding.
    rows = [json.loads(line)
            for line in (out / "findings.jsonl").read_text(encoding="utf-8").splitlines()
            if line]
    assert summary["findings_total"] == 1
    assert [(r["asset_id"], r["issue"]) for r in rows] == [("sub/b.jpg", "date_missing")]

    assets = [json.loads(line) for line in
              (out / "assets.jsonl").read_text(encoding="utf-8").splitlines() if line]
    assert [a["asset_id"] for a in assets] == ["a.jpg", "sub/b.jpg"]


def test_analyze_folder_is_cached_on_second_run(tmp_path, monkeypatch):
    folder = tmp_path / "pics"
    out = tmp_path / "out"
    make_photo(str(folder / "a.jpg"), date="2011-07-04T03:12:09")

    assert main(["analyze", "--folder", str(folder), "--out", str(out),
                 "--no-progress"]) == 0

    from photofix import scan_folder

    def boom(paths):  # pragma: no cover - must not run
        raise AssertionError("exiftool should not rerun")

    monkeypatch.setattr(scan_folder, "run_exiftool", boom)
    assert main(["analyze", "--folder", str(folder), "--out", str(out),
                 "--no-progress"]) == 0


def test_library_and_later_commands_exit_two(tmp_path):
    assert main(["analyze", "--library", "/nope.photoslibrary", "--out",
                 str(tmp_path / "o")]) == 2
    assert main(["review", "--out", str(tmp_path / "o")]) == 2
    assert main(["apply", "--out", str(tmp_path / "o"), "--dry-run"]) == 2
    assert main(["undo", "--out", str(tmp_path / "o")]) == 2
