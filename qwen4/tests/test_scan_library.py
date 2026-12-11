"""Library-mode scanner tests against a small fake Photos library."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from photofix.cli import main
from photofix.model import Asset
from photofix.scan_library import make_snapshot, open_snapshot, scan_library

from fixtures import make_image

# ZDATECREATED 343180292 with offset -28800 is 2011-11-16 15:51:32 local.
CREATED_WITH_OFFSET = 343180292


def _create_fake_library(tmp_path: Path) -> Path:
    """Build Fake.photoslibrary with a database and a few real originals."""
    lib = tmp_path / "Fake.photoslibrary"
    originals = lib / "originals" / "A"

    # uuid-1: normal photo, offset -28800, GPS in the file
    make_image(originals / "IMG_3105.JPG",
               date=datetime(2011, 11, 16, 15, 50, 35), offset="-08:00",
               gps=(37.5, -122.25),
               gps_utc=datetime(2011, 11, 16, 23, 51, 32),
               make="Canon", model="Canon PowerShot S95")
    # uuid-2: local, but no EXIF capture timestamp in the DB row
    make_image(originals / "IMG_3106.JPG", date=None,
               make="Apple", model="iPhone 4S")

    db = lib / "database" / "Photos.sqlite"
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db)
    conn.executescript("""
        CREATE TABLE ZASSET (
            Z_PK INTEGER PRIMARY KEY, ZUUID TEXT, ZKIND INTEGER,
            ZTRASHEDSTATE INTEGER, ZDATECREATED REAL,
            ZLATITUDE REAL, ZLONGITUDE REAL,
            ZDIRECTORY TEXT, ZFILENAME TEXT,
            ZISDETECTEDSCREENSHOT INTEGER, ZCLOUDLOCALSTATE INTEGER);
        CREATE TABLE ZADDITIONALASSETATTRIBUTES (
            Z_PK INTEGER PRIMARY KEY, ZASSET INTEGER,
            ZTIMEZONEOFFSET INTEGER, ZEXIFTIMESTAMPSTRING TEXT,
            ZORIGINALFILENAME TEXT);
        CREATE TABLE ZEXTENDEDATTRIBUTES (
            Z_PK INTEGER PRIMARY KEY, ZASSET INTEGER,
            ZCAMERAMAKE TEXT, ZCAMERAMODEL TEXT);
    """)
    conn.executemany(
        "INSERT INTO ZASSET VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            # uuid-1: normal photo with offset and GPS
            (1, "uuid-1", 0, 0, CREATED_WITH_OFFSET, 37.5, -122.25,
             "A", "IMG_3105.JPG", 0, 1),
            # uuid-2: no EXIF timestamp string -> date_source "file"
            (2, "uuid-2", 0, 0, CREATED_WITH_OFFSET, None, None,
             "A", "IMG_3106.JPG", 0, 1),
            # uuid-3: trashed -> skipped
            (3, "uuid-3", 0, 1, CREATED_WITH_OFFSET, 1.0, 1.0,
             "A", "trashed.jpg", 0, 1),
            # uuid-4: not local (iCloud only) -> no exiftool
            (4, "uuid-4", 0, 0, CREATED_WITH_OFFSET, 10.0, 20.0,
             "A", "cloudy.jpg", 0, 0),
            # uuid-5: -180 location -> None (local; NULL ZTIMEZONEOFFSET)
            (5, "uuid-5", 0, 0, CREATED_WITH_OFFSET, -180.0, -180.0,
             "A", "noloc.jpg", 0, 1),
            # uuid-6: screenshot
            (6, "uuid-6", 0, 0, CREATED_WITH_OFFSET, None, None,
             "A", "Screenshot 2011-07-04 at 03.12.09.png", 1, 0),
        ],
    )
    conn.executemany(
        "INSERT INTO ZADDITIONALASSETATTRIBUTES VALUES (?, ?, ?, ?, ?)",
        [
            (1, 1, -28800, "2011:11:16 15:50:35", "IMG_3105.JPG"),
            (2, 2, -28800, None, "IMG_3106.JPG"),
            (3, 3, -28800, "2011:11:16 15:50:35", "trashed.jpg"),
            (4, 4, -28800, "2012:01:02 03:04:05", "cloudy.jpg"),
            (5, 5, None, "2011:11:16 15:50:35", "noloc.jpg"),
            (6, 6, None, None, "Screenshot 2011-07-04 at 03.12.09.png"),
        ],
    )
    conn.executemany(
        "INSERT INTO ZEXTENDEDATTRIBUTES VALUES (?, ?, ?, ?)",
        [
            (1, 1, "Canon", "Canon PowerShot S95"),
            (2, 2, "Apple", "iPhone 4S"),
        ],
    )
    conn.commit()
    conn.close()
    return lib


@pytest.fixture()
def library(tmp_path):
    return _create_fake_library(tmp_path)


def test_scan_library_assets(library, tmp_path):
    out = tmp_path / "out"
    snap = make_snapshot(library, out)
    assets = scan_library(library, snap, out, exif=False, progress=False)
    by_id = {a.asset_id: a for a in assets}

    # trashed row skipped
    assert set(by_id) == {"uuid-1", "uuid-2", "uuid-4", "uuid-5", "uuid-6"}

    a1 = by_id["uuid-1"]
    assert isinstance(a1, Asset)
    assert a1.kind == "photo"
    assert a1.filename == "IMG_3105.JPG"
    # ZDATECREATED 343180292 with offset -28800 -> 2011-11-16 15:51:32 local
    assert a1.date == datetime(2011, 11, 16, 15, 51, 32)
    assert a1.tz_offset == -28800
    assert a1.date_source == "photos"
    assert a1.exif_date == datetime(2011, 11, 16, 15, 50, 35)
    assert a1.lat == pytest.approx(37.5)
    assert a1.lon == pytest.approx(-122.25)
    assert a1.make == "Canon"
    assert a1.model == "Canon PowerShot S95"
    assert not a1.is_screenshot
    assert a1.extra == {"local": True}
    assert a1.path.endswith("/originals/A/IMG_3105.JPG")

    # NULL ZEXIFTIMESTAMPSTRING -> date_source "file"
    a2 = by_id["uuid-2"]
    assert a2.date_source == "file"
    assert a2.exif_date is None
    assert a2.date == datetime(2011, 11, 16, 15, 51, 32)

    # -180 location -> None
    a5 = by_id["uuid-5"]
    assert a5.lat is None
    assert a5.lon is None
    # NULL ZTIMEZONEOFFSET -> date is naive UTC, tz_offset None
    assert a5.tz_offset is None
    assert a5.date == datetime(2011, 11, 16, 23, 51, 32)

    # screenshot
    assert by_id["uuid-6"].is_screenshot


def test_gps_utc_from_exiftool(library, tmp_path):
    out = tmp_path / "out"
    snap = make_snapshot(library, out)
    assets = scan_library(library, snap, out, progress=False)
    by_id = {a.asset_id: a for a in assets}

    a1 = by_id["uuid-1"]
    assert a1.gps_utc == datetime(2011, 11, 16, 23, 51, 32)
    assert "exif_offset" not in a1.extra  # tz offset was known from the DB

    # uuid-5 has NULL ZTIMEZONEOFFSET; the file has no OffsetTime tags here
    a5 = by_id["uuid-5"]
    assert a5.tz_offset is None

    # non-local row is never exiftool'd
    assert by_id["uuid-4"].gps_utc is None


def test_exif_offset_recorded(library, tmp_path):
    # uuid-5: DB offset NULL, but give its file an OffsetTimeOriginal
    make_image(library / "originals" / "A" / "noloc.jpg",
               date=datetime(2011, 11, 16, 15, 50, 35), offset="-08:00",
               make="Canon")
    out = tmp_path / "out"
    snap = make_snapshot(library, out)
    assets = scan_library(library, snap, out, progress=False)
    a5 = {a.asset_id: a for a in assets}["uuid-5"]
    assert a5.extra.get("exif_offset") == -28800


def test_no_exif_skips_enrichment(library, tmp_path):
    out = tmp_path / "out"
    snap = make_snapshot(library, out)
    assets = scan_library(library, snap, out, exif=False, progress=False)
    a1 = {a.asset_id: a for a in assets}["uuid-1"]
    assert a1.gps_utc is None


def test_make_snapshot_is_read_only_copy(library, tmp_path):
    src = library / "database" / "Photos.sqlite"
    before = src.read_bytes()
    mtime_before = src.stat().st_mtime

    out = tmp_path / "out"
    snap = make_snapshot(library, out)
    assert snap == str(tmp_path / "out" / "snapshot" / "Photos.sqlite")
    assert Path(snap).exists()

    # readable copy with the same rows
    conn = open_snapshot(snap)
    rows = conn.execute("SELECT COUNT(*) FROM ZASSET").fetchone()
    conn.close()
    assert rows == (6,)

    # source untouched: same bytes, same mtime, no -wal/-shm next to it
    assert src.read_bytes() == before
    assert src.stat().st_mtime == mtime_before
    for suffix in ("-wal", "-shm", "-journal"):
        assert not src.with_name(src.name + suffix).exists()


def test_cli_analyze_library(library, tmp_path):
    out = tmp_path / "out"
    snap = make_snapshot(library, out)
    rc = main(["analyze", "--library", str(library), "--db", str(snap),
               "--out", str(out)])
    assert rc == 0

    summary = json.loads((out / "summary.json").read_text())
    assert summary["mode"] == "library"
    assert summary["source"] == str(library)
    assert summary["db"] == str(snap)
    assert summary["assets_scanned"] == 5

    findings = [json.loads(line) for line in
                (out / "findings.jsonl").read_text().splitlines() if line.strip()]
    assets = [json.loads(line) for line in
              (out / "assets.jsonl").read_text().splitlines() if line.strip()]
    assert len(assets) == 5
    by_id = {d["asset_id"]: d for d in assets}
    assert by_id["uuid-1"]["date"].startswith("2011-11-16T15:51:32")