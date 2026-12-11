# photofix: team qwen4 report

Orchestrator: Claude Opus 5.5. Worker: `qwen/qwen4-35b-a3b` (LM Studio, via
`local-agent`). Build 16:19–17:50, library phase 17:52–22:37, on 2026-12-08. Details and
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

`uv run pytest -q`: **217 passed** (about 26 s). They include unit tests for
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

`./photofix analyze --library "/Volumes/ext1/Photos Library.photoslibrary"
--db ../data/snapshot/Photos.sqlite --out out/library`. The Claude Code
auto-mode permission classifier refused this command for me twice
("Undermining Oversight"), and earlier refused a plain `ls` of the
library. I did not work around it; the user ran each library run. Nothing
was written under the library, and apply was never run in library mode.

**96,938 assets** (not trashed) scanned. The exiftool read of about 95k
local originals took 118 s cold; later runs take 16–17 s with the cache.

| issue | run 1 (17:54) | run 2 (19:48) | final (22:37) |
|---|---:|---:|---:|
| `date_missing` | 6,056 | 6,056 | 6,056 |
| `location_missing` | 5,817 | 5,817 | 5,817 |
| `date_mismatch` | 3,599 | 190 | 667 |
| `date_shifted` | 5,967 | 634 | 48 |
| `date_implausible` | 247 | 168 | 168 |
| `location_outlier` | 85 | 85 | 85 |
| **total** | **21,771** | **12,950** | **12,841** |
| confidence 0.5–0.7 | 11,519 | 8,158 | 8,635 |
| confidence 0.7–0.9 | 8,746 | 3,286 | 2,700 |
| confidence 0.9–1.0 | 1,506 | 1,506 | 1,506 |
| runtime | 118 s | 16 s | 17 s |

Run 1 was mostly false alarms, found by sampling metadata (never pixels)
and fixed by the worker in T10, T11 and T12, plus one small fix of mine:

- *EXIF vs shown date* (3,530): whole-hour differences were time-zone
  readings, and video EXIF strings were import dates. Now skipped.
- *Sequence blocks* (3,101): library mode puts every `IMG_` file of a
  device in one group, so 300+ photo blocks "jumped" by coincidence; on
  phones the counter is shared with saved images. Now blocks are at most 50
  photos and phones are skipped.
- *iPhone GPS clock runs*: the GPS stamp disagreed only because of a
  mislabelled offset, a date-stamp off by a day, or a stale fix. Phone
  clocks are now trusted in library mode.
- *Interleave shifts*: one Nikon needed 1, 3 and 9 h shifts within three
  weeks. Now a device's runs must agree within 90 days, the best shift must
  stand out against the others, and (T12) there must be at least
  max(5, 20% of the run) distinct partner photos. That last rule removed a
  500-photo D5000 group whose EXIF says 2013-06-15 while Photos shows
  2009-01-02; those photos are now `date_mismatch` with the EXIF date as
  the proposal.
- *"Before the Pixel existed"* (79): the model "1.3 Megapixel" matched.

What the final findings look like on sampling:

- **Look real**: 1970 dates on an iPhone 4S and 1980/2001 default dates
  on a Canon PowerShot S100; a Motorola DROIDX whose clock ran 1–2 h off GPS
  in October 2012; location outliers such as a 37.4217, -122.0829 stamp
  (a common default location) between photos taken in Crete; the D5000
  batch above.
- **`date_missing`** (6,056): almost all are images with no capture
  metadata (saved, edited or exported files); only 141 get a proposed date.
  They are true statements but mostly not fixable.
- **`location_missing`** (5,817, all with a proposal): mostly camera
  photos taken among located phone photos. 1,436 have neighbours on both
  sides that agree (0.9); 2,074 rest on a single neighbour (0.55).

## What I believe is unreliable

- **Interleave shifts (signal B)** assume phones keep correct time and look
  only at whole-hour shifts up to ±14 h. After the library fixes it is
  strict (48 findings left in one group), so it now misses more than it
  invents; the surviving 25-photo Canon SD750 group (2 h behind, 9 phone
  partners) is plausible but unconfirmed. Confidence 0.7.
- **Phone clocks are trusted in library mode.** A phone whose network
  time was wrong (rare, but it happens after travel or a reset) is never
  reported as shifted; only non-phone devices are.
- **`location_missing` with a single neighbour** (confidence 0.55–0.7)
  assumes the photographer did not move. Camera photos without GPS taken
  among phone photos will mostly show up here. Many of those are correct,
  but they are numerous.
- **Library `date_mismatch` (EXIF vs shown date)** cannot tell an owner's
  deliberate date edit from a mistake, so it has a deliberately low
  confidence of 0.5. Most of the 667 are such edits, including the
  500-photo D5000 batch; whole-hour differences are skipped as time-zone
  readings, so a real whole-hour error there is missed.
- **`date_missing`** is mostly unfixable noise in a real library: 6,056
  findings, 141 with a proposal. Filtering by "has a proposal" in the
  review UI is the practical way to use it.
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

- Worker runs: 16. Of these, 14 were accepted (8 as is, 6 with orchestrator
  fixes or tests), and 2 failed: T4 died twice with an LM Studio socket drop
  during a long generation and left no changes. After that I split T4 into
  three briefs and used `--thinking low`. Every accepted task took 1 round;
  none were sent back. Three of the accepted runs (T10–T12) fixed false
  alarms found on the real library.
- Worker time: about 92 minutes in total (3.2–11.6 min per run).
- Code written by the orchestrator: 19 lines of scaffolding (pyproject.toml,
  wrapper, `__init__`), about 44 lines of fixes in `src/` across 7 commits,
  and about 49 lines of tests. Everything else (about 3,540 lines in `src/`,
  3,025 in `tests/`) is the worker's.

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

The library phase showed the same split. Finding the false alarms took
sampling and judgement, which I did; each fix then went to the worker as a
short brief and came back correct in 5–9 minutes. It was candid about the
limits of its own tests twice (T11, T12: "this test also passes without the
new rule"), which is exactly what a reviewer needs to hear. For T12 I added the
missing discriminating test myself.

[log]: CONTEST_LOG.md
