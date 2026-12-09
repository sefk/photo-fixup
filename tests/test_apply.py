"""apply / undo: folder backend via real exiftool, library backend via fakes."""
from __future__ import annotations

import json
from datetime import datetime

import pytest

from photofix import review
from photofix.apply import FolderBackend, PhotosBackend, plan, apply, undo
from photofix.cli import main
from photofix.findings import finding_id, write_findings, write_summary
from photofix.model import Finding

from fixtures import make_image

UUID = "2F6C1E0A-1111-2222-3333-444455667788"


def make_finding(asset_id, path, category, issue, proposed, confidence=0.9):
    f = Finding(
        asset_id=asset_id,
        path=str(path),
        category=category,
        issue=issue,
        current={"date": None, "lat": None, "lon": None},
        proposed=proposed,
        confidence=confidence,
        evidence="test",
        group=None,
    )
    f.id = finding_id(f.asset_id, f.issue)
    return f


def exif_tags(path, *tags):
    cmd = ["exiftool", "-json", "-n", "-q", "-q"]
    cmd += [f"-{t}" for t in tags]
    cmd.append(str(path))
    import subprocess
    proc = subprocess.run(cmd, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    rows = json.loads(proc.stdout or "[]")
    return rows[0] if rows else {}


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / "photos"
    root.mkdir()
    return root


@pytest.fixture
def out(tmp_path, folder):
    """An out dir with findings written and a folder-mode summary."""
    d = tmp_path / "out"
    d.mkdir()
    write_summary(d / "summary.json",
                  {"assets_scanned": 0, "mode": "folder", "source": str(folder)})
    return d


def read_undo(out_dir) -> list[dict]:
    path = out_dir / "undo.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


# ------------------------------------------------------------- nothing approved

def test_nothing_approved_changes_no_files(out, folder, capsys):
    img = make_image(folder / "a.jpg", date=datetime(2011, 7, 4, 3, 12, 9))
    findings = [make_finding("a.jpg", img, "date", "date_missing",
                             {"date": "2015-06-01T10:01:00"})]
    write_findings(out / "findings.jsonl", findings)

    before = (folder / "a.jpg").read_bytes()
    counts = apply(out)
    assert counts == {"applied": 0, "skipped": 0, "already": 0, "failed": 0}
    assert (folder / "a.jpg").read_bytes() == before
    assert not (out / "undo.jsonl").exists()
    assert not (out / "applied.json").exists()


def test_approved_with_null_proposed_counts_skipped(out, folder):
    img = make_image(folder / "a.jpg", date=datetime(2011, 7, 4))
    findings = [make_finding("a.jpg", img, "date", "date_missing", None)]
    write_findings(out / "findings.jsonl", findings)
    review.record(out, [findings[0].id], "approved")
    before = (folder / "a.jpg").read_bytes()
    counts = apply(out)
    assert counts["skipped"] == 1
    assert counts["applied"] == 0
    assert (folder / "a.jpg").read_bytes() == before
    assert not (out / "undo.jsonl").exists()


# ---------------------------------------------------------------- rejected vs approved

def test_only_approved_findings_are_applied(out, folder):
    good = make_image(folder / "good.jpg", date=datetime(2000, 1, 1))
    bad = make_image(folder / "bad.jpg", date=datetime(2000, 1, 1))
    f_good = make_finding("good.jpg", good, "date", "date_implausible",
                          {"date": "2015-06-01T10:01:00+02:00"})
    f_bad = make_finding("bad.jpg", bad, "date", "date_implausible",
                         {"date": "2015-06-01T10:01:00+02:00"})
    write_findings(out / "findings.jsonl", [f_good, f_bad])
    review.record(out, [f_good.id], "approved")
    review.record(out, [f_bad.id], "rejected")

    counts = apply(out)
    assert counts == {"applied": 1, "skipped": 0, "already": 0, "failed": 0}
    assert exif_tags(good, "DateTimeOriginal")["DateTimeOriginal"] == "2015:06:01 10:01:00"
    assert exif_tags(bad, "DateTimeOriginal")["DateTimeOriginal"] == "2000:01:01 00:00:00"


# -------------------------------------------------------------------- date flow

def test_apply_then_undo_date(out, folder):
    img = make_image(folder / "a.jpg", date=datetime(2000, 1, 1))
    f = make_finding("a.jpg", img, "date", "date_implausible",
                     {"date": "2015-06-01T10:01:00+02:00"})
    write_findings(out / "findings.jsonl", [f])
    review.record(out, [f.id], "approved")

    counts = apply(out)
    assert counts["applied"] == 1
    meta = exif_tags(img, "DateTimeOriginal", "CreateDate", "OffsetTimeOriginal")
    assert meta["DateTimeOriginal"] == "2015:06:01 10:01:00"
    assert meta["CreateDate"] == "2015:06:01 10:01:00"
    assert meta["OffsetTimeOriginal"] == "+02:00"

    # The prior value is in the undo log, logged before the write.
    entries = read_undo(out)
    assert len(entries) == 1
    assert entries[0]["id"] == f.id
    assert entries[0]["prior"]["DateTimeOriginal"] == "2000:01:01 00:00:00"
    assert entries[0]["new"]["DateTimeOriginal"] == "2015:06:01 10:01:00"
    assert json.loads((out / "applied.json").read_text()) == [f.id]

    # Second apply: idempotent, file bytes unchanged.
    after_first = (folder / "a.jpg").read_bytes()
    counts = apply(out)
    assert counts["applied"] == 0
    assert counts["already"] == 0  # not even planned: the id is in applied.json
    assert (folder / "a.jpg").read_bytes() == after_first

    # Undo restores the original.
    counts = undo(out)
    assert counts == {"restored": 1, "failed": 0}
    assert exif_tags(img, "DateTimeOriginal")["DateTimeOriginal"] == "2000:01:01 00:00:00"
    assert "OffsetTimeOriginal" not in exif_tags(img, "OffsetTimeOriginal")

    # Undo twice is harmless.
    counts = undo(out)
    assert counts == {"restored": 0, "failed": 0}
    assert exif_tags(img, "DateTimeOriginal")["DateTimeOriginal"] == "2000:01:01 00:00:00"


def test_second_apply_after_undo_reapplies(out, folder):
    img = make_image(folder / "a.jpg", date=datetime(2000, 1, 1))
    f = make_finding("a.jpg", img, "date", "date_implausible",
                     {"date": "2015-06-01T10:01:00+02:00"})
    write_findings(out / "findings.jsonl", [f])
    review.record(out, [f.id], "approved")

    apply(out)
    after_first = (folder / "a.jpg").read_bytes()
    undo(out)
    apply(out)  # approved again, nothing applied in between -> re-applies
    assert (folder / "a.jpg").read_bytes() == after_first


# ------------------------------------------------------------------- location

def test_apply_undo_location_on_null_island(out, folder):
    img = make_image(folder / "a.jpg", gps=(0, 0))
    f = make_finding("a.jpg", img, "location", "location_invalid",
                     {"lat": 37.5, "lon": -122.5})
    write_findings(out / "findings.jsonl", [f])
    review.record(out, [f.id], "approved")

    counts = apply(out)
    assert counts["applied"] == 1
    meta = exif_tags(img, "GPSLatitude", "GPSLatitudeRef",
                     "GPSLongitude", "GPSLongitudeRef")
    # exiftool -n reads GPS back as signed values (refs folded in).
    assert float(meta["GPSLatitude"]) == pytest.approx(37.5)
    assert meta["GPSLatitudeRef"] == "N"
    assert float(meta["GPSLongitude"]) == pytest.approx(-122.5)
    assert meta["GPSLongitudeRef"] == "W"

    counts = undo(out)
    assert counts == {"restored": 1, "failed": 0}
    meta = exif_tags(img, "GPSLatitude", "GPSLongitude",
                     "GPSLatitudeRef", "GPSLongitudeRef")
    assert float(meta["GPSLatitude"]) == 0
    assert float(meta["GPSLongitude"]) == 0


def test_apply_undo_location_on_photo_with_no_gps(out, folder):
    img = make_image(folder / "a.jpg")
    assert "GPSLatitude" not in exif_tags(img, "GPSLatitude")
    f = make_finding("a.jpg", img, "location", "location_missing",
                     {"lat": 51.5, "lon": -0.1})
    write_findings(out / "findings.jsonl", [f])
    review.record(out, [f.id], "approved")

    assert apply(out)["applied"] == 1
    meta = exif_tags(img, "GPSLatitude", "GPSLongitude")
    assert float(meta["GPSLatitude"]) == pytest.approx(51.5)
    assert float(meta["GPSLongitude"]) == pytest.approx(-0.1)

    assert undo(out)["restored"] == 1
    assert "GPSLatitude" not in exif_tags(img, "GPSLatitude")
    assert "GPSLongitude" not in exif_tags(img, "GPSLongitude")


# -------------------------------------------------------------------- dry run

def test_cli_dry_run_changes_nothing(out, folder, capsys):
    img = make_image(folder / "a.jpg", date=datetime(2000, 1, 1))
    f = make_finding("a.jpg", img, "date", "date_implausible",
                     {"date": "2015-06-01T10:01:00"})
    write_findings(out / "findings.jsonl", [f])
    review.record(out, [f.id], "approved")

    before = (folder / "a.jpg").read_bytes()
    listing_before = sorted(p.name for p in out.iterdir())
    rc = main(["apply", "--out", str(out), "--dry-run"])
    assert rc == 0
    out_text = capsys.readouterr().out
    assert "would change a.jpg" in out_text
    assert "DateTimeOriginal" in out_text
    assert (folder / "a.jpg").read_bytes() == before
    assert sorted(p.name for p in out.iterdir()) == listing_before
    assert not (out / "undo.jsonl").exists()
    assert not (out / "applied.json").exists()


def test_dry_run_with_value_already_in_place_writes_nothing(out, folder):
    # Approved finding whose proposal is already in the file: a dry run must
    # still not record it in applied.json.
    img = make_image(folder / "a.jpg", date=datetime(2015, 6, 1, 10, 1, 0))
    f = make_finding("a.jpg", img, "date", "date_implausible",
                     {"date": "2015-06-01T10:01:00"})
    write_findings(out / "findings.jsonl", [f])
    review.record(out, [f.id], "approved")
    counts = apply(out, dry_run=True)
    assert counts["already"] == 1
    assert not (out / "applied.json").exists()
    assert not (out / "undo.jsonl").exists()


def test_cli_dry_run_undo_changes_nothing(out, folder, capsys):
    img = make_image(folder / "a.jpg", date=datetime(2000, 1, 1))
    f = make_finding("a.jpg", img, "date", "date_implausible",
                     {"date": "2015-06-01T10:01:00"})
    write_findings(out / "findings.jsonl", [f])
    review.record(out, [f.id], "approved")
    apply(out)
    applied_bytes = (out / "applied.json").read_bytes()
    undo_lines = len(read_undo(out))

    listing_before = sorted(p.name for p in out.iterdir())
    rc = main(["undo", "--out", str(out), "--dry-run"])
    assert rc == 0
    assert "would restore" in capsys.readouterr().out
    assert (out / "applied.json").read_bytes() == applied_bytes
    assert len(read_undo(out)) == undo_lines
    assert sorted(p.name for p in out.iterdir()) == listing_before
    # The file still carries the applied value.
    assert exif_tags(img, "DateTimeOriginal")["DateTimeOriginal"] == "2015:06:01 10:01:00"


# --------------------------------------------------------- FolderBackend safety

def test_folder_backend_refuses_path_outside_root(folder, tmp_path):
    backend = FolderBackend(folder)
    outside = tmp_path / "other.jpg"
    f = make_finding("x.jpg", outside, "date", "date_missing",
                     {"date": "2015-06-01T10:01:00"})
    with pytest.raises(ValueError):
        backend.read(f)
    with pytest.raises(ValueError):
        backend.write(f, {"DateTimeOriginal": "2015:06:01 10:01:00"})


def test_folder_backend_refuses_photoslibrary_path(folder):
    lib = folder / "Photos Library.photoslibrary" / "originals"
    lib.mkdir(parents=True)
    inside = lib / "a.jpg"
    f = make_finding("a.jpg", inside, "date", "date_missing",
                     {"date": "2015-06-01T10:01:00"})
    backend = FolderBackend(folder)
    with pytest.raises(ValueError):
        backend.read(f)
    with pytest.raises(ValueError):
        backend.write(f, {"DateTimeOriginal": "2015:06:01 10:01:00"})


def test_plan_requires_approval_and_proposed(out, folder):
    approved = make_image(folder / "ok.jpg", date=datetime(2000, 1, 1))
    rejected = make_image(folder / "no.jpg", date=datetime(2000, 1, 1))
    undecided = make_image(folder / "maybe.jpg", date=datetime(2000, 1, 1))
    null_prop = make_image(folder / "null.jpg")
    f1 = make_finding("ok.jpg", approved, "date", "date_implausible",
                      {"date": "2015-06-01T10:01:00"})
    f2 = make_finding("no.jpg", rejected, "date", "date_implausible",
                      {"date": "2015-06-01T10:01:00"})
    f3 = make_finding("maybe.jpg", undecided, "date", "date_missing",
                      {"date": "2015-06-01T10:01:00"})
    f4 = make_finding("null.jpg", null_prop, "date", "date_missing", None)
    write_findings(out / "findings.jsonl", [f1, f2, f3, f4])
    review.record(out, [f1.id], "approved")
    review.record(out, [f2.id], "rejected")

    assert [f.id for f in plan(out)] == [f1.id]


# ------------------------------------------------------------- Photos backend

class FakeRunner:
    """Records scripts; never runs osascript."""

    def __init__(self, read_result="date:missing\nlocation:missing"):
        self.scripts = []
        self.read_result = read_result

    def __call__(self, script):
        self.scripts.append(script)
        return self.read_result


def library_out(tmp_path):
    d = tmp_path / "out"
    d.mkdir()
    write_summary(d / "summary.json",
                  {"assets_scanned": 0, "mode": "library", "source": "fake"})
    return d


def test_photos_backend_apply_with_fake_runner(tmp_path):
    out_dir = library_out(tmp_path)
    f = make_finding(UUID, "/nonexistent", "date", "date_implausible",
                     {"date": "2015-06-01T10:01:00+02:00"})
    write_findings(out_dir / "findings.jsonl", [f])
    review.record(out_dir, [f.id], "approved")

    runner = FakeRunner()
    counts = apply(out_dir, backend=PhotosBackend(runner=runner))
    assert counts["applied"] == 1

    assert any('media item id "%s/L0/001"' % UUID in s for s in runner.scripts)
    assert any("set date of" in s for s in runner.scripts)
    # The offset is dropped: Photos takes the Mac's local wall time.
    date_scripts = [s for s in runner.scripts if "set date of" in s]
    assert any("2015" in s and "6" in s for s in date_scripts)
    assert json.loads((out_dir / "applied.json").read_text()) == [f.id]
    entries = read_undo(out_dir)
    assert entries[0]["prior"] == {"date": None, "location": None}


def test_photos_backend_read_and_changes_with_fake_runner():
    runner = FakeRunner("date:2000-01-01T00:00:00\nlocation:37.5, -122.3")
    backend = PhotosBackend(runner=runner)
    f = make_finding(UUID, "/nonexistent", "date", "date_implausible",
                     {"date": "2015-06-01T10:01:00+02:00",
                      "lat": 51.5, "lon": -0.1})
    prior = backend.read(f)
    assert prior == {"date": "2000-01-01T00:00:00", "location": [37.5, -122.3]}
    changes = backend.changes(f, prior)
    assert changes["date"] == "2015-06-01T10:01:00"
    assert changes["location"] == [51.5, -0.1]

    # Writing sends the scripts; nothing real is run.
    backend.write(f, changes)
    assert any("set date of" in s for s in runner.scripts)
    assert any("set location of" in s for s in runner.scripts)

    # Undo of a missing location warns but does not raise.
    backend.restore({"asset_id": UUID, "prior": {"date": None, "location": None}})


def test_photos_backend_invalid_uuid_raises():
    runner = FakeRunner()
    backend = PhotosBackend(runner=runner)
    f = make_finding("not-a-uuid", "/nonexistent", "date", "date_missing",
                     {"date": "2015-06-01T10:01:00"})
    with pytest.raises(ValueError):
        backend.read(f)
    assert runner.scripts == []  # nothing was sent


def test_photos_backend_no_changes_when_prior_matches():
    runner = FakeRunner("date:2015-06-01T10:01:00\nlocation:37.5, -122.3")
    backend = PhotosBackend(runner=runner)
    f = make_finding(UUID, "/nonexistent", "date", "date_implausible",
                     {"date": "2015-06-01T10:01:00+02:00"})
    prior = backend.read(f)
    assert backend.changes(f, prior) == {}