# photofix design

Read `SPEC.md` for the requirement. This file fixes the architecture and the
interfaces between modules so each piece can be built and tested alone.

## Safety rules (bind every line of code)

- Nothing may ever write under `/Volumes/ext1/Photos Library.photoslibrary`.
  Library mode only *reads*: the SQLite snapshot (opened read-only) and
  exiftool reading originals. Never pass a library path to an exiftool write.
- No network calls. Python stdlib + exiftool + ImageMagick only.
- Tests never touch the real library or `../data`; they build fixtures in
  `tmp_path`.

## Layout

```
photofix                    shell wrapper -> python -m photofix
src/photofix/
  __main__.py               from photofix.cli import main; main()
  cli.py                    argparse: analyze | review | apply | undo
  model.py                  Asset, Finding dataclasses, time helpers
  exif.py                   run exiftool in batches, parse JSON -> dict
  scan_folder.py            folder -> list[Asset], with cache
  scan_library.py           Photos snapshot (+exiftool) -> list[Asset]
  filenames.py              parse dates / sequence numbers from file names
  detect_dates.py           date detectors
  detect_location.py        location detectors
  analyze.py                runs scan + detectors, writes outputs
  findings.py               ids, jsonl/summary writing and reading
  review.py                 decisions store, CLI approve/reject, web UI
  apply.py                  apply / undo, folder + library backends
tests/
  fixtures.py               helpers that build synthetic photos with magick+exiftool
  test_*.py
```

## Core data model (`model.py`)

```python
@dataclass
class Asset:
    asset_id: str              # folder: path relative to root (posix); library: ZUUID
    path: str                  # absolute path of the original
    kind: str                  # "photo" | "video"
    filename: str              # name to parse for dates/sequence (library: original filename)
    date: datetime | None      # capture date as the owner sees it. Naive LOCAL wall time.
    tz_offset: int | None      # seconds east of UTC for `date`, if known
    date_source: str           # "exif" | "quicktime" | "filename" | "file" | "photos"
    exif_date: datetime | None # DateTimeOriginal (or QuickTime CreateDate converted to local if offset known), naive
    gps_utc: datetime | None   # GPSDateStamp+GPSTimeStamp, naive UTC
    lat: float | None
    lon: float | None
    make: str | None
    model: str | None
    is_screenshot: bool = False
    is_scan: bool = False
    file_mtime: datetime | None = None
    extra: dict = field(default_factory=dict)   # free-form, JSON-serialisable

    @property
    def device(self) -> str:  # "Make Model" or "unknown"
    @property
    def utc(self) -> datetime | None:  # date - tz_offset if both known, else None
```

`Asset.to_dict()` / `Asset.from_dict()` round-trip through JSON (datetimes as
ISO strings). `analyze` writes all assets to `DIR/assets.jsonl` so review can
show neighbours.

```python
@dataclass
class Finding:
    asset_id: str
    path: str
    category: str              # "date" | "location"
    issue: str                 # one of the seven codes in SPEC.md
    current: dict              # {"date": iso|None, "lat": float|None, "lon": float|None}
    proposed: dict | None      # only the fields to change, or None
    confidence: float          # 0..1, rounded to 2 places
    evidence: str
    group: str | None = None
    id: str = ""               # filled in by findings.assign_ids
```

`model.iso(dt, offset)` formats a date: `2011-07-04T03:12:09-07:00` when offset
is known, `2011-07-04T03:12:09` when not. `model.current_of(asset)` builds the
`current` dict.

## Finding ids (`findings.py`)

`id = "f-" + sha1(f"{asset_id}|{issue}").hexdigest()[:10]`: stable across
reruns. One finding per (asset, issue). If two detectors produce the same
(asset, issue), keep the one with higher confidence.

## Detectors

Each detector is a pure function `detect_x(assets: list[Asset]) -> list[Finding]`
with no I/O, so it is tested on hand-built `Asset` lists. `analyze.py` calls
them all, dedupes, assigns ids, and writes outputs.

## Output directory `DIR`

| file | written by | content |
|---|---|---|
| `findings.jsonl` | analyze | one finding per line |
| `summary.json` | analyze | counts: assets_scanned, by_issue, by_year, by_confidence (bands `0.0-0.5`,`0.5-0.7`,`0.7-0.9`,`0.9-1.0`), duration_seconds, mode, source |
| `assets.jsonl` | analyze | every scanned asset (`Asset.to_dict`) |
| `cache.sqlite` | scanners | exiftool results keyed by (path, size, mtime) |
| `decisions.json` | review | `{finding_id: {"decision": "approved"|"rejected", "at": iso}}` |
| `undo.jsonl` | apply | one line per change: finding id, asset, prior values, new values, time |
| `applied.json` | apply | finding ids applied and not undone |
| `thumbs/` | review | cached jpeg thumbnails |

## Modes

- Folder: `--folder PATH`. exiftool only. `asset_id` = relative path.
- Library: `--library PATH [--db SNAPSHOT]`. The snapshot is opened with
  `sqlite3.connect("file:" + quote(path) + "?mode=ro&immutable=1", uri=True)`
  (`immutable=1` is required: the snapshot is in WAL mode and plain `mode=ro`
  fails). With no `--db`, take a snapshot of `PATH/database/Photos.sqlite`
  into `DIR/snapshot/Photos.sqlite` via
  `sqlite3 "file:...?mode=ro" ".backup DEST"`.
