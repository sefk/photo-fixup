"""apply/undo on real JPEGs in a temp folder (folder mode), plus fake library."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess

import pytest
from fixturegen import make_photo
from photofix import decisions
from photofix.apply import FolderBackend, PhotosBackend, apply, plan, undo
from photofix.cli import main


# ---------------------------------------------------------------- helpers


def sha1(path) -> str:
    return hashlib.sha1(open(str(path), "rb").read()).hexdigest()


def tags(path, *names) -> dict:
    cmd = ["exiftool", "-json", "-n", *names, str(path)]
    out = subprocess.run(cmd, capture_output=True, text=True).stdout
    records = json.loads(out or "[]")
    return records[0] if records else {}


def finding(
    fid: str,
    asset_id: str,
    path: str,
    issue: str,
    proposed,
    category: str = "date",
) -> dict:
    return {
        "id": fid,
        "asset_id": asset_id,
        "path": str(path),
        "category": category,
        "issue": issue,
        "current": {"date": None, "lat": None, "lon": None},
        "proposed": proposed,
        "confidence": 0.9,
        "evidence": "test",
    }


def write_out(out, findings: list[dict], mode: str = "folder", source: str = "/tmp") -> str:
    """A minimal OUT directory: findings.jsonl + summary.json."""

    os.makedirs(str(out), exist_ok=True)
    with open(os.path.join(str(out), "findings.jsonl"), "w", encoding="utf-8") as handle:
        for row in findings:
            handle.write(json.dumps(row, sort_keys=True) + "\n")
    summary = {"mode": mode, "source": str(source), "assets_scanned": len(findings)}
    with open(os.path.join(str(out), "summary.json"), "w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2)
    return str(out)


NEW_DATE = "2011-07-04T03:12:09-07:00"


@pytest.fixture()
def folder_out(tmp_path):
    """One photo with a wrong date and no location, analyzed into an OUT dir."""

    folder = tmp_path / "pics"
    out = tmp_path / "out"
    photo = make_photo(
        str(folder / "a.jpg"), date="1980-01-01T00:00:00", file_mtime="2011-07-04T03:12:09"
    )
    assert main(["analyze", "--folder", str(folder), "--out", str(out),
                 "--no-progress"]) == 0

    row = finding("f-date", "a.jpg", photo, "date_implausible", {"date": NEW_DATE})
    with open(str(out / "findings.jsonl"), "w", encoding="utf-8") as handle:
        handle.write(json.dumps(row, sort_keys=True) + "\n")
    return {"folder": folder, "out": str(out), "photo": photo, "finding": row["id"]}


# ---------------------------------------------------------------- dry run


def test_dry_run_prints_and_changes_nothing(folder_out, capsys):
    out, photo = folder_out["out"], folder_out["photo"]
    decisions.record(out, [folder_out["finding"]], "approved")
    before = sha1(photo)

    counts = apply(out, dry_run=True)
    printed = capsys.readouterr().out

    assert counts["applied"] == 0
    assert "would set a.jpg" in printed
    assert NEW_DATE in printed
    assert sha1(photo) == before
    assert not os.path.exists(os.path.join(out, "undo.jsonl"))
    assert not os.path.exists(os.path.join(out, "applied.json"))


# ---------------------------------------------------------------- approval


def test_apply_touches_only_approved(tmp_path):
    folder = tmp_path / "pics"
    out = tmp_path / "out"
    approved = make_photo(str(folder / "yes.jpg"), date="1980-01-01T00:00:00")
    rejected = make_photo(str(folder / "no.jpg"), date="1980-01-01T00:00:00")
    undecided = make_photo(str(folder / "maybe.jpg"), date="1980-01-01T00:00:00")

    rows = [
        finding("f-yes", "yes.jpg", approved, "date_implausible", {"date": NEW_DATE}),
        finding("f-no", "no.jpg", rejected, "date_implausible", {"date": NEW_DATE}),
        finding("f-maybe", "maybe.jpg", undecided, "date_implausible",
                {"date": NEW_DATE}),
    ]
    write_out(out, rows)
    decisions.record(out, ["f-yes"], "approved")
    decisions.record(out, ["f-no"], "rejected")

    counts = apply(out)

    assert counts == {"applied": 1, "already": 0, "skipped": 0, "failed": 0}
    assert tags(approved, "-DateTimeOriginal")["DateTimeOriginal"] == "2011:07:04 03:12:09"
    for untouched in (rejected, undecided):
        assert tags(untouched, "-DateTimeOriginal")["DateTimeOriginal"] == \
            "1980:01:01 00:00:00"


def test_apply_writes_the_proposed_values(folder_out):
    out, photo = folder_out["out"], folder_out["photo"]
    decisions.record(out, [folder_out["finding"]], "approved")

    apply(out)

    read = tags(photo, "-DateTimeOriginal", "-CreateDate", "-OffsetTimeOriginal",
                "-FileModifyDate")
    assert read["DateTimeOriginal"] == "2011:07:04 03:12:09"
    assert read["CreateDate"] == "2011:07:04 03:12:09"
    assert read["OffsetTimeOriginal"] == "-07:00"
    # -P kept the original modification time, as analyze saw it.
    assert read["FileModifyDate"].startswith("2011:07:04 03:12:09")

    applied = json.load(open(os.path.join(out, "applied.json"), encoding="utf-8"))
    assert applied[folder_out["finding"]]["set"] == {"date": NEW_DATE}


def test_second_apply_changes_nothing(folder_out):
    out, photo = folder_out["out"], folder_out["photo"]
    decisions.record(out, [folder_out["finding"]], "approved")

    apply(out)
    after_first = sha1(photo)
    counts = apply(out)

    assert counts["already"] == 1
    assert counts["applied"] == 0
    assert sha1(photo) == after_first


def test_apply_skips_findings_without_a_proposal(tmp_path, capsys):
    folder = tmp_path / "pics"
    out = tmp_path / "out"
    photo = make_photo(str(folder / "a.jpg"), date=None)
    write_out(out, [finding("f-none", "a.jpg", photo, "date_missing", None)])
    decisions.record(out, ["f-none"], "approved")

    counts = apply(out)
    printed = capsys.readouterr().out

    assert counts["skipped"] == 1 and counts["applied"] == 0
    assert "no proposal" in printed
    assert not os.path.exists(os.path.join(out, "undo.jsonl"))


# ---------------------------------------------------------------- undo


def test_undo_restores_original_values(tmp_path):
    folder = tmp_path / "pics"
    out = tmp_path / "out"
    photo = make_photo(str(folder / "a.jpg"), date="1980-01-01T00:00:00",
                       file_mtime="2011-07-04T03:12:09")
    write_out(out, [finding("f-1", "a.jpg", photo, "date_implausible",
                            {"date": NEW_DATE, "lat": 37.5, "lon": -122.25},
                            category="date")])
    decisions.record(out, ["f-1"], "approved")

    apply(out)
    assert tags(photo, "-GPSPosition").get("GPSPosition") == "37.5 -122.25"

    counts = undo(out)
    read = tags(photo, "-DateTimeOriginal", "-GPSLatitude", "-GPSPosition")

    assert counts["restored"] == 1 and counts["failed"] == 0
    assert read["DateTimeOriginal"] == "1980:01:01 00:00:00"
    assert "GPSLatitude" not in read and "GPSPosition" not in read
    assert json.load(open(os.path.join(out, "applied.json"), encoding="utf-8")) == {}

    again = undo(out)
    assert again["restored"] == 0
    assert tags(photo, "-DateTimeOriginal")["DateTimeOriginal"] == "1980:01:01 00:00:00"


def test_undo_keeps_the_audit_log_with_undone_markers(tmp_path):
    folder = tmp_path / "pics"
    out = tmp_path / "out"
    photo = make_photo(str(folder / "a.jpg"), date="1980-01-01T00:00:00")
    write_out(out, [finding("f-1", "a.jpg", photo, "date_implausible", {"date": NEW_DATE})])
    decisions.record(out, ["f-1"], "approved")

    apply(out)
    undo(out)

    lines = [json.loads(line) for line in
             open(os.path.join(out, "undo.jsonl"), encoding="utf-8") if line.strip()]
    assert lines[0]["finding_id"] == "f-1" and "prior" in lines[0]
    assert any(row.get("undone") == "f-1" for row in lines)


def test_clearing_a_location_and_undo(tmp_path):
    folder = tmp_path / "pics"
    out = tmp_path / "out"
    photo = make_photo(str(folder / "a.jpg"), date="2011-07-04T03:12:09",
                       gps=(37.5, -122.25))
    write_out(out, [finding("f-loc", "a.jpg", photo, "location_invalid",
                            {"lat": None, "lon": None}, category="location")])
    decisions.record(out, ["f-loc"], "approved")

    counts = apply(out)
    after = tags(photo, "-GPSLatitude", "-GPSLongitude", "-GPSPosition",
                 "-DateTimeOriginal")

    assert counts["applied"] == 1
    assert "GPSLatitude" not in after and "GPSPosition" not in after
    assert after["DateTimeOriginal"] == "2011:07:04 03:12:09"

    undo(out)
    back = tags(photo, "-GPSLatitude", "-GPSLongitudeRef")

    assert back["GPSLatitude"] == 37.5 and back["GPSLongitudeRef"] == "W"


def test_undo_restores_the_earliest_prior_of_several_runs(tmp_path):
    from photofix.apply import _restore_targets

    entries = [
        {"finding_id": "f-1", "asset_id": "a.jpg", "path": "/x/a.jpg",
         "prior": {"DateTimeOriginal": "1980:01:01 00:00:00"}, "set": {}},
        {"finding_id": "f-2", "asset_id": "b.jpg", "path": "/x/b.jpg",
         "prior": {"DateTimeOriginal": "2001:01:01 00:00:00"}, "set": {}},
        {"finding_id": "f-1", "asset_id": "a.jpg", "path": "/x/a.jpg",
         "prior": {"DateTimeOriginal": "1995:05:05 00:00:00"}, "set": {}},
    ]
    targets = _restore_targets(entries, {"f-1": {}, "f-2": {}})

    assert [t["finding_id"] for t in targets] == ["f-2", "f-1"]
    assert targets[1]["prior"]["DateTimeOriginal"] == "1980:01:01 00:00:00"


# ---------------------------------------------------------------- safety


def test_folder_apply_refuses_paths_inside_a_photoslibrary(tmp_path, capsys):
    bundle = tmp_path / "Photos Library.photoslibrary" / "originals"
    out = tmp_path / "out"
    photo = make_photo(str(bundle / "a.jpg"), date="1980-01-01T00:00:00")
    write_out(out, [finding("f-1", "a.jpg", photo, "date_implausible",
                            {"date": NEW_DATE})],
              source=str(tmp_path / "Photos Library.photoslibrary"))
    decisions.record(out, ["f-1"], "approved")
    before = sha1(photo)

    counts = apply(out)
    assert main(["apply", "--out", str(out)]) == 1

    assert counts["failed"] == 1 and counts["applied"] == 0
    assert sha1(photo) == before
    assert ".photoslibrary" in capsys.readouterr().err
    assert not os.path.exists(os.path.join(out, "undo.jsonl"))


def test_undo_refuses_paths_inside_a_photoslibrary(tmp_path):
    from photofix.apply import append_undo_entry

    bundle = tmp_path / "Photos Library.photoslibrary" / "originals"
    out = tmp_path / "out"
    photo = make_photo(str(bundle / "a.jpg"), date="1980-01-01T00:00:00")
    write_out(out, [finding("f-1", "a.jpg", photo, "date_implausible", {"date": NEW_DATE})])
    before = sha1(photo)
    append_undo_entry(str(out), {"finding_id": "f-1", "asset_id": "a.jpg",
                                 "path": str(photo), "prior": {}, "set": {}})
    with open(os.path.join(str(out), "applied.json"), "w", encoding="utf-8") as handle:
        json.dump({"f-1": {"set": {}}}, handle)

    counts = undo(out)

    assert counts["failed"] == 1 and counts["restored"] == 0
    assert sha1(photo) == before


def test_apply_exits_two_without_a_summary(tmp_path):
    assert main(["apply", "--out", str(tmp_path / "nope"), "--dry-run"]) == 2
    assert main(["undo", "--out", str(tmp_path / "nope")]) == 2


# ---------------------------------------------------------------- library mode


UUID = "2F6C1E0A-1B2C-3D4E-5F60-112233445566"
PRIOR_READ = "2001-01-01T09:00:00|37.5|-122.25"


class FakeRunner:
    """Stands in for osascript; nothing here talks to Photos."""

    def __init__(self, read_output: str = PRIOR_READ) -> None:
        self.read_output = read_output
        self.calls: list[str] = []

    def __call__(self, script: str) -> str:
        self.calls.append(script)
        if "set theItem to media item id" in script:
            return self.read_output
        return ""


def library_out(tmp_path, proposed=None):
    out = tmp_path / "out-lib"
    row = finding("f-lib", UUID, "/fake/originals/a.jpg", "date_shifted",
                  proposed or {"date": NEW_DATE})
    return write_out(out, [row], mode="library", source="/fake/Photos Library.photoslibrary")


def test_library_apply_sends_scripts_naming_the_uuid(tmp_path):
    from photofix.apply import read_undo_log

    out = library_out(tmp_path)
    decisions.record(out, ["f-lib"], "approved")
    runner = FakeRunner()

    counts = apply(out, backend=PhotosBackend(runner=runner))

    assert counts["applied"] == 1 and counts["failed"] == 0
    assert all(UUID in script for script in runner.calls)
    assert any("set date of media item id" in script for script in runner.calls)
    entry = read_undo_log(out)[0]
    assert entry["prior"]["date"] == "2001-01-01T09:00:00"
    assert entry["prior"]["lat"] == 37.5


def test_library_apply_writes_the_location_too(tmp_path):
    out = library_out(tmp_path, proposed={"lat": 1.5, "lon": -2.5})
    decisions.record(out, ["f-lib"], "approved")
    runner = FakeRunner()

    counts = apply(out, backend=PhotosBackend(runner=runner))

    assert counts["applied"] == 1
    assert any("set location of media item id" in s and "1.5, -2.5" in s
               for s in runner.calls)


def test_library_apply_ignores_unapproved_findings(tmp_path):
    out = library_out(tmp_path)
    decisions.record(out, ["f-lib"], "rejected")
    runner = FakeRunner()

    counts = apply(out, backend=PhotosBackend(runner=runner))

    assert counts == {"applied": 0, "already": 0, "skipped": 0, "failed": 0}
    assert runner.calls == []


def test_library_undo_writes_the_prior_date_back(tmp_path):
    out = library_out(tmp_path)
    decisions.record(out, ["f-lib"], "approved")

    apply(out, backend=PhotosBackend(runner=FakeRunner()))
    runner = FakeRunner()
    counts = undo(out, backend=PhotosBackend(runner=runner))

    assert counts["restored"] == 1
    assert any("set year of theDate to 2001" in s for s in runner.calls)


def test_cli_library_mode_requires_the_write_flag(tmp_path, monkeypatch, capsys):
    import photofix.apply as apply_module

    out = library_out(tmp_path)
    decisions.record(out, ["f-lib"], "approved")
    runner = FakeRunner()
    monkeypatch.setattr(apply_module, "default_runner", runner)

    assert main(["apply", "--out", str(out)]) == 2
    printed = capsys.readouterr().err
    assert "--library-write" in printed
    assert runner.calls == []
    assert not os.path.exists(os.path.join(str(out), "undo.jsonl"))
    assert not os.path.exists(os.path.join(str(out), "applied.json"))


def test_cli_library_dry_run_never_runs_osascript(tmp_path, monkeypatch):
    import photofix.apply as apply_module

    out = library_out(tmp_path)
    decisions.record(out, ["f-lib"], "approved")
    runner = FakeRunner()
    monkeypatch.setattr(apply_module, "default_runner", runner)

    assert main(["apply", "--out", str(out), "--dry-run"]) == 0
    assert runner.calls == []


# ---------------------------------------------------------------- cli, folder mode


def test_cli_apply_and_undo_folder_mode(tmp_path, capsys):
    folder = tmp_path / "pics"
    out = tmp_path / "out"
    photo = make_photo(str(folder / "a.jpg"), date="1980-01-01T00:00:00")
    write_out(out, [finding("f-1", "a.jpg", photo, "date_implausible", {"date": NEW_DATE})])
    decisions.record(out, ["f-1"], "approved")

    assert main(["apply", "--out", str(out)]) == 0
    assert "applied 1, already 0, skipped 0 (no proposal), failed 0" in \
        capsys.readouterr().out
    assert tags(photo, "-DateTimeOriginal")["DateTimeOriginal"] == "2011:07:04 03:12:09"

    assert main(["undo", "--out", str(out)]) == 0
    assert tags(photo, "-DateTimeOriginal")["DateTimeOriginal"] == "1980:01:01 00:00:00"


def test_plan_lists_approved_changes_and_skips_the_rest(tmp_path):
    folder = tmp_path / "pics"
    out = tmp_path / "out"
    photo = make_photo(str(folder / "a.jpg"), date="1980-01-01T00:00:00")
    write_out(out, [
        finding("f-1", "a.jpg", photo, "date_implausible", {"date": NEW_DATE}),
        finding("f-2", "a.jpg", photo, "location_missing", None),
    ])
    decisions.record(out, ["f-1", "f-2"], "approved")

    changes = plan(out)

    assert len(changes) == 1 and changes[0]["finding_id"] == "f-1"
    assert changes[0]["set"] == {"date": NEW_DATE}


# ---------------------------------------------------------------- more ground


def test_folder_backend_read_keeps_exiftool_keys(tmp_path):
    photo = make_photo(str(tmp_path / "a.jpg"), date="2011-07-04T03:12:09",
                       offset="-07:00", gps=(37.5, -122.25))

    read = FolderBackend().read(photo)

    assert read["DateTimeOriginal"] == "2011:07:04 03:12:09"
    assert read["OffsetTimeOriginal"] == "-07:00"
    assert read["GPSLatitude"] == 37.5 and read["GPSLatitudeRef"] == "N"
    assert "SourceFile" not in read
    assert "ModifyDate" not in read or read["ModifyDate"]  # absent tags stay absent


def test_undo_deletes_a_date_that_was_not_there_before(tmp_path):
    folder = tmp_path / "pics"
    out = tmp_path / "out"
    photo = make_photo(str(folder / "a.jpg"), date=None, file_mtime="2011-07-04T03:12:09")
    write_out(out, [finding("f-1", "a.jpg", photo, "date_missing", {"date": NEW_DATE})])
    decisions.record(out, ["f-1"], "approved")

    apply(out)
    assert tags(photo, "-DateTimeOriginal")["DateTimeOriginal"] == "2011:07:04 03:12:09"

    undo(out)

    read = tags(photo, "-DateTimeOriginal", "-CreateDate")
    assert "DateTimeOriginal" not in read and "CreateDate" not in read


def test_apply_on_a_video_sets_quicktime_create_date(tmp_path):
    folder = tmp_path / "pics"
    out = tmp_path / "out"
    folder.mkdir(parents=True)
    video = str(folder / "a.mov")
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "color=c=gray:s=16x16:d=1", "-y", video], check=True)
    before = tags(video, "-QuickTime:CreateDate")
    write_out(out, [finding("f-1", "a.mov", video, "date_implausible", {"date": NEW_DATE})])
    decisions.record(out, ["f-1"], "approved")

    counts = apply(out)
    written = tags(video, "-QuickTime:CreateDate")
    # Read back the way analyze reads videos, with -api QuickTimeUTC.
    stamped = subprocess.run(
        ["exiftool", "-json", "-n", "-api", "QuickTimeUTC", "-QuickTime:CreateDate", video],
        capture_output=True, text=True).stdout

    assert counts["applied"] == 1
    assert "2011:07:04" in json.loads(stamped)[0]["CreateDate"]

    undo(out)
    assert tags(video, "-QuickTime:CreateDate") == before


def test_one_failure_does_not_stop_the_rest(tmp_path, capsys):
    folder = tmp_path / "pics"
    out = tmp_path / "out"
    good = make_photo(str(folder / "good.jpg"), date="1980-01-01T00:00:00")
    missing = str(folder / "gone.jpg")
    write_out(out, [
        finding("f-gone", "gone.jpg", missing, "date_implausible", {"date": NEW_DATE}),
        finding("f-good", "good.jpg", good, "date_implausible", {"date": NEW_DATE}),
    ])
    decisions.record(out, ["f-gone", "f-good"], "approved")

    counts = apply(out)

    assert counts["failed"] == 1 and counts["applied"] == 1
    assert tags(good, "-DateTimeOriginal")["DateTimeOriginal"] == "2011:07:04 03:12:09"
    assert "gone.jpg" in capsys.readouterr().err
