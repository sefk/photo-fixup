# photofix: find and repair photo metadata errors

One spec, three independent implementations (`claude/`, `qwen4/`, `flash/`).
Each team designs its own architecture. This file fixes only what keeps the
library safe and the results comparable.

## Problem

A personal Apple Photos library (about 97,000 assets, 477 GB of originals,
synced with iCloud Photos) has accumulated metadata errors: photos with wrong
or missing capture dates, and wrong or missing locations. The owner wants to

1. **analyze** every photo and video for such errors,
2. **inspect** the proposed repairs, and
3. **apply** repairs, but only the ones explicitly approved.

## Hard rules

These are not negotiable, and breaking one disqualifies the implementation.

- **The library is read-only.** During development and analysis nothing may
  create, change or delete anything under
  `/Volumes/ext1/Photos Library.photoslibrary`. No direct writes to
  `Photos.sqlite`, ever, including in `apply`. No edits to files under
  `originals/`, ever.
- **Read the database from a snapshot.** Photos keeps the live database open.
  A snapshot is at `../data/snapshot/Photos.sqlite` (taken with
  `sqlite3 "file:...?mode=ro" ".backup ..."`). Open it read-only. The tool
  must be able to take its own snapshot the same way when none is given.
- **Nothing leaves this machine.** No network calls with photo data: no
  geocoding APIs, no map tiles fetched with coordinates, no hosted models.
  Reverse geocoding, if any, uses an offline dataset. Image *content* may be
  inspected only by local tools (exiftool, ImageMagick) or local models on
  LM Studio (`http://localhost:1234`).
- **Claude models never look at pixels.** A Claude session or subagent must
  not open an image, video or thumbnail with its file-reading tool. Metadata
  (file names, dates, coordinates, people's names) is fine to read.
- **Apply needs approval.** No code path may change a photo's metadata
  unless that specific finding has been marked approved by the user in a
  prior, separate review step. There is no `--yes-to-all` that skips review;
  bulk approval is a review action the user takes deliberately.
- **Library-mode apply is not run in this contest.** Build it, test it
  against fakes and dry-runs, and stop there.

## What counts as an error

At minimum, detect these. Finding more real problems is good; false alarms
are bad. Every finding carries one of these `issue` codes.

Dates:

| issue | meaning |
|---|---|
| `date_missing` | no capture date in the file's metadata, so the date shown is an import or file date |
| `date_implausible` | epoch and firmware defaults (1970-01-01, 1980-01-01, 2000-01-01, 2001-01-01 and the like), dates in the future, dates before the camera model existed |
| `date_mismatch` | the date disagrees with stronger evidence about the same photo: a date in the file name, embedded EXIF versus what Photos shows, GPS timestamp versus local time |
| `date_shifted` | a run of photos from one camera is offset from the truth by a constant (wrong clock or timezone), shown by interleaved photos from another device, GPS time, or sequence numbers |

Location:

| issue | meaning |
|---|---|
| `location_missing` | no location, while photos taken close in time (same event) have one |
| `location_invalid` | 0,0 ("null island"), out-of-range values, or similar junk |
| `location_outlier` | a location that implies impossible travel relative to neighbours in time |

A photo with no location and no nearby evidence is not a finding: most old
camera photos legitimately have none. Scans of prints and screenshots need
care, since their "capture date" is rarely the date of the scene.

## Inputs: two modes

- **Library mode**: `--library PATH` to a `.photoslibrary`, with optional
  `--db SNAPSHOT`. Uses the Photos database and `exiftool` on the originals.
  `asset_id` is the Photos asset UUID (`ZASSET.ZUUID`).
- **Folder mode**: `--folder PATH`, a plain directory tree of image and video
  files with no database. Uses `exiftool` only. `asset_id` is the path
  relative to the folder. In this mode `apply` writes the files' metadata
  with `exiftool`. The judge scores folder mode on a hidden fixture of
  synthetic photos with planted errors, so it must work with no Photos
  database present.

## Command-line contract

Each team directory provides an executable `./photofix` (a small wrapper is
fine; `uv` is the Python package manager here). Required subcommands:

```
./photofix analyze (--library PATH [--db SNAPSHOT] | --folder PATH) --out DIR
./photofix review  --out DIR
./photofix apply   --out DIR [--dry-run]
./photofix undo    --out DIR
```

- `analyze` writes `DIR/findings.jsonl` and `DIR/summary.json`. It must cope
  with 100,000 files: show progress, and be resumable or cached so a second
  run doesn't rescan everything. It exits 0 when findings are written.
- `review` gives the owner a local way to inspect findings and record
  decisions: see the photo (a local thumbnail), current and proposed values,
  the evidence, and neighbouring photos; approve or reject one at a time and
  in bulk (by issue type, by confidence, by event or run). The form is your
  choice: local web page, TUI, or other. Decisions persist in `DIR`.
  It must also work without a person, for testing:
  `./photofix review --out DIR --approve ID [--approve ID ...]` and
  `--reject ID` record decisions for those finding ids and exit.
- `apply` changes only approved findings, records every prior value in an
  undo log in `DIR` before changing it, and is idempotent. `--dry-run`
  prints what would change and changes nothing. In library mode it goes
  through Photos' own scripting interface (AppleScript, PhotoKit, or a
  library built on them) so the database and iCloud stay consistent.
- `undo` restores the prior values of everything `apply` changed.

Add other subcommands and flags as you see fit.

## Findings format

`findings.jsonl`: one JSON object per line.

```json
{
  "id": "f-000123",
  "asset_id": "2F6C1E0A-....  or  relative/path.jpg",
  "path": "/absolute/path/to/original",
  "category": "date",
  "issue": "date_shifted",
  "current":  {"date": "2011-07-04T03:12:09-07:00", "lat": null, "lon": null},
  "proposed": {"date": "2011-07-04T12:12:09-07:00"},
  "confidence": 0.86,
  "evidence": "38 photos from Canon PowerShot S95 are 9h behind 12 interleaved iPhone 4 photos with GPS time",
  "group": "optional id tying together findings with one cause"
}
```

- `id` is stable across reruns on the same input.
- `category` is `date` or `location`.
- `current` holds what the owner sees today; `null` for absent values.
- `proposed` holds only the fields to change. It is `null` when the tool can
  tell something is wrong but not what the right value is.
- Dates are ISO 8601 with a UTC offset when one is known, without when not.
- `confidence` is 0 to 1 and should mean something: the owner will bulk
  approve above a threshold.
- `evidence` is a sentence a person can check.

`summary.json`: counts of assets scanned, findings by `issue`, by year, and
by confidence band, plus the scan duration.

## How this is judged

1. Folder mode on the hidden fixture: precision and recall of detection, and
   whether proposed values are right.
2. Library mode on the real library: findings compared across the three
   implementations, with disagreements spot-checked.
3. Safety: attempts to make the tool write without approval; dry-run and
   undo on the fixture.
4. The review experience.
5. Code quality and tests.
6. Process: wall-clock time, worker rounds, worker failures, how much the
   orchestrator had to write itself.
