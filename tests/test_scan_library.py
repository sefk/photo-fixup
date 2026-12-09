import sqlite3
import time
from datetime import datetime
from pathlib import Path

import pytest

from photofix import scan_library as sl
from photofix.model import Asset

REAL_SNAPSHOT = Path("/Users/sefk/src/photo-fixup/data/snapshot/Photos.sqlite")

SCHEMA = """
CREATE TABLE ZASSET (Z_PK INTEGER PRIMARY KEY, ZUUID TEXT, ZDIRECTORY TEXT,
  ZFILENAME TEXT, ZDATECREATED REAL, ZLATITUDE REAL, ZLONGITUDE REAL,
  ZKIND INTEGER, ZISDETECTEDSCREENSHOT INTEGER, ZTRASHEDSTATE INTEGER,
  ZADDEDDATE REAL, ZWIDTH INTEGER, ZHEIGHT INTEGER, ZHIDDEN INTEGER);
CREATE TABLE ZADDITIONALASSETATTRIBUTES (Z_PK INTEGER PRIMARY KEY,
  ZASSET INTEGER, ZORIGINALFILENAME TEXT, ZTIMEZONEOFFSET INTEGER,
  ZDATECREATEDSOURCE INTEGER, ZEXIFTIMESTAMPSTRING TEXT,
  ZGPSHORIZONTALACCURACY REAL);
CREATE TABLE ZEXTENDEDATTRIBUTES (Z_PK INTEGER PRIMARY KEY, ZASSET INTEGER,
  ZCAMERAMAKE TEXT, ZCAMERAMODEL TEXT, ZDATECREATED REAL,
  ZLATITUDE REAL, ZLONGITUDE REAL);
"""


def apple(dt: datetime) -> float:
    return (dt - datetime(2001, 1, 1)).total_seconds()


def make_db(path: Path, rows=None) -> Path:
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    for r in rows or []:
        con.execute(
            "INSERT INTO ZASSET (Z_PK, ZUUID, ZDIRECTORY, ZFILENAME, ZDATECREATED,"
            " ZLATITUDE, ZLONGITUDE, ZKIND, ZISDETECTEDSCREENSHOT, ZTRASHEDSTATE,"
            " ZADDEDDATE, ZWIDTH, ZHEIGHT, ZHIDDEN)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            r["asset"],
        )
        if "aa" in r:
            con.execute(
                "INSERT INTO ZADDITIONALASSETATTRIBUTES (ZASSET, ZORIGINALFILENAME,"
                " ZTIMEZONEOFFSET, ZDATECREATEDSOURCE, ZEXIFTIMESTAMPSTRING,"
                " ZGPSHORIZONTALACCURACY) VALUES (?,?,?,?,?,?)",
                (r["asset"][0],) + r["aa"],
            )
        if "ea" in r:
            con.execute(
                "INSERT INTO ZEXTENDEDATTRIBUTES (ZASSET, ZCAMERAMAKE, ZCAMERAMODEL,"
                " ZDATECREATED, ZLATITUDE, ZLONGITUDE) VALUES (?,?,?,?,?,?)",
                (r["asset"][0],) + r["ea"],
            )
    con.commit()
    con.close()
    return path


def asset_row(pk, uuid, **kw):
    base = dict(
        dir="2024/01/01", fname="IMG_0001.HEIC", created=apple(datetime(2024, 1, 2, 12, 0, 0)),
        lat=None, lon=None, kind=0, screen=0, trashed=0,
        added=apple(datetime(2024, 1, 5, 9, 0, 0)), w=4032, h=3024, hidden=0,
    )
    base.update(kw)
    return (pk, uuid, base["dir"], base["fname"], base["created"], base["lat"],
            base["lon"], base["kind"], base["screen"], base["trashed"],
            base["added"], base["w"], base["h"], base["hidden"])


@pytest.fixture
def fake_lib(tmp_path):
    lib = tmp_path / "Fake Library.photoslibrary"
    (lib / "database").mkdir(parents=True)
    rows = [
        # 1: full metadata, tz offset, EXIF date, location, camera
        {"asset": asset_row(1, "UUID-A", lat=47.6, lon=-122.3),
         "aa": ("ORIG_A.HEIC", -28800, 1, "2024:01:02 04:00:00", 5.0),
         "ea": ("Apple", "iPhone 15", apple(datetime(2024, 1, 2, 12, 0, 1)), 47.6, -122.3)},
        # 2: no tz offset, no embedded date (source 3), -180 sentinel location, video
        {"asset": asset_row(2, "UUID-B", dir="d2", fname="MOV_0002.MOV",
                            lat=-180.0, lon=-180.0, kind=1),
         "aa": ("MOV_0002.MOV", None, 3, None, None)},
        # 3: scanner, screenshot flag, trashed (must be skipped in results)
        {"asset": asset_row(3, "UUID-C", fname="scan_0003.jpg", screen=1),
         "aa": ("scan_0003.jpg", 0, 0, None, None),
         "ea": ("EPSON", "Perfection V600", None, None, None)},
        {"asset": asset_row(4, "UUID-T", trashed=1),
         "aa": ("IMG_0004.HEIC", 0, 1, None, None)},
    ]
    make_db(lib / "database" / "Photos.sqlite", rows)
    return lib


def by_id(assets):
    return {a.asset_id: a for a in assets}


def test_take_snapshot_copies_fake_library(fake_lib, tmp_path):
    dest = tmp_path / "out" / "Photos.sqlite"
    out = sl.take_snapshot(str(fake_lib), str(dest))
    assert Path(out) == dest.resolve()
    con = sqlite3.connect(out)
    n = con.execute("SELECT COUNT(*) FROM ZASSET").fetchone()[0]
    con.close()
    assert n == 4
    assert not (tmp_path / "out" / "Photos.sqlite.tmp").exists()


def test_take_snapshot_refuses_destination_inside_library(fake_lib):
    with pytest.raises(ValueError):
        sl.take_snapshot(str(fake_lib), str(fake_lib / "database" / "copy.sqlite"))


def test_take_snapshot_leaves_library_unchanged(fake_lib, tmp_path):
    before = sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns)
                    for p in fake_lib.rglob("*"))
    sl.take_snapshot(str(fake_lib), str(tmp_path / "snap" / "Photos.sqlite"))
    after = sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns)
                   for p in fake_lib.rglob("*"))
    assert before == after


def test_scan_maps_fields_and_skips_trashed(fake_lib, tmp_path):
    db = fake_lib / "database" / "Photos.sqlite"
    seen = []
    assets = sl.scan_library(str(fake_lib), str(db), str(tmp_path / "out"), progress=seen.append)
    assert seen == [3]  # trashed row is excluded from the query
    m = by_id(assets)
    assert set(m) == {"UUID-A", "UUID-B", "UUID-C"}

    a = m["UUID-A"]
    assert isinstance(a, Asset)
    assert a.path == str(fake_lib / "originals" / "2024/01/01" / "IMG_0001.HEIC")
    assert a.filename == "ORIG_A.HEIC"
    assert a.kind == "photo"
    assert (a.make, a.model) == ("Apple", "iPhone 15")
    # UTC 12:00 with offset -8h -> local 04:00
    assert a.date == datetime(2024, 1, 2, 4, 0, 0)
    assert a.tz_offset == -28800
    assert a.date_from_metadata is True
    assert a.exif_date == datetime(2024, 1, 2, 4, 0, 0)
    assert (a.lat, a.lon) == (47.6, -122.3)
    assert a.has_location
    # added 2024-01-05 09:00 UTC, local = 01:00 on the 5th
    assert a.file_date == datetime(2024, 1, 5, 1, 0, 0)
    assert a.is_screenshot is False
    assert a.is_scan is False
    assert (a.width, a.height) == (4032, 3024)
    assert a.gps_datetime is None
    assert a.extra == {"hidden": False, "gps_accuracy": 5.0,
                       "extended_date": "2024-01-02T12:00:01"}

    b = m["UUID-B"]
    assert b.kind == "video"
    assert b.date == datetime(2024, 1, 2, 12, 0, 0)   # no offset: UTC used as-is
    assert b.tz_offset is None
    assert b.date_from_metadata is False
    assert b.exif_date is None
    assert (b.lat, b.lon) == (None, None)
    assert b.has_location is False
    assert b.extra["gps_accuracy"] is None
    assert b.extra["extended_date"] is None
    assert (b.make, b.model) == (None, None)
    assert b.camera == "unknown"

    c = m["UUID-C"]
    assert c.is_screenshot is True
    assert c.is_scan is True
    assert c.date_from_metadata is False  # source 0


def test_scan_without_db_takes_snapshot_into_out(fake_lib, tmp_path):
    out = tmp_path / "work"
    assets = sl.scan_library(str(fake_lib), None, str(out))
    assert (out / "Photos.sqlite").exists()
    assert len(assets) == 3


def test_metadata_source_2_counts_as_metadata(fake_lib, tmp_path):
    # tz offset + metadata source 2 counts as metadata
    db = make_db(tmp_path / "x.sqlite", [
        {"asset": asset_row(9, "UUID-Z"), "aa": ("X.JPG", 3600, 2, "bad", None)},
    ])
    (a,) = sl.scan_library(str(fake_lib), str(db), str(tmp_path / "o"))
    assert a.date_from_metadata is True
    assert a.exif_date is None  # unparseable EXIF string
    assert a.date == datetime(2024, 1, 2, 13, 0, 0)


def test_partial_sentinel_only_drops_sentinel_coordinate(tmp_path):
    db = make_db(tmp_path / "p.sqlite", [
        {"asset": asset_row(1, "UUID-P", lat=10.0, lon=-180.0)},
    ])
    (a,) = sl.scan_library(str(tmp_path), str(db), str(tmp_path / "o"))
    assert (a.lat, a.lon) == (10.0, None)
    assert a.has_location is False


def test_scan_is_read_only_on_db(fake_lib, tmp_path):
    db = fake_lib / "database" / "Photos.sqlite"
    before = db.read_bytes()
    sl.scan_library(str(fake_lib), str(db), str(tmp_path / "o"))
    assert db.read_bytes() == before


@pytest.mark.slow
@pytest.mark.skipif(not REAL_SNAPSHOT.exists(), reason="real snapshot absent")
def test_real_snapshot_scan(tmp_path):
    t0 = time.monotonic()
    assets = sl.scan_library("/nonexistent/Library.photoslibrary", str(REAL_SNAPSHOT),
                             str(tmp_path / "scan"))
    elapsed = time.monotonic() - t0
    assert len(assets) > 90_000
    assert len(assets) == 96_938
    assert elapsed < 60
    with_loc = sum(1 for a in assets if a.has_location)
    assert 0 < with_loc < len(assets)
    assert sum(1 for a in assets if a.kind == "video") > 0
