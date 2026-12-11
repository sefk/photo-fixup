# Brief 01: asset model, folder scanner, findings writer, CLI skeleton

You are working in a Python project managed by `uv` (already set up: `pyproject.toml`,
package at `src/photofix/`, pytest installed as a dev dependency). Read `SPEC.md`
for background; this brief is the part you implement now. Do not install packages:
use only the Python standard library plus the external programs `exiftool` and
`magick` (ImageMagick), which are installed.

SAFETY: never create, change or delete anything under
`/Volumes/ext1/Photos Library.photoslibrary`. Do not touch it at all in this task.
Never open image files with a file-reading tool; use exiftool output.

## Files to create

### `src/photofix/asset.py`

A `@dataclass` `Asset` with exactly these fields (all with defaults except the first two):

```
asset_id: str          # folder mode: path relative to the folder, with "/" separators
path: str              # absolute path to the file
filename: str = ""     # original file name (basename)
kind: str = "photo"    # "photo" or "video"
make: str | None = None
model: str | None = None
software: str | None = None
date: str | None = None        # the date the owner sees: "YYYY-MM-DDTHH:MM:SS" local, naive
tz_offset: int | None = None   # seconds east of UTC for `date`, if known
date_source: str = "none"      # "exif", "quicktime", "file", "photos", or "none"
exif_date: str | None = None   # embedded DateTimeOriginal (else CreateDate), "YYYY-MM-DDTHH:MM:SS"
gps_utc: str | None = None     # GPS date+time, UTC, "YYYY-MM-DDTHH:MM:SS"
lat: float | None = None
lon: float | None = None
width: int | None = None
height: int | None = None
is_screenshot: bool = False
is_scan: bool = False
file_mtime: str | None = None  # file modify date, "YYYY-MM-DDTHH:MM:SS" local naive
```

Plus `to_dict()` (use `dataclasses.asdict`) and a classmethod `from_dict(d)` that
ignores unknown keys. Plus a helper `iso_with_offset(date, tz_offset) -> str | None`
returning e.g. `"2011-07-04T03:12:09-07:00"` when offset is known, the naive string
when not, `None` when date is None.

### `src/photofix/scan_folder.py`

`scan_folder(root: str, cache_dir: str, progress=True) -> list[Asset]`

- Walk `root` recursively; include files whose lowercase extension is one of
  `.jpg .jpeg .heic .png .tif .tiff .gif .mov .mp4 .m4v .dng .cr2 .nef .arw`.
  Skip hidden files and directories (name starts with `.`). Sort by relative path.
- Run exiftool in batches of 200 files:
  `exiftool -json -n -api QuickTimeUTC -DateTimeOriginal -CreateDate -OffsetTimeOriginal -OffsetTime -GPSDateTime -GPSLatitude -GPSLongitude -Make -Model -Software -ImageWidth -ImageHeight -FileModifyDate -MIMEType -UserComment -d "%Y-%m-%dT%H:%M:%S" FILE...`
  Check what this actually prints on a test file before writing the parser
  (with `-n`, numbers are numbers; check how dates, GPSDateTime and offsets look).
  Use `subprocess.run` with an argument list, never a shell string.
- Map each record to an `Asset`:
  - `kind` = "video" if MIMEType starts with "video/", else "photo".
  - `exif_date` = DateTimeOriginal, else CreateDate, normalized to `YYYY-MM-DDTHH:MM:SS`
    (drop sub-seconds and any trailing timezone). Treat `0000:00:00 00:00:00` and
    empty strings as None.
  - `date` / `date_source`: exif_date with source "exif" for photos, "quicktime"
    for videos; if there is none, FileModifyDate (local, naive) with source "file".
  - `tz_offset` from OffsetTimeOriginal, else OffsetTime (format `+09:00`/`-07:00`), else None.
  - `gps_utc` from GPSDateTime (UTC), normalized; `lat`/`lon` from GPSLatitude/GPSLongitude.
  - `is_screenshot` true if the file name contains "screenshot" or "screen shot"
    (case-insensitive) or UserComment is "Screenshot".
  - `is_scan` true if file name contains "scan" (case-insensitive) or Make/Model
    contains "scanner", "scan", "epson perfection", "canoscan", "fujitsu", "scansnap".
- Cache: keep `cache_dir/folder_scan.json` mapping relative path ->
  `{"size": int, "mtime": float, "asset": asset_dict}`. Files whose size and mtime
  match the cache are not passed to exiftool again. Save the cache after every
  batch (write to a temp file and `os.replace`) so an interrupted scan resumes.
- Progress: when `progress` is true, print `scanned N/M files` to stderr after each batch.

### `src/photofix/findings.py`

- `@dataclass Finding` with fields: `id, asset_id, path, category, issue, current,
  proposed, confidence, evidence, group=None`. `to_dict()`.
- `finding_id(asset_id: str, issue: str) -> str`: `"f-" + sha1(f"{asset_id}|{issue}").hexdigest()[:10]`.
- `make_finding(asset, category, issue, proposed, confidence, evidence, group=None) -> Finding`:
  fills id, asset_id, path, and `current = {"date": iso_with_offset(asset.date, asset.tz_offset), "lat": asset.lat, "lon": asset.lon}`.
  Round confidence to 2 places.
- `write_outputs(out_dir, assets, findings, duration_s, mode, source)`:
  writes `out_dir/findings.jsonl` (one JSON object per line, sorted by id),
  `out_dir/assets.jsonl` (every asset's dict, one per line), and
  `out_dir/summary.json` with keys: `mode`, `source`, `assets_scanned`,
  `findings_total`, `by_issue` (issue -> count), `by_category`,
  `by_year` (year of the finding's current date, or "unknown" -> count),
  `by_confidence` (bands `"0.00-0.50"`, `"0.50-0.70"`, `"0.70-0.90"`, `"0.90-1.00"`; 0.9 goes in the top band),
  `scan_seconds` (rounded to 1 decimal), `generated_at` (ISO now).
- `read_findings(out_dir) -> list[dict]` and `read_assets(out_dir) -> list[Asset]`.

### `src/photofix/detect.py`

`run_all(assets: list[Asset]) -> list[Finding]` that returns `[]` for now (detectors come later).

### `src/photofix/cli.py`

`main(argv=None)` using argparse with subcommands:

- `analyze (--library PATH [--db SNAPSHOT] | --folder PATH) --out DIR [--no-progress]`:
  folder mode calls `scan_folder(folder, out/"cache")`, then `detect.run_all`, then
  `write_outputs`, prints a one-line summary (`N assets, M findings -> DIR`) and exits 0.
  Library mode: print `library mode not implemented yet` to stderr and exit 2.
- `review --out DIR`, `apply --out DIR [--dry-run]`, `undo --out DIR`: print
  `not implemented yet` and exit 2 (later briefs fill these in).
- `if __name__ == "__main__": sys.exit(main())`. `main` returns an int exit code.

## Tests

Create `tests/fixturegen.py` with a helper
`make_photo(path, *, date=None, offset=None, gps=None, gps_utc=None, make="Canon", model="Canon PowerShot S95", width=64, height=48, file_mtime=None)`:
creates a small JPEG with `magick -size {w}x{h} xc:gray path`, then sets tags with
one `exiftool -overwrite_original` call: `DateTimeOriginal`/`CreateDate` from `date`
("YYYY-MM-DDTHH:MM:SS"; convert to exif format "YYYY:MM:DD HH:MM:SS"),
`OffsetTimeOriginal` from `offset` (e.g. "-07:00"), GPS from `gps=(lat, lon)` (set
`GPSLatitude`, `GPSLatitudeRef`, `GPSLongitude`, `GPSLongitudeRef` correctly for
negative values), `GPSDateStamp`/`GPSTimeStamp` from `gps_utc`, Make/Model
(skip when None). If `file_mtime` is given, set the file's mtime with `os.utime`
after exiftool. Return the path.

Create `tests/test_scan_folder.py` covering at least: a photo with full metadata
maps to the right Asset fields (date, tz_offset, lat/lon negative longitude,
gps_utc, make/model, date_source "exif"); a photo with no date gets date_source
"file" and date equal to the file mtime; screenshot detection by name; the
cache (second scan does not call exiftool: monkeypatch the function that runs
exiftool to fail and check the scan still returns the same assets).

Create `tests/test_findings.py`: stable ids, `write_outputs` produces the three
files with the right summary counts and confidence bands.

Create `tests/test_cli.py`: `main(["analyze", "--folder", d, "--out", o, "--no-progress"])`
returns 0 and writes `findings.jsonl`, `summary.json`, `assets.jsonl`.

Use pytest's `tmp_path`. Keep tests fast.

## Done when

`uv run pytest -q` passes, and `./photofix analyze --folder <a tmp dir with two photos> --out <tmp out>`
works from the repo root. Report what you built and the test output.

## Don'ts

- Don't install packages or edit `pyproject.toml`.
- Don't write outside this repo and temp directories.
- Don't implement detectors, review, apply or library mode yet.
