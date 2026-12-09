# Brief 08: library mode scanner (Photos database snapshot + exiftool)

**How to work:** start writing code within your first few steps; don't plan the whole task up front. Keep each file write short (under ~150 lines; add more with further edits) and run `uv run pytest -q` after each piece.

Python project managed by `uv`, package in `src/photofix/`. Read `SPEC.md`
("Hard rules", "Inputs: two modes") and the existing `asset.py`,
`scan_folder.py`, `cli.py`. Standard library only (`sqlite3`); don't install
packages or edit `pyproject.toml`.

SAFETY — read twice:
- Never create, change or delete anything under
  `/Volumes/ext1/Photos Library.photoslibrary`. Do not run the scanner against
  the real library in this task; tests use a small fake database you build in
  `tmp_path`. The real library and `../data` are off limits to you.
- Open every Photos database **read-only**: `sqlite3.connect(f"file:{quoted path}?mode=ro&immutable=1", uri=True)`
  (quote the path with `urllib.parse.quote`). `immutable=1` is required: the
  snapshot is in WAL mode and a plain read-only open fails.
- Never open image files with a file-reading tool.

## `src/photofix/scan_library.py`

`take_snapshot(library: str, dest_dir: str) -> str`: copy
`<library>/database/Photos.sqlite` to `dest_dir/Photos.sqlite` with the sqlite
backup API: open the source with `file:...?mode=ro` (uri=True), open the
destination normally, `src.backup(dst)`, close both. Return the destination path.
Refuse (`ValueError`) if `dest_dir` is inside the library.

`scan_library(library: str, db: str, cache_dir: str, use_exiftool=True, progress=True) -> list[Asset]`

1. Query (Core Data timestamps are seconds since 2001-01-01 UTC):

```sql
SELECT a.ZUUID, a.ZDIRECTORY, a.ZFILENAME, a.ZDATECREATED, a.ZLATITUDE, a.ZLONGITUDE,
       a.ZKIND, a.ZKINDSUBTYPE, a.ZISDETECTEDSCREENSHOT, a.ZWIDTH, a.ZHEIGHT,
       b.ZORIGINALFILENAME, b.ZTIMEZONEOFFSET, b.ZEXIFTIMESTAMPSTRING, b.ZDATECREATEDSOURCE,
       e.ZCAMERAMAKE, e.ZCAMERAMODEL
FROM ZASSET a
JOIN ZADDITIONALASSETATTRIBUTES b ON b.ZASSET = a.Z_PK
LEFT JOIN ZEXTENDEDATTRIBUTES e ON e.ZASSET = a.Z_PK
WHERE a.ZTRASHEDSTATE = 0
ORDER BY a.ZDATECREATED
```

2. Map each row to an `Asset`:
   - `asset_id` = ZUUID; `path` = `<library>/originals/<ZDIRECTORY>/<ZFILENAME>`;
     `filename` = ZORIGINALFILENAME (fall back to ZFILENAME).
   - `kind` = "video" if ZKIND == 1 else "photo".
   - `tz_offset` = ZTIMEZONEOFFSET (seconds, may be NULL).
   - `date` = ZDATECREATED + 978307200 as a UTC epoch, plus tz_offset if known,
     formatted naive `YYYY-MM-DDTHH:MM:SS` (this is the local time Photos shows).
     None if ZDATECREATED is NULL.
   - `date_source`: "photos" when ZDATECREATEDSOURCE == 1 or 2 (from the file's
     metadata), otherwise "file" (0 and 3: Photos had no capture date and used a
     file or import date).
   - `exif_date` = ZEXIFTIMESTAMPSTRING normalized (`2011:07:04 03:12:09` ->
     `2011-07-04T03:12:09`; `0000:00:00 00:00:00`, empty, or unparsable -> None).
   - `lat`/`lon`: Photos stores -180.0, -180.0 for "no location" -> both None.
     Otherwise the stored values (including junk like 0,0 — the detectors judge that).
   - `make`/`model` from ZCAMERAMAKE/ZCAMERAMODEL.
   - `is_screenshot` = ZISDETECTEDSCREENSHOT == 1 or ZKINDSUBTYPE == 10, or the same
     file-name rule as folder mode (reuse/extract it from `scan_folder.py`).
   - `is_scan`: the same rule as folder mode (reuse it).
   - `width`/`height` from ZWIDTH/ZHEIGHT.
3. If `use_exiftool`: fill `gps_utc` (and, if `make`/`model` are empty, those) by
   running exiftool on the originals in batches of 200:
   `exiftool -json -n -fast2 -GPSDateTime -Make -Model -d "%Y-%m-%dT%H:%M:%S" FILE...`
   — reading only. Skip paths that don't exist (count them; iCloud may keep
   originals offline) and report the count at the end on stderr. Cache results in
   `cache_dir/library_exif.json` keyed by asset_id with `{"size", "mtime", "gps_utc", "make", "model"}`,
   saved atomically after every batch (resumable); a cached entry with the same
   size and mtime is reused. Print `exiftool N/M` progress to stderr per batch when `progress`.
   Run exiftool batches in a `concurrent.futures.ThreadPoolExecutor(max_workers=4)`
   (each batch is its own subprocess) to speed up the external drive.

## CLI

`analyze --library PATH [--db SNAPSHOT] [--no-exiftool] --out DIR`:
- If `--db` is not given, call `take_snapshot(PATH, OUT/"snapshot")` and use it.
- Then `scan_library`, `detect.run_all`, `write_outputs(..., mode="library", source=PATH)`.
- Same one-line summary as folder mode. Exit 0.

## Tests: `tests/test_scan_library.py`

Build a fake library in `tmp_path`: `fake.photoslibrary/database/Photos.sqlite`
with just the three tables and the columns used above (create them with
`CREATE TABLE`), a few rows, and `originals/<dir>/<file>.jpg` made with
`tests/fixturegen.make_photo` (one with GPS time). Cover: date conversion with a
tz offset (e.g. ZDATECREATED for 2011-07-04T10:12:09Z with offset -25200 ->
`2011-07-04T03:12:09`, tz_offset -25200); -180/-180 -> None; trashed rows
excluded; date_source mapping for sources 0, 1, 3; exif_date normalization and
`0000:00:00 00:00:00` -> None; screenshot flag; gps_utc filled by exiftool; the
exiftool cache is reused on a second scan (monkeypatch the exiftool runner to
fail); a missing original is skipped without error; `take_snapshot` produces a
readable copy and refuses a destination inside the library; the database file's
bytes are unchanged after a scan (sha1 before/after); the CLI with `--db` writes
findings with `mode` "library" in summary.json.

## Done when

`uv run pytest -q` passes (all tests, old and new). Report what you built and the
final test summary line.

## Don'ts

- Don't touch `/Volumes/ext1` or `../data`. Don't write any database except the
  snapshot copy and test files in `tmp_path`.
- Don't change detectors, review, apply, `Asset`, or the findings format.
- Don't install packages; don't write outside this repo and temp dirs.
