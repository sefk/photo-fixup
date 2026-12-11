# B8 scan-library

Goal: library-mode scanner: read a Photos.sqlite snapshot into `list[Asset]`,
and take a snapshot when none is given.

Files you own: `photofix/scan_library.py`, `tests/test_scan_library.py`.

Safety: the library at `/Volumes/ext1/Photos Library.photoslibrary` must
never be written. You may NOT access it during development at all — work
only against the snapshot `/Users/sefk/src/photo-fixup/data/snapshot/Photos.sqlite`
(3.6 GB) and a tiny fake DB you build in tests. The snapshot is in WAL mode;
open it with URI `file:<path>?mode=ro&immutable=1` (plain mode=ro fails).

API:
- `take_snapshot(library: str, dest: str) -> str`: open
  `<library>/database/Photos.sqlite` with `?mode=ro` URI and use
  `sqlite3.Connection.backup` into dest (a path under OUT). Never anything
  else. (Not run in tests against the real library; test with a fake
  library dir in tmp_path.)
- `scan_library(library: str, db: str | None, out_dir: str, progress=None) -> list[Asset]`:
  if db None → take_snapshot into OUT/Photos.sqlite. Query (read-only):
  ZASSET (Z_PK, ZUUID, ZDIRECTORY, ZFILENAME, ZDATECREATED, ZLATITUDE,
  ZLONGITUDE, ZKIND, ZISDETECTEDSCREENSHOT, ZTRASHEDSTATE, ZADDEDDATE,
  ZWIDTH, ZHEIGHT, ZHIDDEN) LEFT JOIN ZADDITIONALASSETATTRIBUTES aa ON
  aa.ZASSET = Z_PK (ZORIGINALFILENAME, ZTIMEZONEOFFSET, ZDATECREATEDSOURCE,
  ZEXIFTIMESTAMPSTRING, ZGPSHORIZONTALACCURACY) LEFT JOIN ZEXTENDEDATTRIBUTES
  ea ON ea.ZASSET = Z_PK (ZCAMERAMAKE, ZCAMERAMODEL, ZDATECREATED,
  ZLATITUDE, ZLONGITUDE). Skip trashed (ZTRASHEDSTATE=1).
  Facts from this library: ZDATECREATED is seconds since 2001-01-01 UTC
  (Apple epoch; add 978307200 for Unix); ZTIMEZONEOFFSET is seconds east of
  UTC; ZLATITUDE/ZLONGITUDE = -180,-180 means "no location";
  ZDATECREATEDSOURCE 1 = date from embedded metadata, 0 or 3 = no embedded
  date (file/import date), 2 = rare (treat as metadata);
  ZEXIFTIMESTAMPSTRING is "YYYY:MM:DD HH:MM:SS" local, null when no EXIF date.
  ZKIND 0 photo, 1 video. Explore the snapshot schema yourself with small
  read-only queries if needed (use LIMIT).
  Mapping: asset_id = ZUUID; path = `<library>/originals/<ZDIRECTORY>/<ZFILENAME>`
  (do not check it exists); filename = ZORIGINALFILENAME or ZFILENAME;
  date = local naive (UTC + tz offset; if offset null, use UTC and tz_offset
  None); date_from_metadata per source; exif_date parsed from
  ZEXIFTIMESTAMPSTRING; lat/lon None for the -180 sentinel (keep other junk
  as-is); make/model from ZEXTENDEDATTRIBUTES; is_screenshot from
  ZISDETECTEDSCREENSHOT or filename; is_scan heuristics on make/model/
  filename (scan, Epson, Perfection, CanoScan, ScanSnap, Photomyne);
  file_date = ZADDEDDATE local; `extra` = {"hidden": bool,
  "gps_accuracy": float|None, "extended_date": iso of ea.ZDATECREATED}.
  gps_datetime: None (the DB has no GPS timestamp).
  Progress callback every 5000 rows.
- Must handle all 96,938 assets of the snapshot in < 60 s.

Tests: build a fake Photos.sqlite in tmp_path with just these tables/columns
and a few rows covering each mapping branch; test take_snapshot on a fake
library dir; plus one test (skip if the real snapshot is absent, mark slow)
that scans the real snapshot and asserts > 90,000 assets and checks a
couple of aggregate counts (e.g. number with location).

Done when: `uv run pytest -q tests/test_scan_library.py` passes.
