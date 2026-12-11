"""Tests for photofix.apply: folder backend (exiftool), library backend (fake runner)."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from photofix import apply as ap
from photofix import decisions
from photofix.model import Finding

HAVE_TOOLS = bool(shutil.which("exiftool") and shutil.which("magick"))
needs_tools = pytest.mark.skipif(not HAVE_TOOLS, reason="exiftool/magick missing")


# ----------------------------------------------------------------- fixtures

def make_jpeg(path: Path, tags: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["magick", "-size", "8x8", "xc:blue", str(path)], check=True)
    if tags:
        subprocess.run(["exiftool", "-overwrite_original", "-n", *tags, str(path)],
                       check=True, capture_output=True)


def exif_dump(path: Path) -> dict:
    """Embedded tags only (no System/File), for exact before/after compares."""
    res = subprocess.run(["exiftool", "-j", "-a", "-G1", "-n", "-EXIF:all", "-XMP:all",
                          "-GPS:all", "-QuickTime:all", str(path)],
                         capture_output=True, text=True, check=True)
    d = json.loads(res.stdout)[0]
    d.pop("SourceFile", None)
    return d


def tag(path: Path, name: str):
    res = subprocess.run(["exiftool", "-j", "-n", f"-{name}", str(path)],
                         capture_output=True, text=True, check=True)
    return json.loads(res.stdout)[0].get(name)


def listing(d: Path) -> dict:
    return {str(p.relative_to(d)): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file()}


def write_out(out: Path, root: Path, findings: list[Finding], mode="folder") -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "findings.jsonl").write_text(
        "".join(json.dumps(f.to_dict()) + "\n" for f in findings))
    (out / "summary.json").write_text(json.dumps({"mode": mode, "root": str(root)}))


def date_finding(root: Path, name: str, proposed_date: str, conf=0.9, issue="date_missing",
                 current_date=None) -> Finding:
    return Finding(asset_id=name, path=str(root / name), issue=issue,
                   current={"date": current_date, "lat": None, "lon": None},
                   proposed={"date": proposed_date}, confidence=conf, evidence="test")


def loc_finding(root: Path, name: str, lat, lon, conf=0.8) -> Finding:
    return Finding(asset_id=name, path=str(root / name), issue="location_missing",
                   current={"date": None, "lat": None, "lon": None},
                   proposed={"lat": lat, "lon": lon}, confidence=conf, evidence="test")


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "photos"
    out = tmp_path / "out"
    return root, out


# ------------------------------------------------------------ folder backend

@needs_tools
def test_unapproved_untouched_and_approved_applied(world):
    root, out = world
    for n in ("a.jpg", "b.jpg", "c.jpg"):
        make_jpeg(root / n)
    fa = date_finding(root, "a.jpg", "2011-07-04T12:12:09-07:00")
    fb = date_finding(root, "b.jpg", "2012-01-01T01:02:03")
    fc = loc_finding(root, "c.jpg", 37.5, -122.25)
    write_out(out, root, [fa, fb, fc])
    before_b = (root / "b.jpg").read_bytes()
    decisions.record(out, [fa.id, fc.id], "approved")
    decisions.record(out, [fb.id], "rejected")

    assert ap.run_apply(out) == 0

    assert (root / "b.jpg").read_bytes() == before_b
    assert tag(root / "a.jpg", "DateTimeOriginal") == "2011:07:04 12:12:09"
    assert tag(root / "a.jpg", "CreateDate") == "2011:07:04 12:12:09"
    assert tag(root / "a.jpg", "OffsetTimeOriginal") == "-07:00"
    assert tag(root / "c.jpg", "GPSLatitude") == 37.5
    assert tag(root / "c.jpg", "GPSLatitudeRef") == "N"
    assert tag(root / "c.jpg", "GPSLongitude") == -122.25  # -n reads signed
    assert tag(root / "c.jpg", "GPSLongitudeRef") == "W"
    undo = [json.loads(x) for x in (out / "undo.jsonl").read_text().splitlines()]
    assert {e["finding_id"] for e in undo} == {fa.id, fc.id}
    assert {json.loads(x)["finding_id"]
            for x in (out / "applied.jsonl").read_text().splitlines()} == {fa.id, fc.id}


@needs_tools
def test_nothing_approved_changes_nothing(world):
    root, out = world
    make_jpeg(root / "a.jpg")
    f = date_finding(root, "a.jpg", "2011-07-04T12:12:09")
    write_out(out, root, [f])
    before = listing(root)
    assert ap.run_apply(out) == 0
    assert listing(root) == before
    assert not (out / "undo.jsonl").exists()


@needs_tools
def test_dry_run_changes_nothing(world, capsys):
    root, out = world
    make_jpeg(root / "a.jpg")
    make_jpeg(root / "b.jpg")
    fa = date_finding(root, "a.jpg", "2011-07-04T12:12:09-07:00", current_date="1970-01-01T00:00:00")
    fb = loc_finding(root, "b.jpg", 10.0, 20.0)
    write_out(out, root, [fa, fb])
    decisions.record(out, [fa.id, fb.id], "approved")
    photos_before, out_before = listing(root), listing(out)

    assert ap.run_apply(out, dry_run=True) == 0

    assert listing(root) == photos_before
    assert listing(out) == out_before
    text = capsys.readouterr().out
    assert "WOULD CHANGE a.jpg: date 1970-01-01T00:00:00 -> 2011-07-04T12:12:09-07:00" in text
    assert "WOULD CHANGE b.jpg: location" in text


@needs_tools
def test_second_apply_changes_nothing(world, capsys):
    root, out = world
    make_jpeg(root / "a.jpg")
    f = date_finding(root, "a.jpg", "2011-07-04T12:12:09-07:00")
    write_out(out, root, [f])
    decisions.record(out, [f.id], "approved")
    assert ap.run_apply(out) == 0
    photos, outs = listing(root), listing(out)
    capsys.readouterr()
    assert ap.run_apply(out) == 0
    assert listing(root) == photos
    assert listing(out) == outs
    assert "skipped (already applied): 1" in capsys.readouterr().out


@needs_tools
def test_stale_approval_is_not_applied(world, capsys):
    root, out = world
    make_jpeg(root / "a.jpg")
    f = date_finding(root, "a.jpg", "2011-07-04T12:12:09-07:00")
    write_out(out, root, [f])
    decisions.record(out, [f.id], "approved")
    # analyze reruns: same id, different proposal that nobody reviewed
    f2 = date_finding(root, "a.jpg", "2012-01-01T00:00:00-07:00")
    assert f2.id == f.id
    write_out(out, root, [f2])
    before = listing(root)
    assert ap.run_apply(out) == 0
    assert f"STALE APPROVAL {f.id}: finding changed since review; re-review it" \
        in capsys.readouterr().out
    assert listing(root) == before
    assert not (out / "undo.jsonl").exists()
    # re-reviewing binds the approval to the new proposal
    decisions.record(out, [f.id], "approved")
    assert ap.run_apply(out) == 0
    assert tag(root / "a.jpg", "DateTimeOriginal") == "2012:01:01 00:00:00"


@needs_tools
def test_legacy_approval_without_fp_is_stale(world, capsys):
    root, out = world
    make_jpeg(root / "a.jpg")
    f = date_finding(root, "a.jpg", "2011-07-04T12:12:09-07:00")
    write_out(out, root, [f])
    decisions.record(out, [f.id], "approved")
    d = decisions.load(out)
    del d[f.id]["fp"]
    decisions.path(out).write_text(json.dumps(d))
    before = listing(root)
    assert ap.run_apply(out) == 0
    assert "STALE APPROVAL" in capsys.readouterr().out
    assert listing(root) == before


def test_record_fingerprint_unknown_id_and_explicit_findings(tmp_path):
    f = {"id": "f-1", "proposed": {"date": "x"}, "current": {"date": None}}
    d = decisions.record(tmp_path, ["f-1", "f-2"], "approved", findings={"f-1": f})
    assert d["f-1"]["fp"] == decisions.fingerprint(f)
    assert "fp" not in d["f-2"]


@needs_tools
def test_undo_restores_exact_prior_tags_including_absence(world):
    root, out = world
    # a: has a date and offset but no GPS; b: has GPS and no date at all
    make_jpeg(root / "a.jpg", ["-EXIF:DateTimeOriginal=2001:01:01 00:00:00",
                               "-EXIF:CreateDate=2001:01:01 00:00:00",
                               "-EXIF:OffsetTime=+01:00"])
    make_jpeg(root / "b.jpg", ["-EXIF:GPSLatitude=1.5", "-EXIF:GPSLatitudeRef=S",
                               "-EXIF:GPSLongitude=2.5", "-EXIF:GPSLongitudeRef=W"])
    make_jpeg(root / "c.jpg")
    before = {n: exif_dump(root / n) for n in ("a.jpg", "b.jpg", "c.jpg")}
    fa = date_finding(root, "a.jpg", "2011-07-04T12:12:09-07:00", issue="date_implausible")
    fa2 = loc_finding(root, "a.jpg", 40.0, -100.0)
    fb = Finding(asset_id="b.jpg", path=str(root / "b.jpg"), issue="location_invalid",
                 current={"date": None, "lat": 1.5, "lon": 2.5},
                 proposed={"lat": None, "lon": None}, confidence=0.9, evidence="t")
    fc = date_finding(root, "c.jpg", "2015-05-05T05:05:05")
    write_out(out, root, [fa, fa2, fb, fc])
    decisions.record(out, [fa.id, fa2.id, fb.id, fc.id], "approved")

    assert ap.run_apply(out) == 0
    assert tag(root / "b.jpg", "GPSLatitude") is None  # GPS deleted
    assert tag(root / "c.jpg", "DateTimeOriginal") == "2015:05:05 05:05:05"
    assert tag(root / "c.jpg", "OffsetTimeOriginal") is None  # naive date: no offset
    assert exif_dump(root / "a.jpg") != before["a.jpg"]

    assert ap.run_undo(out) == 0
    for n in ("a.jpg", "b.jpg", "c.jpg"):
        assert exif_dump(root / n) == before[n], n

    # undo is idempotent, and apply can run again afterwards
    assert ap.run_undo(out) == 0
    assert exif_dump(root / "a.jpg") == before["a.jpg"]
    assert ap.run_apply(out) == 0
    assert tag(root / "c.jpg", "DateTimeOriginal") == "2015:05:05 05:05:05"
    assert ap.run_undo(out) == 0
    assert exif_dump(root / "c.jpg") == before["c.jpg"]


@needs_tools
def test_undo_dry_run_changes_nothing(world):
    root, out = world
    make_jpeg(root / "a.jpg")
    f = date_finding(root, "a.jpg", "2011-07-04T12:12:09")
    write_out(out, root, [f])
    decisions.record(out, [f.id], "approved")
    ap.run_apply(out)
    photos, outs = listing(root), listing(out)
    assert ap.run_undo(out, dry_run=True) == 0
    assert listing(root) == photos and listing(out) == outs


@needs_tools
def test_conflict_highest_confidence_wins(world, capsys):
    root, out = world
    make_jpeg(root / "a.jpg")
    lo = date_finding(root, "a.jpg", "2001-01-01T00:00:00", conf=0.6, issue="date_mismatch")
    hi = date_finding(root, "a.jpg", "2011-07-04T12:12:09", conf=0.95, issue="date_shifted")
    write_out(out, root, [lo, hi])
    decisions.record(out, [lo.id, hi.id], "approved")
    assert ap.run_apply(out) == 0
    assert tag(root / "a.jpg", "DateTimeOriginal") == "2011:07:04 12:12:09"
    text = capsys.readouterr().out
    assert "conflicts: 1" in text and f"CONFLICT a.jpg: {lo.id}" in text
    # approving the loser later does not override the applied winner
    assert ap.run_apply(out) == 0
    assert tag(root / "a.jpg", "DateTimeOriginal") == "2011:07:04 12:12:09"


@needs_tools
def test_approved_without_proposal_is_reported_not_applied(world, capsys):
    root, out = world
    make_jpeg(root / "a.jpg")
    f = Finding(asset_id="a.jpg", path=str(root / "a.jpg"), issue="date_implausible",
                current={"date": None, "lat": None, "lon": None}, proposed=None,
                confidence=0.5, evidence="t")
    write_out(out, root, [f])
    decisions.record(out, [f.id], "approved")
    before = listing(root)
    assert ap.run_apply(out) == 0
    assert listing(root) == before
    assert "approved but nothing to apply" in capsys.readouterr().out
    assert not (out / "undo.jsonl").exists()


@needs_tools
def test_path_outside_root_refused(world, tmp_path, capsys):
    root, out = world
    root.mkdir()
    outside = tmp_path / "elsewhere" / "x.jpg"
    make_jpeg(outside)
    before = outside.read_bytes()
    f = Finding(asset_id="x.jpg", path=str(outside), issue="date_missing",
                current={"date": None, "lat": None, "lon": None},
                proposed={"date": "2011-07-04T12:12:09"}, confidence=0.9, evidence="t")
    # also a ../ escape and a symlink escape
    (root / "link.jpg").symlink_to(outside)
    f2 = Finding(asset_id="link.jpg", path=str(root / "link.jpg"), issue="date_missing",
                 current={"date": None, "lat": None, "lon": None},
                 proposed={"date": "2011-07-04T12:12:09"}, confidence=0.9, evidence="t")
    write_out(out, root, [f, f2])
    decisions.record(out, [f.id, f2.id], "approved")
    assert ap.run_apply(out) == 1
    assert outside.read_bytes() == before
    assert "errors: 2" in capsys.readouterr().out
    with pytest.raises(ap.PathOutsideRoot):
        ap.FolderBackend(root).check(f)


@needs_tools
def test_video_date_written_in_utc(world):
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg missing")
    root, out = world
    root.mkdir()
    mov = root / "v.mov"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                    "color=c=red:s=16x16:d=0.2", "-c:v", "mpeg4", str(mov)], check=True)
    f = date_finding(root, "v.mov", "2011-07-04T12:12:09-07:00")
    write_out(out, root, [f])
    decisions.record(out, [f.id], "approved")
    before = exif_dump(mov)
    assert ap.run_apply(out) == 0
    assert tag(mov, "CreateDate") == "2011:07:04 19:12:09"
    assert ap.run_undo(out) == 0
    after = exif_dump(mov)
    after_dates = {k: v for k, v in after.items() if "CreateDate" in k}
    assert after_dates == {k: v for k, v in before.items() if "CreateDate" in k}


def test_folder_tag_plan_and_args_pure():
    plan = ap.folder_tag_plan("/x/a.jpg", {"date": "2011-07-04T12:12:09-07:00"})
    assert plan == {"EXIF:DateTimeOriginal": "2011:07:04 12:12:09",
                    "EXIF:CreateDate": "2011:07:04 12:12:09",
                    "EXIF:OffsetTimeOriginal": "-07:00", "EXIF:OffsetTime": "-07:00"}
    vplan = ap.folder_tag_plan("/x/v.mp4", {"date": "2011-07-04T12:12:09-07:00"})
    assert vplan == {"QuickTime:CreateDate": "2011:07:04 12:12:09-07:00"}
    args = ap.folder_write_args("/x/v.mp4", vplan)
    assert args[:4] == ["exiftool", "-overwrite_original", "-P", "-n"]
    assert ["-api", "QuickTimeUTC"] == args[4:6]
    # a naive date, or a raw restore, is written literally
    assert "QuickTimeUTC" not in ap.folder_write_args(
        "/x/v.mp4", ap.folder_tag_plan("/x/v.mp4", {"date": "2011-07-04T12:12:09"}))
    assert "QuickTimeUTC" not in ap.folder_write_args(
        "/x/v.mp4", {"QuickTime:CreateDate": "2011:07:05 02:12:09"})
    gone = ap.folder_tag_plan("/x/a.jpg", {"lat": None, "lon": None})
    assert set(gone) == {"EXIF:GPSLatitude", "EXIF:GPSLatitudeRef",
                         "EXIF:GPSLongitude", "EXIF:GPSLongitudeRef"}
    assert all(v is None for v in gone.values())
    assert "-EXIF:GPSLatitude=" in ap.folder_write_args("/x/a.jpg", gone)
    south = ap.folder_tag_plan("/x/a.jpg", {"lat": -33.5, "lon": 151.0})
    assert south["EXIF:GPSLatitudeRef"] == "S" and south["EXIF:GPSLatitude"] == 33.5
    assert south["EXIF:GPSLongitudeRef"] == "E"


# ----------------------------------------------------------- library backend

UUID = "2F6C1E0A-1234-4ABC-9DEF-0123456789AB"


class FakeRunner:
    def __init__(self, reply="2011|7|4|43929|none|none"):
        self.scripts: list[str] = []
        self.reply = reply

    def __call__(self, script: str) -> str:
        self.scripts.append(script)
        return self.reply if "return out" in script else ""


def lib_findings() -> list[Finding]:
    return [
        Finding(asset_id=UUID, path="/lib/originals/x.heic", issue="date_missing",
                current={"date": "2020-01-01T00:00:00", "lat": None, "lon": None},
                proposed={"date": "2011-07-04T12:12:09-07:00", "lat": 37.5, "lon": -122.25},
                confidence=0.9, evidence="t"),
    ]


def test_library_backend_generates_applescript_and_never_touches_disk(tmp_path):
    out = tmp_path / "out"
    fs = lib_findings()
    write_out(out, "/lib/Photos Library.photoslibrary", fs, mode="library")
    decisions.record(out, [fs[0].id], "approved")
    runner = FakeRunner()
    backend = ap.LibraryBackend("/lib/Photos Library.photoslibrary", runner=runner)

    assert ap.run_apply(out, backend=backend) == 0

    scripts = runner.scripts
    assert any("return out" in s for s in scripts)  # prior values were read
    date_script = next(s for s in scripts if "set date of" in s)
    assert f'media item id "{UUID}/L0/001"' in date_script
    assert "set year of d to 2011" in date_script
    assert "set month of d to 7" in date_script
    assert "set day of d to 4" in date_script
    assert "set time of d to 43929" in date_script  # 12:12:09
    assert "current date" in date_script
    loc_script = next(s for s in scripts if "set location of" in s)
    assert "{37.50000000, -122.25000000}" in loc_script
    undo = json.loads((out / "undo.jsonl").read_text().splitlines()[0])
    assert undo["prior"] == {"date": "2011-07-04T12:12:09", "lat": None, "lon": None}

    # undo goes back through the same interface, restoring "no location"
    runner.scripts.clear()
    assert ap.run_undo(out, backend=backend) == 0
    assert any("set location of" in s and "missing value" in s for s in runner.scripts)
    assert any("set date of" in s for s in runner.scripts)


def test_library_dry_run_runs_nothing(tmp_path, capsys):
    out = tmp_path / "out"
    fs = lib_findings()
    write_out(out, "/lib/x.photoslibrary", fs, mode="library")
    decisions.record(out, [fs[0].id], "approved")
    runner = FakeRunner()
    before = listing(out)
    assert ap.run_apply(out, dry_run=True, backend=ap.LibraryBackend("/lib", runner=runner)) == 0
    assert runner.scripts == []
    assert listing(out) == before
    assert "WOULD CHANGE " + UUID in capsys.readouterr().out


def test_library_backend_rejects_odd_asset_ids():
    b = ap.LibraryBackend("/lib", runner=FakeRunner())
    bad = Finding(asset_id='x" & (do shell script "id") & "', path="/p", issue="date_missing",
                  current={}, proposed={"date": "2011-07-04T12:12:09"}, confidence=0.5, evidence="t")
    with pytest.raises(ValueError):
        b.write(bad, {"date": "2011-07-04T12:12:09"})


def test_backend_chosen_from_summary(tmp_path):
    out = tmp_path / "out"
    write_out(out, tmp_path, [], mode="folder")
    assert isinstance(ap._backend_from_summary(out), ap.FolderBackend)
    write_out(out, "/lib/x.photoslibrary", [], mode="library")
    assert isinstance(ap._backend_from_summary(out), ap.LibraryBackend)


def test_missing_findings_is_an_error(tmp_path):
    assert ap.run_apply(tmp_path) == 2
