# Task T2: exiftool reader, folder scanner, test fixtures, `analyze` CLI

## Goal

Make `./photofix analyze --folder PATH --out DIR` work end to end: scan a
directory tree with exiftool (cached, with progress), build `Asset` objects,
run the detectors (stubs for now), and write `findings.jsonl`,
`summary.json`, `assets.jsonl`.

## Read first

`DESIGN.md`, `SPEC.md` (command-line contract), and the existing
`src/photofix/model.py`, `findings.py`, `filenames.py` (use their helpers:
`parse_exif_datetime`, `parse_offset`, `finalize`, `summarize`, writers,
`looks_like_screenshot`, `looks_like_scan`).

## Files to create

1. `src/photofix/exif.py`
   - `TAGS`: DateTimeOriginal, CreateDate, ModifyDate, OffsetTimeOriginal,
     OffsetTime, CreationDate, GPSLatitude, GPSLongitude, GPSDateStamp,
     GPSTimeStamp, Make, Model, Software, ImageDescription, FileModifyDate,
     FileSize, MIMEType.
   - `run_exiftool(paths: list[str]) -> list[dict]`: one call
     `exiftool -json -n -q -q -charset filename=utf8 -@ ARGFILE` with the tags
     as `-TAG` args and the paths in a temp argfile (one per line). Parse
     stdout JSON (empty stdout -> []). Read only, never write files.
   - `read_metadata(paths, cache_path, workers=4, batch=200, progress=True) -> dict[str, dict]`:
     cache in SQLite at `cache_path` (table `exif(path TEXT PRIMARY KEY, size INT, mtime REAL, json TEXT)`);
     a path is fresh if size and mtime (from `os.stat`) match. Run stale
     paths in batches across a `ThreadPoolExecutor(workers)`; write each batch
     to the cache as it finishes (so an interrupted run resumes). Progress line
     to stderr every batch: `exiftool: 1200/97000 files (cached 800)`.
     Returns `{abs_path: metadata_dict}` keyed by the path as given.

2. `src/photofix/scan_folder.py`
   - `MEDIA_EXT` = jpg jpeg heic heif png tif tiff gif webp dng cr2 cr3 nef arw raf orf rw2 mov mp4 m4v avi 3gp mts (lower-case, compare case-insensitively).
     `VIDEO_EXT` = mov mp4 m4v avi 3gp mts.
   - `list_media(root) -> list[str]` sorted absolute paths; skip hidden files and dirs (leading "."), skip the out dir if inside root.
   - `asset_from_meta(root, abs_path, meta) -> Asset`:
     - `asset_id` = posix relative path; `filename` = basename; kind from extension.
     - photo date: DateTimeOriginal, else CreateDate -> `date_source="exif"`.
       Offset from OffsetTimeOriginal, else OffsetTime.
     - video date: CreationDate (it carries its own offset like
       `2011:11:16 15:50:35-08:00`: use its wall time and offset) else
       QuickTime CreateDate, which is UTC: date = that value, tz_offset = 0.
       `date_source="quicktime"`. Treat `0000:00:00 00:00:00` as absent.
     - `exif_date` = the parsed embedded date (same as `date` when it came from metadata).
     - If no embedded date: `date` = FileModifyDate wall time (its offset as
       tz_offset), `date_source="file"`, `exif_date=None`.
     - `gps_utc` from GPSDateStamp (`2011:07:04`) + GPSTimeStamp (`03:12:09` or with fraction) if both present.
     - lat/lon from GPSLatitude/GPSLongitude (numeric because of `-n`); keep
       junk values like 0,0 or 999 as-is (detectors judge them); missing -> None.
     - make/model stripped strings or None.
     - `is_screenshot` = `looks_like_screenshot(filename)` or MIMEType is image/png and no Make and no DateTimeOriginal... keep it simple: screenshot by filename, or ImageDescription/Software contains "Screenshot".
     - `is_scan` = `looks_like_scan(filename)` or Make/Model contains "scan", "Perfection", "CanoScan", "ScanSnap" (case-insensitive).
     - `file_mtime` from `os.stat`.
   - `scan_folder(root, out_dir, progress=True) -> list[Asset]` uses
     `read_metadata` with cache `out_dir/cache.sqlite`.

3. `src/photofix/detect_dates.py` and `src/photofix/detect_location.py`:
   each a stub `def detect(assets: list[Asset]) -> list[Finding]: return []`
   (filled in by later tasks; keep the name `detect`).

4. `src/photofix/analyze.py`
   - `DETECTORS = [detect_dates.detect, detect_location.detect]`
   - `run_analyze(out_dir, folder=None, library=None, db=None) -> dict`:
     time it, scan (folder mode only for now; library mode raises
     `NotImplementedError("library mode: task T6")`), run detectors,
     `finalize`, write `findings.jsonl`, `assets.jsonl`, `summary.json`
     (mode "folder", source = abs folder path). Print a one-line result:
     `analyze: 123 assets, 4 findings -> DIR`. Return the summary.

5. `src/photofix/cli.py` and `src/photofix/__main__.py`
   - argparse with subcommands `analyze` (`--folder` | `--library` [`--db`],
     mutually exclusive and required, `--out` required), `review`, `apply`
     (`--dry-run`), `undo`, all with `--out`. review/apply/undo print
     `not implemented yet` and exit 1 for now.
   - `main(argv=None)` returns an int exit code; `__main__.py` does
     `raise SystemExit(main())`.

6. `tests/fixtures.py` (helpers, not a test module):
   `make_image(path, *, date=None, offset=None, gps=None, gps_utc=None, make=None, model=None, description=None, mtime=None, color="gray")`
   - Creates parent dirs, writes a 64x48 JPEG (or PNG if the suffix is .png)
     with `magick -size 64x48 xc:COLOR PATH`.
   - Then ONE `exiftool -overwrite_original -q` call setting only the given
     tags: `date` (datetime) -> DateTimeOriginal and CreateDate; `offset`
     ("+02:00") -> OffsetTimeOriginal; `gps` ((lat, lon)) -> GPSLatitude,
     GPSLatitudeRef, GPSLongitude, GPSLongitudeRef (refs from sign, values abs);
     `gps_utc` (datetime) -> GPSDateStamp and GPSTimeStamp; make, model,
     ImageDescription. Skip the exiftool call when nothing is set.
   - If `mtime` (datetime) is given, `os.utime` the file to it.
   - Returns the Path.

7. `tests/test_scan_folder.py`: using `tmp_path` and `fixtures.make_image`:
   a photo with date+offset+gps, one with no date (falls back to mtime,
   date_source "file"), a 0,0 GPS photo (lat 0.0 kept), a screenshot PNG by
   name, a nested subdirectory (asset_id is "sub/x.jpg"), a hidden file
   skipped; cache: second `scan_folder` call does not run exiftool again
   (monkeypatch `photofix.exif.run_exiftool` to fail on the second run) and a
   touched file is re-read.
   `tests/test_cli.py`: `main(["analyze", "--folder", ..., "--out", ...])`
   returns 0 and writes the three files; summary has assets_scanned right.

## Done when

`uv run pytest -q` passes (all tests, including the existing ones), and
`./photofix analyze --folder <a tmp dir with 3 fixture images> --out <tmp out>`
exits 0. Put both outputs in your report.

## Don't

- Don't edit `model.py`, `findings.py`, `filenames.py` unless a test of yours
  reveals a real bug there; if so say so in the report.
- Don't implement detectors, review, apply, or library mode.
- exiftool must never be called with a write option on anything except files
  inside a pytest `tmp_path`.
- Never read or write under `/Volumes/ext1/Photos Library.photoslibrary` or `../data`.
- No third-party Python packages, no network, no git commands that change state.
