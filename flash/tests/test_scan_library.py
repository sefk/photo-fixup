"""Library mode against a fake .photoslibrary built in tmp_path.

Nothing here touches a real library: the database is three CREATE TABLEs and
a handful of rows, the originals are fixturegen JPEGs.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone

import pytest
from fixturegen import make_photo

from photofix import scan_library as sl
from photofix.cli import main

CORE_DATA_EPOCH = 978307200


def core_data(value: str) -> int:
    """``"2011-07-04T10:12:09Z"`` (UTC) -> Core Data seconds since 2001."""

    moment = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=timezone.utc
    )
    return int(moment.timestamp()) - CORE_DATA_EPOCH


SCHEMA = """
CREATE TABLE ZASSET (
    Z_PK INTEGER PRIMARY KEY,
    ZUUID TEXT,
    ZDIRECTORY TEXT,
    ZFILENAME TEXT,
    ZDATECREATED REAL,
    ZLATITUDE REAL,
    ZLONGITUDE REAL,
    ZKIND INTEGER,
    ZKINDSUBTYPE INTEGER,
    ZISDETECTEDSCREENSHOT INTEGER,
    ZWIDTH INTEGER,
    ZHEIGHT INTEGER,
    ZTRASHEDSTATE INTEGER DEFAULT 0
);
CREATE TABLE ZADDITIONALASSETATTRIBUTES (
    Z_PK INTEGER PRIMARY KEY,
    ZASSET INTEGER,
    ZORIGINALFILENAME TEXT,
    ZTIMEZONEOFFSET INTEGER,
    ZEXIFTIMESTAMPSTRING TEXT,
    ZDATECREATEDSOURCE INTEGER
);
CREATE TABLE ZEXTENDEDATTRIBUTES (
    Z_PK INTEGER PRIMARY KEY,
    ZASSET INTEGER,
    ZCAMERAMAKE TEXT,
    ZCAMERAMODEL TEXT
);
"""

# (uuid, directory, filename, datecreated UTC, lat, lon, kind, subtype,
#  screenshot, width, height, trashed, original name, tz offset, exif string,
#  date source, make, model)
ROWS = [
    ("A1", "1/1", "IMG_0001.jpg", "2011-07-04T10:12:09Z", 37.123, -122.456,
     0, 0, 0, 64, 48, 0, "IMG_0001.JPG", -25200, "2011:07:04 03:12:09", 1,
     "Canon", "Canon PowerShot S95"),
    ("B2", "1/2", "IMG_0002.jpg", "2015-03-01T12:00:00Z", -180.0, -180.0,
     0, 0, 0, 64, 48, 0, None, None, "0000:00:00 00:00:00", 0,
     None, None),
    ("C3", "1/3", "IMG_0003.jpg", "2016-01-01T00:00:00Z", 1.0, 2.0,
     0, 0, 0, 8, 8, 1, "IMG_0003.jpg", 0, None, 1, None, None),
    ("D4", "1/4", "IMG_0004.jpg", "2020-01-02T17:14:11Z", -180.0, -180.0,
     0, 0, 1, 64, 48, 0, "IMG_0004.jpg", -25200, None, 3, None, None),
    # Video whose original is not on disk (iCloud kept it offline).
    ("E5", "1/5", "CLIP_0005.mov", "2021-06-01T00:00:00Z", 0.0, 0.0,
     1, 0, 0, None, None, 0, "CLIP 0005.MOV", 3600, None, 2, None, None),
    ("F6", "1/6", "IMG_0006.jpg", "2022-02-02T02:02:02Z", -180.0, -180.0,
     0, 10, 0, 8, 8, 0, "IMG_0006.jpg", None, "", 1, None, None),
    ("G7", "1/7", "scan0007.jpg", "2023-03-03T03:03:03Z", -180.0, -180.0,
     0, 0, 0, 64, 48, 0, "scan0007.jpg", None, None, 0,
     "Epson", "Epson Perfection V600"),
]


def make_library(tmp_path, *, wal: bool = True) -> str:
    """A minimal fake .photoslibrary with a database and some originals."""

    library = tmp_path / "fake.photoslibrary"
    (library / "database").mkdir(parents=True, exist_ok=True)
    db_path = library / "database" / "Photos.sqlite"

    conn = sqlite3.connect(str(db_path))
    if wal:
        conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    for index, row in enumerate(ROWS, start=1):
        conn.execute(
            "INSERT INTO ZASSET (Z_PK, ZUUID, ZDIRECTORY, ZFILENAME, ZDATECREATED,"
            " ZLATITUDE, ZLONGITUDE, ZKIND, ZKINDSUBTYPE, ZISDETECTEDSCREENSHOT,"
            " ZWIDTH, ZHEIGHT, ZTRASHEDSTATE) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (index, row[0], row[1], row[2], core_data(row[3]), row[4], row[5],
             row[6], row[7], row[8], row[9], row[10], row[11]),
        )
        conn.execute(
            "INSERT INTO ZADDITIONALASSETATTRIBUTES (Z_PK, ZASSET,"
            " ZORIGINALFILENAME, ZTIMEZONEOFFSET, ZEXIFTIMESTAMPSTRING,"
            " ZDATECREATEDSOURCE) VALUES (?,?,?,?,?,?)",
            (index, index, row[12], row[13], row[14], row[15]),
        )
        conn.execute(
            "INSERT INTO ZEXTENDEDATTRIBUTES (Z_PK, ZASSET, ZCAMERAMAKE,"
            " ZCAMERAMODEL) VALUES (?,?,?,?)",
            (index, index, row[16], row[17]),
        )
    conn.commit()
    conn.close()

    originals = library / "originals"
    make_photo(
        str(originals / "1/1" / "IMG_0001.jpg"),
        date="2011-07-04T03:12:09",
        offset="-07:00",
        gps=(37.123, -122.456),
        gps_utc="2011-07-04T10:12:09",
    )
    make_photo(str(originals / "1/2" / "IMG_0002.jpg"), date=None)
    make_photo(str(originals / "1/3" / "IMG_0003.jpg"), date="2016-01-01T00:00:00")
    make_photo(str(originals / "1/4" / "IMG_0004.jpg"), date=None)
    # 1/5 CLIP_0005.mov deliberately missing: the original is not on disk.
    make_photo(str(originals / "1/6" / "IMG_0006.jpg"), date="2022-02-02T02:02:02",
               width=8, height=8)
    make_photo(str(originals / "1/7" / "scan0007.jpg"), date=None,
               make="Epson", model="Epson Perfection V600")
    return str(library)


def scan(tmp_path, library, cache_dir=None, progress=False, **kwargs):
    return sl.scan_library(
        library,
        os.path.join(library, "database", "Photos.sqlite"),
        str(cache_dir or tmp_path / "cache"),
        progress=progress,
        **kwargs,
    )


def by_id(assets):
    return {a.asset_id: a for a in assets}


# --------------------------------------------------------------------------
# mapping
# --------------------------------------------------------------------------


def test_date_uses_core_data_epoch_and_tz_offset(tmp_path):
    library = make_library(tmp_path)

    scanned = scan(tmp_path, library, use_exiftool=False)
    assets = by_id(scanned)

    first = assets["A1"]
    assert first.date == "2011-07-04T03:12:09"
    assert first.tz_offset == -25200
    assert first.asset_id == "A1"
    assert first.path == os.path.join(library, "originals", "1/1", "IMG_0001.jpg")
    assert first.filename == "IMG_0001.JPG"
    assert first.kind == "photo"
    assert (first.width, first.height) == (64, 48)
    assert first.make == "Canon"
    assert first.model == "Canon PowerShot S95"
    # Assets are returned oldest first, trashed rows left out.
    assert [a.asset_id for a in scanned] == ["A1", "B2", "D4", "E5", "F6", "G7"]


def test_missing_tz_offset_keeps_utc_wall_time(tmp_path):
    library = make_library(tmp_path)

    assets = by_id(scan(tmp_path, library, use_exiftool=False))

    assert assets["B2"].tz_offset is None
    assert assets["B2"].date == "2015-03-01T12:00:00"
    # ZORIGINALFILENAME was NULL, so the stored file name stands in.
    assert assets["B2"].filename == "IMG_0002.jpg"


def test_location_sentinel_and_junk(tmp_path):
    library = make_library(tmp_path)

    assets = by_id(scan(tmp_path, library, use_exiftool=False))

    assert (assets["A1"].lat, assets["A1"].lon) == (pytest.approx(37.123),
                                                    pytest.approx(-122.456))
    # -180/-180 is Photos' "no location".
    assert (assets["B2"].lat, assets["B2"].lon) == (None, None)
    # 0,0 is junk but real data: the detectors decide what it means.
    assert (assets["E5"].lat, assets["E5"].lon) == (0.0, 0.0)


def test_date_source_mapping(tmp_path):
    library = make_library(tmp_path)

    assets = by_id(scan(tmp_path, library, use_exiftool=False))

    assert assets["A1"].date_source == "photos"      # source 1
    assert assets["E5"].date_source == "photos"      # source 2
    assert assets["B2"].date_source == "file"        # source 0
    assert assets["D4"].date_source == "file"        # source 3


def test_exif_date_is_normalized_or_dropped(tmp_path):
    library = make_library(tmp_path)

    assets = by_id(scan(tmp_path, library, use_exiftool=False))

    assert assets["A1"].exif_date == "2011-07-04T03:12:09"
    assert assets["B2"].exif_date is None   # 0000:00:00 00:00:00
    assert assets["F6"].exif_date is None   # empty string
    assert assets["D4"].exif_date is None   # NULL


def test_screenshot_and_scan_flags(tmp_path):
    library = make_library(tmp_path)

    assets = by_id(scan(tmp_path, library, use_exiftool=False))

    assert assets["D4"].is_screenshot is True    # ZISDETECTEDSCREENSHOT
    assert assets["F6"].is_screenshot is True    # ZKINDSUBTYPE 10
    assert assets["A1"].is_screenshot is False
    assert assets["G7"].is_scan is True          # name and scanner make
    assert assets["A1"].is_scan is False


def test_video_kind(tmp_path):
    library = make_library(tmp_path)

    assets = by_id(scan(tmp_path, library, use_exiftool=False))

    assert assets["E5"].kind == "video"
    assert assets["E5"].width is None


# --------------------------------------------------------------------------
# exiftool on the originals
# --------------------------------------------------------------------------


def test_gps_utc_comes_from_exiftool(tmp_path):
    library = make_library(tmp_path)

    assets = by_id(scan(tmp_path, library))

    assert assets["A1"].gps_utc == "2011-07-04T10:12:09"
    # Nothing to read on the asset whose original is missing.
    assert assets["E5"].gps_utc is None
    cache_file = tmp_path / "cache" / "library_exif.json"
    assert cache_file.exists()
    cached = json.loads(cache_file.read_text(encoding="utf-8"))
    assert set(cached) == {"A1", "B2", "D4", "F6", "G7"}
    entry = cached["A1"]
    assert entry["gps_utc"] == "2011-07-04T10:12:09"
    assert set(entry) == {"size", "mtime", "gps_utc", "make", "model"}


def test_exiftool_fills_only_missing_camera_fields(tmp_path, monkeypatch):
    library = make_library(tmp_path)

    # A record with no camera in the database but one in the file.
    conn = sqlite3.connect(os.path.join(library, "database", "Photos.sqlite"))
    conn.execute("UPDATE ZEXTENDEDATTRIBUTES SET ZCAMERAMAKE = NULL,"
                 " ZCAMERAMODEL = NULL WHERE ZASSET = 1")
    conn.commit()
    conn.close()

    assets = by_id(scan(tmp_path, library))
    assert assets["A1"].make == "Canon"
    assert assets["A1"].model == "Canon PowerShot S95"


def test_exiftool_cache_is_reused_on_the_second_scan(tmp_path, monkeypatch):
    library = make_library(tmp_path)

    first = scan(tmp_path, library)

    def boom(paths):  # pragma: no cover - must not run
        raise AssertionError(f"exiftool should not rerun, asked for {len(paths)}")

    monkeypatch.setattr(sl, "run_library_exiftool", boom)

    assert scan(tmp_path, library) == first


def test_missing_original_is_skipped_not_an_error(tmp_path, capsys):
    library = make_library(tmp_path)

    assets = by_id(scan(tmp_path, library))

    assert assets["E5"].path.endswith("1/5/CLIP_0005.mov")
    assert not os.path.exists(assets["E5"].path)
    assert assets["E5"].gps_utc is None
    err = capsys.readouterr().err
    assert "1 of 6 originals not on disk" in err


def test_exiftool_progress_is_reported_per_batch(tmp_path, monkeypatch, capsys):
    library = make_library(tmp_path)
    calls: list[list[str]] = []
    real = sl.run_library_exiftool

    def spy(paths):
        calls.append(list(paths))
        return real(paths)

    monkeypatch.setattr(sl, "run_library_exiftool", spy)

    scan(tmp_path, library, progress=True)

    assert len(calls) == 1  # one batch of five at the folder-mode batch size
    assert len(calls[0]) == 5
    assert "exiftool 5/5" in capsys.readouterr().err


# --------------------------------------------------------------------------
# snapshot safety
# --------------------------------------------------------------------------


def test_take_snapshot_copies_the_database_readably(tmp_path):
    library = make_library(tmp_path)
    source = os.path.join(library, "database", "Photos.sqlite")
    before = hashlib.sha1(open(source, "rb").read()).hexdigest()

    dest = sl.take_snapshot(library, str(tmp_path / "out" / "snapshot"))

    assert dest == str(tmp_path / "out" / "snapshot" / "Photos.sqlite")
    # The copy keeps the WAL journal mode of the live database, which is why
    # reads have to be opened immutable as well as read-only.
    conn = sqlite3.connect(dest)
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("SELECT COUNT(*) FROM ZASSET").fetchone()[0] == len(ROWS)
    conn.close()

    # The library itself is untouched, and the copy reads through scan_library.
    assert hashlib.sha1(open(source, "rb").read()).hexdigest() == before
    assets = sl.scan_library(library, dest, str(tmp_path / "cache"),
                             use_exiftool=False, progress=False)
    assert len(assets) == len(ROWS) - 1


def test_take_snapshot_refuses_to_write_inside_the_library(tmp_path):
    library = make_library(tmp_path)

    with pytest.raises(ValueError):
        sl.take_snapshot(library, os.path.join(library, "database", "snap"))
    with pytest.raises(ValueError):
        sl.take_snapshot(library, library)
    assert not (tmp_path / "fake.photoslibrary" / "database" / "snap").exists()


def test_scan_does_not_change_the_database_bytes(tmp_path):
    library = make_library(tmp_path)
    db = os.path.join(library, "database", "Photos.sqlite")
    before = hashlib.sha1(open(db, "rb").read()).hexdigest()

    scan(tmp_path, library)

    assert hashlib.sha1(open(db, "rb").read()).hexdigest() == before


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def test_cli_library_with_db_writes_outputs(tmp_path):
    library = make_library(tmp_path)
    out = tmp_path / "out"

    code = main(["analyze", "--library", library,
                 "--db", os.path.join(library, "database", "Photos.sqlite"),
                 "--no-exiftool", "--no-progress", "--out", str(out)])

    assert code == 0
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["mode"] == "library"
    assert summary["source"] == os.path.abspath(library)
    assert summary["assets_scanned"] == len(ROWS) - 1

    rows = [json.loads(line)
            for line in (out / "findings.jsonl").read_text(encoding="utf-8")
                .splitlines() if line]
    assert rows, "the fake library has planted problems to find"
    assert all(r["asset_id"] in {row[0] for row in ROWS} for r in rows)


def test_cli_library_without_db_takes_its_own_snapshot(tmp_path, monkeypatch):
    library = make_library(tmp_path)
    out = tmp_path / "out"

    # No exiftool and no real snapshot machinery needed for this check.
    monkeypatch.setattr(sl, "run_library_exiftool", lambda paths: [])

    code = main(["analyze", "--library", library, "--no-exiftool",
                 "--no-progress", "--out", str(out)])

    assert code == 0
    snapshot = out / "snapshot" / "Photos.sqlite"
    assert snapshot.exists()
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["assets_scanned"] == len(ROWS) - 1


def test_cli_library_errors(tmp_path):
    out = tmp_path / "out"
    assert main(["analyze", "--library", str(tmp_path / "nope.photoslibrary"),
                 "--out", str(out)]) == 2

    library = make_library(tmp_path)
    assert main(["analyze", "--library", library, "--db", str(tmp_path / "no.db"),
                 "--out", str(out)]) == 2
