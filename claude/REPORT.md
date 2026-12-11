# photofix: team `claude` report

Orchestrator: Claude Opus 5.5. Workers: Claude Sonnet (14 tasks) and Claude
Haiku (3 tasks). Wall clock 16:19 → 16:47 PST, about 28 minutes. Process
detail is in [CONTEST_LOG.md][log]; the worker briefs are in [briefs/][briefs].

## Architecture

`photofix` is a stdlib-only Python 3.12 package (`src/photofix/`, run through
`uv`) built around one data contract, `model.Asset`. There are two scanners:
- **Folder mode** (`scan_folder.py` + `exiftool.py`) runs batched
  `exiftool -json -n -G0` with a sqlite tag cache keyed by path, size and
  mtime, so a rerun only reads changed files.
- **Library mode** (`scan_library.py`) reads a `Photos.sqlite` snapshot
  read-only (`mode=ro&immutable=1`, since the snapshot is in WAL mode). It
  can take its own snapshot through the sqlite backup API.

Both scanners produce a list of `Asset`s. Three independent detector modules
each take that list and return `Finding`s:
- `detect/dates.py`: missing, implausible and mismatch;
- `detect/shifted.py`: interleave with a reference device, GPS-time runs, and
  file-sequence runs;
- `detect/location.py`: invalid, missing and outlier.

`analyze.py` runs the detectors and dedupes to at most one date finding and
one location finding per asset. It writes `findings.jsonl`, `assets.jsonl`
and `summary.json`. Finding ids are sha1 of the asset id and issue, so they
are stable across reruns.

`review.py` runs a local web UI (stdlib `http.server`, 127.0.0.1 only, no
network assets) and also has a CLI mode. Decisions go to `decisions.json`.
Each decision stores a fingerprint of the proposal the owner saw, so a later
`analyze` that changes a proposal cannot be applied on the strength of an old
approval.

`apply.py` applies approved findings through one of two backends:
- **Folder backend:** exiftool.
- **Library backend:** AppleScript through Photos, with an injectable runner.
  It was never run in this contest.

Before each write, `apply` fsyncs an undo log. It is idempotent, and `undo`
replays the log in reverse.

## How to run

```
./photofix analyze --folder PATH --out DIR            # or:
./photofix analyze --library LIB.photoslibrary [--db SNAPSHOT] --out DIR
./photofix review  --out DIR                          # web UI on http://127.0.0.1:8765
./photofix review  --out DIR --approve ID [--approve ID ...] [--reject ID ...]
./photofix apply   --out DIR --dry-run                # prints WOULD CHANGE lines, touches nothing
./photofix apply   --out DIR                          # approved + fingerprint-matching findings only
./photofix undo    --out DIR
```

Other options:
- `analyze --no-cache` forces a rescan.
- `review` takes `--port` and `--no-browser`.

In the UI you can:
- filter by issue, category, confidence, decision, group or text;
- move with j/k and decide with a/r;
- see a detail panel with the current → proposed values, the evidence, a
  thumbnail and a strip of neighbouring photos;
- approve or reject everything matching the filter, or a whole group
  (event/run), after a confirm dialog showing the count.

Thumbnails are made with ImageMagick into `DIR/thumbs/`.

## Tests

`uv run pytest -q` gives **340 passed** (about 23 s; three consecutive runs
all green). The suite covers each module with unit tests, plus:
- exiftool-backed integration tests for the scanner and for apply/undo;
- an HTTP test of the review server;
- a real-snapshot scan test;
- an end-to-end test that builds the synthetic fixture
  ([tests/make_fixture.py][fixture]: 137 files, 54 planted errors) and runs
  the CLI.

On that fixture:
- **Detection:** precision **1.00**, recall **0.98** (53 of 54).
- **The one miss:** a GPS-less camera photo whose only nearby evidence is on
  one side.
- **Proposed values:** all match the plants within 60 s or 0.01°, with one
  exception. For two firmware-default Nikon dates the truth says "unknown";
  we propose a time interpolated from the neighbouring file numbers.

I also verified the whole flow by hand on a fresh fixture (`analyze`,
`review`, `apply --dry-run`, `apply`, `apply` again, `undo`, `undo` again):
- Dry-run left every file hash and the OUT listing identical.
- Apply changed exactly the approved fields.
- The second apply changed nothing.
- Undo restored an identical exiftool dump of every touched file.

## Library run

```
./photofix analyze --library "/Volumes/ext1/Photos Library.photoslibrary" \
    --db ../data/snapshot/Photos.sqlite --out out/library
```

The run took 3.2 s in total (1.2 s scan, 1.6 s detection; first, cold run
6.9 s). It scanned **96,938 assets** (91,610 photos, 5,328 videos) and
produced **11,664 findings**, with no detector errors. Library mode reads only
the snapshot. It builds originals' paths but never opens them, so the library
volume was not touched.

| issue | count | conf <0.5 | 0.5–0.7 | 0.7–0.85 | ≥0.85 | with a proposed fix |
|---|---|---|---|---|---|---|
| date_missing | 6,310 | 0 | 1 | 6,300 | 9 | 10 |
| date_mismatch | 2,021 | 2,020 | 0 | 1 | 0 | 1 |
| date_implausible | 166 | 0 | 99 | 0 | 67 | 99 |
| date_shifted | 34 | 0 | 34 | 0 | 0 | 34 |
| location_missing | 3,127 | 0 | 1,684 | 483 | 960 | 3,127 |
| location_outlier | 6 | 0 | 0 | 4 | 2 | 6 |
| location_invalid | 0 | | | | | |

Earlier versions of the detectors produced 7,771 `date_shifted`, 3,908
`date_implausible` and 43 `location_outlier` findings. Sampling them showed
these were mostly false, and the detectors were tuned in rounds 2–4 (see the
log).

## What I believe is unreliable

- **`date_shifted`, Method A (interleave with a phone):** it is silent on this
  library. After the coincidence fixes it demands strong statistics: one-to-one
  matching, a Bonferroni-corrected chance test, and either a whole/half-hour
  offset or the same offset in two sessions. It finds the planted fixture
  case, but real wrong-clock cameras in this library with arbitrary offsets
  will mostly be missed.
- **`date_shifted`, Method C:** the 34 file-sequence findings (7 groups, conf
  0.5) may be two bodies of the same model with overlapping numbering rather
  than clock errors. Review them by group.
- **`date_mismatch` (2,020 at conf 0.35, no proposal):** Photos shows a date
  more than a day away from the file's embedded date. In this library that is
  usually the owner's own correction in Photos, so we deliberately propose
  nothing. These are for inspection only, not bulk approval.
- **`date_missing` (6,300 at 0.7, no proposal):** these are real by the
  spec's definition: no embedded capture date. But most are downloaded or
  received images (UUID names) where the import date may be the best
  available. Only 10 have a recoverable date (filename or GPS).
- **`location_missing`:**
  - The 1,684 findings in the 0.5–0.7 band include cameras that never record
    GPS. Their location is inferred from another device's photos minutes away.
    That is usually right for one event, but not guaranteed: two people with
    separate cameras.
  - Some neighbours sit at a repeated "home" coordinate, which propagates.
- **`location_outlier` (6):** several are photos stamped with the home
  location in the middle of a trip. Whether P or the neighbours are wrong
  cannot be proven from metadata alone.
- **Time handling:** where offsets are unknown, comparisons use naive local
  time. Mixed-timezone trips without offsets can still mislead the neighbour
  logic.
- **Library-mode apply** (AppleScript via Photos) is tested only against a
  fake runner. The AppleScript read format and the `missing value` location
  are unverified against real Photos.
- **Embedded GPS timestamps:** library mode does not read EXIF from originals.
  My session was not allowed to read the library volume, even read-only. So
  GPS-timestamp checks (date_mismatch (b), shifted Method B) never run there.

## Totals from the log

- **Worker tasks:** 17. These were 9 initial briefs (B1–B9) and 8 follow-up
  rounds (T1, T1b, T1c, T2, T3, T3b, T3c, B2b).
  - **By model:** Sonnet 14, Haiku 3.
  - **Rounds:** every initial brief was accepted on round 1. The detectors
    needed 2–4 rounds of real-data tuning.
  - **Discarded work:** none.
- **Worker time:** about 51 worker-minutes, mostly in parallel; the first 8
  ran simultaneously.
- **Code I wrote myself:** 179 lines of contract and skeleton up front, plus
  3 lines of fixes.
  - **Contract and skeleton:** `model.py` 116, `decisions.py` 40,
    `pyproject.toml` 23. `decisions.py` was later extended by a worker.
  - **Fixes:** 1 token in the review UI, 2 lines in the dates evidence and its
    test.
- **Worker failures:**
  - T1 (shifted tuning) silently regressed the planted fixture case to 0/15.
    The e2e test caught it and T1b fixed the root cause, a tie-break.
  - B6 shipped a UI it had never rendered. It had one stray-"null" bug, which
    I fixed.
  - The first-round detectors (B3, B4, B5) were tuned only on my briefs'
    synthetic cases and produced heavy false positives on real data. That is
    partly a gap in my briefs, which had no real-data check.
- **Process change I'd keep:** sending tuning rounds back to the *same*
  worker by resuming it. Each one arrived with full context and finished in
  2–4 minutes.

## Assessment of the worker models

**Sonnet** was reliably good on well-specified briefs:
- It wrote correct, well-tested code on the first round every time.
- It documented every place it departed from the brief, and its reasons were
  usually sound. For example, B5 dropped a guard I'd specified because it was
  provably redundant.
- Several times it found root causes I hadn't: "Megapixel" matching "Pixel";
  the Paris outlier poisoning the neighbour spread; a periodic-burst tie-break;
  the time-of-day in evidence text making a test flaky.
- It added unrequested but valuable hardening: Host-header checks, an
  injection-safe AppleScript id, server-side bulk with an expected count.
- **Weakness:** it optimises to the brief's test cases. Without real data it
  won't notice when a statistically plausible method fires on coincidences,
  and one tuning round broke the planted case while its own unit tests stayed
  green.

**Haiku** did the three mechanical tasks (fixture builder, library scanner,
fixture truth update) quickly and correctly. It resolved two contradictions
in my brief sensibly and said so.

Neither model ever needed a second attempt at the same task. The quality
ceiling was set by the briefs and by testing against real data, not by the
workers' coding.

[log]: CONTEST_LOG.md
[briefs]: briefs/
[fixture]: tests/make_fixture.py
