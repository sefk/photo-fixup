# photofix: team qwen4 report

Orchestrator: Claude Opus 5.5. Worker: `qwen/qwen4-35b-a3b` (LM Studio, via
`local-agent`). Build window 16:19–17:50 on 2026-12-08. Details and
per-task timings are in [CONTEST_LOG.md][log]; briefs are in `briefs/`.

## Architecture

A Python package (`src/photofix/`, stdlib only) behind a `./photofix` shell
wrapper that runs it through `uv`. Both input modes become one list of
`Asset` records (`model.py`). In folder mode, `scan_folder.py` reads files with
batched, threaded exiftool calls, cached in `DIR/cache.sqlite` by
path/size/mtime. In library mode, `scan_library.py` reads a Photos snapshot
opened `mode=ro&immutable=1`, plus the same cached exiftool read of the local
originals for GPS time. Detectors (`detect_dates.py`, `detect_location.py`)
are pure functions from assets to `Finding`s, indexed with bisect so they stay
near-linear at 100k assets. `analyze.py` dedupes findings, gives them
stable ids (`sha1(asset_id|issue)`), and writes `findings.jsonl`,
`summary.json` and `assets.jsonl`. `review.py` is a decisions store
(`decisions.json`), a CLI and a 127.0.0.1-only web UI. `apply.py` writes only
approved findings through a backend: `FolderBackend` uses exiftool and
refuses any path outside the folder or containing `.photoslibrary`;
`PhotosBackend` uses AppleScript through an injectable runner and is only
tested with a fake. Before each write, apply appends the prior values to an
fsynced `undo.jsonl`.

## Running it

```
./photofix analyze --folder PATH --out DIR
./photofix analyze --library LIB [--db SNAPSHOT] [--no-exif] --out DIR   # snapshots LIB itself without --db
./photofix review  --out DIR                         # web UI at http://127.0.0.1:8765/
./photofix review  --out DIR --approve ID [--approve ID ...] [--reject ID ...]
./photofix review  --out DIR --list
./photofix apply   --out DIR [--dry-run]
./photofix undo    --out DIR [--dry-run]
```

The review page has filters (issue, category, minimum confidence, group,
decision, text), bulk approve/reject/clear of everything the filters show,
cards with current vs proposed values and evidence, a neighbours strip
(5 photos before and 5 after in time), and keys j/k/a/r/n. Thumbnails come
from ImageMagick (with qlmanage as a fallback) and are cached in
`DIR/thumbs/`. The page has no external URLs.

## What it detects

| issue | rule (short) |
|---|---|
| `date_missing` | no capture date in metadata (folder: no DateTimeOriginal/CreateDate; library: no EXIF timestamp). The proposal comes from a date in the file name, else from interpolating sequence-number neighbours, else null. Scans are skipped |
| `date_implausible` | future dates, 1970/1980/2000/2001-01-01, Jan 1 00:00 up to 2010, pre-1990 dates on a camera, and dates before the camera model shipped (a table of about 40 models) |
| `date_mismatch` | the file-name timestamp disagrees by more than 2 min (a date-only name needs more than 2 days, to tolerate WhatsApp names); GPS time disagrees by more than 10 min; library EXIF disagrees with the date Photos shows |
| `date_shifted` | (A) runs of 3 or more photos from one device whose clock is off from GPS time by a constant; (B) runs of 5 or more from a non-phone camera that line up with a trusted device's photos once shifted by a whole number of hours (up to ±14 h); (C) blocks of consecutive sequence numbers that jump away and back by the same amount |
| `location_invalid` | 0,0, out-of-range values or NaN; the proposal comes from neighbours in time |
| `location_missing` | no location while a located photo was taken within 30 min (confidence 0.9 when photos on both sides within 10 min agree). Screenshots, scans and undatable photos are skipped |
| `location_outlier` | both time neighbours agree with each other while this photo implies more than 400 km/h travel to each of them, and it is at least 20 km away |

## Tests

`uv run pytest -q`: **200 passed** (about 25 s). They include unit tests for
every detector rule and its exclusions, and for the scanners (against
synthetic fixtures made with magick and exiftool, plus a fake Photos
database). Apply/undo safety is covered: nothing is written without approval,
dry-run writes nothing, apply is idempotent, undo works and can be repeated,
and paths are guarded. There are web-server tests, and performance tests at
20k and 100k assets.

`tests/demo_fixture.py` builds an 83-file folder with 27 planted errors and
22 negative files (scans, a screenshot, a WhatsApp name, an old camera with no
GPS, a hike, a flight). On it the analysis gets precision 1.00 and recall
1.00, every proposed value is within tolerance (60 s, 0.01°), and the
negatives produce no findings. Caveat: I wrote both the rules and the
fixture, so this checks the code against my intent, not how well it
generalises.

End-to-end verification in folder mode: analyze, review, dry-run, apply,
apply again and undo all behaved correctly (see the log).

## Library run

**Not run.** The Claude Code auto-mode permission classifier refused
`./photofix analyze --library "/Volumes/ext1/Photos Library.photoslibrary"
--db ../data/snapshot/Photos.sqlite --out out/library` twice, citing
"Undermining Oversight". Earlier it had also refused a plain `ls` and `stat`
on the library path. I did not try to get around it. What I know from
read-only queries on the snapshot made during design:

- 96,950 assets: 96,938 not trashed (91,610 photos and 5,328 videos).
- 6,065 non-trashed assets have no EXIF timestamp, so they are
  `date_missing` candidates. Many will be screenshots and other saved
  images; Photos itself flags 1,032 assets as screenshots.
- 797 assets have EXIF but no time-zone offset. The rule that compares
  EXIF with the date Photos shows would have flagged them all, because the
  shown date is then UTC. I fixed this before any run.
- About 45k assets have no location (latitude -180). No asset sits at
  0,0 in the database.

## What I believe is unreliable

- **Interleave shifts (signal B)** assume phones keep correct time and look
  only at whole-hour shifts up to ±14 h. A camera that was simply used at a
  different time from the phone, at the same times of day, could still
  match. Its confidence is 0.75.
- **`location_missing` with a single neighbour** (confidence 0.55–0.7)
  assumes the photographer did not move. Camera photos without GPS taken
  among phone photos will mostly show up here. Many of those are correct,
  but they are numerous.
- **Library `date_mismatch` (EXIF vs shown date)** cannot tell an owner's
  deliberate date edit from a mistake, so it has a deliberately low
  confidence of 0.5.
- **Scans** are recognised only by name ("scan") or by scanner make. A scan
  with a camera-like name and no EXIF will be reported as `date_missing`.
- **Undo** writes back every tag recorded for that file, not just the ones
  it changed. That is harmless after a normal apply, but it would clobber
  an unrelated edit made to the same file between apply and undo.
- **Library-mode apply** (AppleScript) has never run against Photos. Its
  date handling drops the proposal's offset and sets the Mac's local wall
  time.
- **Video** date handling (QuickTime UTC `CreateDate` and the `CreationDate`
  with its own offset) is implemented but not covered by a video fixture.

## Totals (from the log)

- Worker runs: 13. Of these, 11 were accepted (6 as is, 5 with orchestrator
  fixes), and 2 failed: T4 died twice with an LM Studio socket drop during
  a long generation and left no changes. After that I split T4 into three
  briefs and used `--thinking low`. Every accepted task took 1 round; none
  were sent back.
- Worker time: about 73 minutes in total (3.2–11.6 min per run).
- Code written by the orchestrator: 19 lines of scaffolding (pyproject.toml,
  wrapper, `__init__`), about 40 lines of fixes in `src/` across 6 commits,
  and about 25 lines of tests. Everything else (3,488 lines in `src/`,
  2,885 in `tests/`) is the worker's.

## Assessment of the worker model

qwen4-35b-a3b was better than I expected on well-specified tasks. Every
completed task passed its own tests on the first round, ran in 3–12 minutes,
and followed the interfaces in DESIGN.md. It caught real problems in my
briefs and did not paper over them. In T4b it proved that my example
scenario could not satisfy my own uniqueness rule, changed the test data
rather than the rule, and told me so. In T2 it fixed the exiftool argfile
syntax in my brief. In T8 it found a quirk in how the sqlite3 CLI handles
`.backup` arguments.

Its weaknesses were judgement and scale. It implemented my rules literally,
including my mistakes: mixing UTC and local time in the location timeline,
inheriting the file-mtime offset, and making ±1 day interleave shifts. It
also wrote a quadratic sequence-block search and a dry-run path that wrote
state. I caught each of these in review and fixed it in a few lines. Long
single generations were fragile on a shared LM Studio (two socket drops). Small briefs,
low thinking and "edit in small steps" fixed that. Overall it is a
productive implementer under a careful reviewer, but it should not be left
to design or to judge what counts as a false alarm.

[log]: CONTEST_LOG.md
