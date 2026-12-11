# Task T8: library mode scanner

## Goal

Make `./photofix analyze --library PATH [--db SNAPSHOT] --out DIR` work:
read assets from a Photos database snapshot (read-only), enrich them with
exiftool on the originals (cached), and run the same detectors.

## Absolute safety rules

- The real library at `/Volumes/ext1/Photos Library.photoslibrary` and the
  snapshot under `../data` must NOT be opened, read, listed or written by you
  during this task. Test only against a small fake database you build in
  `tmp_path` with the schema subset below.
- Code may only ever READ a library: open SQLite with
  `sqlite3.connect("file:" + urllib.parse.quote(path) + "?mode=ro&immutable=1", uri=True)`;
  exiftool only reads (no write options). Never create files inside the
  library path.

## Read first

`DESIGN.md` (Modes section), `src/photofix/scan_folder.py` (copy how it
builds `Asset`s and uses `exif.read_metadata`), `analyze.py`, `cli.py`,
`model.py`.

## Database facts (Photos.sqlite)

Query (join on `aa.ZASSET = a.Z_PK` and `e.ZASSET = a.Z_PK`, LEFT JOINs):

| column | meaning |
|---|---|
| `a.ZUUID` | asset id |
| `a.ZKIND` | 0 photo, 1 video |
| `a.ZTRASHEDSTATE` | skip rows where != 0 |
| `a.ZDATECREATED` | float seconds since 2001-01-01T00:00:00 UTC (the date Photos shows) |
| `a.ZLATITUDE`, `a.ZLONGITUDE` | location; -180.0 / -180.0 means none (-> None) |
| `a.ZDIRECTORY`, `a.ZFILENAME` | original at `PATH/originals/<ZDIRECTORY>/<ZFILENAME>` |
| `a.ZISDETECTEDSCREENSHOT` | 1 = screenshot |
| `a.ZCLOUDLOCALSTATE` | 1 = original is on disk; 0 = only in iCloud (skip exiftool for it) |
| `aa.ZTIMEZONEOFFSET` | seconds east of UTC, may be NULL |
| `aa.ZEXIFTIMESTAMPSTRING` | `"2011:11:16 15:50:35"` from the file's EXIF, NULL when the file had no capture date |
| `aa.ZORIGINALFILENAME` | the file name at import, e.g. `IMG_3105.MOV` |
| `e.ZCAMERAMAKE`, `e.ZCAMERAMODEL` | camera |

Build `Asset`:
- `asset_id` = ZUUID; `path` = original path; `filename` = ZORIGINALFILENAME
  (fallback ZFILENAME); kind from ZKIND.
- `date` = UTC from ZDATECREATED plus ZTIMEZONEOFFSET (naive local wall time);
  `tz_offset` = ZTIMEZONEOFFSET (None if NULL; then `date` is naive UTC).
- `exif_date` = parsed ZEXIFTIMESTAMPSTRING (`model.parse_exif_datetime`).
- `date_source` = `"photos"` when ZEXIFTIMESTAMPSTRING is set, else `"file"`
  (the shown date is an import/file date).
- lat/lon as above; make/model; `is_screenshot` = ZISDETECTEDSCREENSHOT == 1
  or filename looks like a screenshot; `is_scan` like scan_folder does.
- `extra` = `{"local": bool(ZCLOUDLOCALSTATE)}`.

Exiftool enrichment (unless `exif=False`): for local originals, call
`exif.read_metadata(paths, out_dir/"cache.sqlite", progress=True)`; from the
result set `gps_utc` (GPSDateStamp + GPSTimeStamp, same parsing as
scan_folder; move that parsing into a shared helper in `exif.py` or
`model.py` rather than duplicating it) and, when ZTIMEZONEOFFSET is NULL and
the file has OffsetTimeOriginal, nothing else changes (just keep it in
`extra["exif_offset"]`). A file exiftool cannot read is simply not enriched.
Print progress to stderr.

## `src/photofix/scan_library.py`

- `open_snapshot(db_path) -> sqlite3.Connection` (read-only URI as above).
- `make_snapshot(library, out_dir) -> str`: when no `--db`, run
  `sqlite3 "file:<library>/database/Photos.sqlite?mode=ro" ".backup <out_dir>/snapshot/Photos.sqlite"`
  via subprocess (argument list, no shell) and return the new path. The
  source is only read.
- `scan_library(library, db, out_dir, exif=True, progress=True) -> list[Asset]`.

## Wire-up

- `analyze.run_analyze`: library mode calls `scan_library` (snapshot first
  if `db` is None); summary mode `"library"`, source = library path, plus
  `"db"` = snapshot path.
- `cli.py`: `analyze --library PATH [--db SNAPSHOT] [--no-exif]`; `--no-exif`
  also works for folder mode? No: only library mode; ignore it otherwise.
- Make `analyze` print elapsed time and finding counts by issue at the end.

## Tests: `tests/test_scan_library.py`

Create in `tmp_path`: a fake library dir `Fake.photoslibrary/originals/A/`
with two real JPEGs (via `tests/fixtures.make_image`, one with GPS date/time
tags) and `database/Photos.sqlite` with tables `ZASSET`,
`ZADDITIONALASSETATTRIBUTES`, `ZEXTENDEDATTRIBUTES` holding only the columns
above (plus `Z_PK`, `ZASSET`). Rows: a normal photo with offset and GPS, a
photo with NULL exif timestamp (-> date_source "file"), a trashed row
(skipped), a non-local row (no exiftool), a -180 location (-> None), a
screenshot. Assert:
- the Asset fields (dates converted correctly: ZDATECREATED 343180292 with
  offset -28800 is 2011-11-16 15:51:32 local).
- `gps_utc` comes from the JPEG via exiftool.
- `make_snapshot` creates a readable copy; the source file's bytes and mtime
  are unchanged after the scan (also no `-wal`/`-shm` files appear next to it).
- `cli.main(["analyze", "--library", lib, "--db", snap, "--out", out])` exits
  0 and writes findings.jsonl, summary.json (mode "library"), assets.jsonl.

## Done when

`uv run pytest -q` passes in full. Put the output in your report.

## Don't

- Don't touch `/Volumes/ext1/...` or `../data` at all (not even read).
- Don't change detectors. No third-party packages, no network, no git
  commands that change state.
