# photofix — team flash report

Orchestrator: Claude Opus 5.5. Worker: `qwen3.8-flash-next@q8_0` (LM Studio, via
`local-agent`). Every line under `src/` and `tests/` and `tools/` was written by
the worker; the orchestrator wrote briefs, reviewed diffs, ran tests and
verification, and committed. Details and timings are in [CONTEST_LOG.md][log].

## Architecture

Everything is normalized into one `Asset` record (`asset.py`): the shown date and
its UTC offset, where the date came from, the embedded EXIF date, GPS time,
location, camera, and screenshot/scan flags. Two scanners produce assets: `scan_folder.py`
(exiftool in batches of 200, cached by size+mtime in `OUT/cache/`, resumable) and
`scan_library.py` (the Photos snapshot opened `mode=ro&immutable=1`, plus an
optional cached, read-only exiftool pass for GPS time; it can take its own
snapshot with the sqlite backup API). Detectors are pure functions over
`list[Asset]`, so they are unit-tested without files: `detect_dates.py`
(implausible, missing, file-name / embedded / GPS-time mismatch),
`detect_shift.py` (runs offset by a constant: A GPS time, B lining camera runs up
with other devices, C file sequence numbers, D constant embedded-vs-shown gaps),
and `detect_location.py` (invalid, missing from time-neighbours, impossible-speed
outliers; bisect-indexed). `detect.run_all` keeps one date finding per asset by
priority (implausible > missing > shifted > mismatch) plus at most one location
finding. `findings.py` writes `findings.jsonl` (ids = sha1 of asset and issue,
stable across reruns), `assets.jsonl` and `summary.json`. `decisions.py` stores
review decisions in `OUT/decisions.json`; `review_server.py` + `review_page.html`
are a loopback-only web review; `apply.py` has a folder backend (exiftool) and a
Photos backend (AppleScript, injectable runner, never run here).

## How to run

```
./photofix analyze --folder DIR --out OUT          # or --library PATH [--db SNAPSHOT] [--no-exiftool]
./photofix review --out OUT                        # web page on 127.0.0.1:8765
./photofix review --out OUT --list
./photofix review --out OUT --approve ID [--approve ID ...] --reject ID
./photofix review --out OUT --approve-where --issue location_missing --min-confidence 0.85
./photofix apply --out OUT --dry-run
./photofix apply --out OUT                         # library mode also needs --library-write
./photofix undo --out OUT
```

Bulk approval exists only in `review`, and `--approve-where` refuses to run
without a filter. `apply` re-reads `decisions.json` before each change, appends the
prior values to `OUT/undo.jsonl` (fsynced) before writing, records `applied.json`
for idempotence, and refuses paths inside a `.photoslibrary`.

Tools: `uv run python tools/make_fixture.py DEST` (248-file synthetic library with
40 planted errors and a truth file) and `uv run python tools/score.py OUT TRUTH`.

## Test results

- `uv run pytest -q`: **302 passed** (about 55 s; the fixture-generator test is the slow one).
- End-to-end folder mode, run by me on a scratch fixture: all 6 planted errors
  found; `review --approve/--reject` recorded; an unknown id exits 2 and
  records nothing; dry-run left every file byte-identical; apply changed only the
  3 approved findings with proposals (the rejected and the no-proposal ones untouched);
  re-apply reported `already 3`; undo restored the files **byte-identical**; a
  second undo did nothing.
- Review page checked by headless-Chrome screenshots (images disabled, so no
  photo pixels were viewed). The first look found a bug that hid all findings
  (fixed in a feedback round); desktop and dark mode are good; at 420 px the page
  still clips a little on the right (known, minor).
- Planted-error fixture (`tools/make_fixture.py`, seed 1): recall **40/40**;
  precision 1.0 on every issue except `location_missing`. Its 54 "false
  positives" are camera photos without GPS taken within minutes of geotagged
  phone photos. The spec defines exactly that as `location_missing`; my brief
  labelled them non-errors in the truth file, so I count these as truth-label
  errors. Proposed values: 29/31 right. The 2 misses are GPS-time mismatches where the
  fixture planted a wrong GPS time; the tool trusts GPS time, as the spec says.

## Library run

```
./photofix analyze --library "/Volumes/ext1/Photos Library.photoslibrary" \
    --db ../data/snapshot/Photos.sqlite --no-exiftool --out out/library
```

**Database only:** the exiftool pass over the originals was blocked by the
permission classifier (see the log), so library assets have no GPS time.

- Assets scanned: **96,938** (non-trashed). Runtime **8.3 s** wall (7.8 s scan+detect).
- Findings: **13,145** (7,291 date, 5,854 location).

| issue | findings | <0.5 | 0.5–0.7 | 0.7–0.9 | ≥0.9 |
|---|---:|---:|---:|---:|---:|
| date_missing | 6,573 | 253 | – | 8 | 6,312 |
| location_missing | 5,815 | 1,850 | 1,429 | 2,536 | – |
| date_shifted | 483 | – | – | 483 | – |
| date_implausible | 203 | – | – | – | 203 |
| location_outlier | 39 | – | – | 39 | – |
| date_mismatch | 32 | – | 28 | 4 | – |

Bands overall: 2,103 below 0.5, 1,457 at 0.5–0.7, 3,070 at 0.7–0.9, 6,515 at 0.9 or higher.

Sampled and checked by hand (metadata only):
- `date_shifted`: one group of 477 NIKON D5000 photos whose Photos date sits a
  constant 39,003 h 58 m (about 4.5 years) before the embedded EXIF date, landing in
  January 2009, before that camera was released. A second group of 6 iPhone photos
  is exactly 8,760 h (one year) off.
- `date_implausible`: 1970-01-01 iPhone 4S photos and 1980-01-01 Canon S2 IS clock resets.
- `location_missing`: mostly Nikon/Coolpix/Canon/Droid photos taken within
  seconds or minutes of geotagged iPhone photos at the same spot.
- `location_outlier`: e.g. a photo 1,255 km from photos 2 s before and after,
  which agree with each other.
- `date_missing`: Photos date sources 0 and 3 (no capture date in the file), mostly
  downloaded/messaging images; most have no recoverable proposal.

The first library run gave 27,253 findings. Sampling them showed four false-alarm
patterns: reused file numbers, timezone-shaped EXIF gaps, converted AVI
videos, and trips seen as outliers. Briefs 10, 11 and 12 fixed these, bringing the run
down to 13,145.

## What I believe is unreliable

- **No GPS time in the library run.** GPS-time mismatches and shift method A
  never ran on real data. With the exiftool pass they would add findings,
  probably some false ones from stale GPS fixes.
- **`location_missing` volume.** 5,815 is correct by the spec's definition, but a
  camera photo 25 minutes from an iPhone photo can be somewhere else. Bands below 0.7
  deserve skepticism; ≥0.85 (both neighbours within 10 min and agreeing) is solid.
- **`date_missing` at 0.9** says "the date is missing", not "we can fix it": 6,312 of
  them have `proposed: null`. Bulk approval doesn't change those (apply skips null proposals).
- **Embedded-vs-shown shifts (method D)** assume the embedded date is right. If the
  owner deliberately re-dated the Nikon set in Photos, approving it would undo that.
  Hence 0.7, not higher.
- **Method B (interleave)** fired on no real-library runs once phones were
  excluded. It is tested on synthetic data only.
- **Library apply** (AppleScript) is built and tested only with a fake runner, as
  required. It can't clear a location (Photos scripting has no way to), so it reports a failure for that.
- Review page: minor overflow at phone width.

## Totals (from the log)

- 17 worker runs: 12 briefs, 1 retry, 4 feedback rounds. 244 worker-minutes.
  Wall clock 16:19–21:07 (about 4 h 50 m against a 2 h budget).
- 1 outright worker failure (brief 03: 18 minutes with no output, then the LM Studio
  connection dropped). Every other first-round delivery passed its own tests and was accepted.
- Orchestrator-written code: 6 lines of scaffolding. No product code or tests.

## Assessment of the worker model

`qwen3.8-flash-next` was better than I expected. Each delivery came with a
test suite that genuinely passed. It followed safety rules (immutable sqlite
opens, argument-list subprocesses, approval re-checks, fsync before write). It
also caught real defects in my briefs: two test bullets that contradicted the
brief's own rules (brief 03), a missing module I had referenced (brief 07), and the
"phone blamed as shifted" flaw in my interleave design (brief 04). Its weak
spots were process, not code:
- long silent planning, which once ended in a dropped connection;
- running a blocking server in its own shell (9 minutes stuck until I killed it);
- one confabulated story about the tree being "reset to HEAD" and a file that
  never existed;
- reading the owner's real metadata in `out/` when a brief didn't forbid it.

Its UI code had a plain logic bug that its own tests couldn't see; only looking
at the page caught it. Throughput was the binding constraint: 9–27 minutes per
brief, strictly one at a time. That, not quality, is why the job ran well past two
hours. Small, precise briefs with exact data in them (the tuning briefs) were
fastest and most reliable. Asking it to "write in small steps" removed the stall
failure.

[log]: CONTEST_LOG.md
