# Brief 03 (retry): work in small steps

A previous attempt at this task spent 18 minutes planning and then lost its
connection before writing anything. This time, work incrementally and keep
each file write short (under ~150 lines per write; use further edits to add more):

1. Create `src/photofix/detect_shift.py` with the helpers and **method A only**,
   plus `check_shifts`. Write `tests/test_detect_shift.py` with the method A tests.
   Run `uv run pytest -q`.
2. Add **method C** to the same file with edits, and its tests. Run the tests.
3. Change `detect.py` for the priority rule, and its tests. Run the tests.

Don't plan everything up front; start writing step 1 right away.

The full task description follows.

# Brief 03: date_shifted (GPS-time runs and sequence numbers) and finding priority

Python project managed by `uv`, package in `src/photofix/`. Read `SPEC.md`
("What counts as an error", "Findings format") and the existing
`asset.py`, `findings.py`, `timeutil.py`, `detect_dates.py`, `detect.py`.
Standard library only; don't install packages or edit `pyproject.toml`.

SAFETY: never create, change or delete anything under
`/Volumes/ext1/Photos Library.photoslibrary`; don't touch it. Never open image
files with a file-reading tool.

`date_shifted` means: a *run* of photos from one camera is offset from the truth
by one constant amount (wrong clock or timezone). Unlike `date_mismatch`, it is
reported for every photo in the run, all with the same `group` id and the same
shift, so the owner can approve the run in one go.

## Definitions (put helpers in `src/photofix/detect_shift.py`)

- **device key**: `f"{make or ''} {model or ''}".strip()` or `"unknown"`.
- **eligible**: `date` set, `date_source` not in ("file", "none"), not
  `is_screenshot`, not `is_scan`.
- **runs**: for one device, its eligible assets sorted by `date`, split wherever
  two consecutive dates are more than 3 hours apart. A run is a list of assets.
- **group id**: `"shift-" + sha1(device + "|" + first asset_id of the run + "|" + str(shift_seconds)).hexdigest()[:8]`.
- **proposed date** for each asset in a shifted run: `date - shift` (shift is
  how far the camera is ahead of the truth, in seconds), formatted like
  `detect_dates` does (with `±HH:MM` suffix when `tz_offset` is known — reuse its helper).

## Method A: GPS time

For each run, for its assets that have `gps_utc` (skip videos):
`delta = date - (gps_utc + tz_offset)` when `tz_offset` is known. When it is
not known, `raw = date - gps_utc`; take delta = raw minus the nearest multiple
of 15 minutes within ±14 h (that part is a timezone, not an error), and if
|raw| > 14h + 5min use delta = raw - sign(raw)*14h. If at least 3 assets
have |delta| > 300 s and all their deltas are within 120 s of their median,
the run is shifted by `shift = median` (rounded to whole seconds).
Confidence 0.85 (0.9 if 10 or more such assets). Evidence:
`"12 of 14 photos from Canon PowerShot S95 in this run have GPS time 9h00m behind the clock; shifted by -9h00m"`
(say how many had GPS and format the shift as ±Hh MMm). Every asset of the run gets
the finding, including ones without GPS.

## Method C: file sequence numbers

`seq_number(filename) -> int | None`: the trailing run of 3+ digits in the stem
(`IMG_1234.JPG` -> 1234, `DSC01234.JPG` -> 1234, `P1010001.JPG` -> 1010001);
None for names that `timeutil.filename_date` recognizes and for names without such digits.

For each device, take its eligible assets that have a sequence number, sorted by
sequence number. Split into **chains** wherever consecutive numbers differ by
more than 20. Within a chain, walk in order and find **blocks**: maximal
stretches of consecutive assets whose dates are each within 3 h of the
previous one in the stretch. If a chain has a block B with an earlier block P
and a later block N (by sequence) such that:
- B's dates are *not* between P's last date and N's first date
  (B.first < P.last - 600 s, or B.last > N.first + 600 s),
- P.last <= N.first (the neighbours are consistent with each other) and
  N.first - P.last <= 2 days,
- B is shorter than P + N together,

then B is shifted. Find the shift s, a multiple of 1 hour with |s| <= 14 h, or a
multiple of 24 h with |s| <= 366 days, such that all of B's `date - s` lie within
[P.last, N.first]; take the smallest |s| that works. If one exists, propose it,
confidence 0.75. If none exists, still report the run with `proposed: null` and
confidence 0.6. Evidence: `"photos IMG_0051-IMG_0060 are numbered between IMG_0050 (2011-07-04T12:00:00) and IMG_0061 (2011-07-04T13:00:00) but dated 2011-07-04T01:00:00-01:30:00"`.
A block at the very start or end of a chain (no P or no N) is never flagged.

## API

`check_shifts(assets: list[Asset]) -> list[Finding]` runs method A on all runs,
then method C; an asset gets at most one `date_shifted` finding (A wins).

## Priority across date detectors (`detect.py`)

Change `run_all(assets)` so that it collects date findings from
`check_dates` and `check_shifts`, and keeps at most ONE date finding per asset,
by priority: `date_implausible` > `date_missing` > `date_shifted` > `date_mismatch`.
Keep the order of the output deterministic (sort by id).

## Tests: `tests/test_detect_shift.py`

Construct `Asset`s directly (no files). Cover:
- method A: a run of 5 Canon photos, 4 with GPS, all 9 h ahead of GPS time with
  tz known -> 5 `date_shifted` findings, same group, proposed = date - 9h;
  a second case with tz unknown where date - gps_utc = 7h20m for 3 photos -> shift 20m
  (the 7h is treated as timezone);
- method A negative: deltas scattered (not within 120 s) -> nothing; only 2 GPS photos -> nothing;
- method C: IMG_0001..IMG_0010 hourly from 10:00, IMG_0011..IMG_0013 dated 9 h earlier
  than they should be, IMG_0014..IMG_0020 continuing -> 3 findings proposing +9h;
- method C negatives: monotonic dates -> nothing; a sequence gap > 20 splits chains;
  shifted block at the end of a chain -> nothing;
- priority: an asset with both a mismatch and a shift finding keeps only the shift;
  `date_implausible` beats `date_shifted`.

## Done when

`uv run pytest -q` passes (all tests, old and new). Report what you built and the
final test summary line.

## Don'ts

- Don't change `Asset` fields or the findings format.
- Don't add location checks or interleaving with other devices (later briefs).
- Don't install packages; don't write outside this repo and temp dirs.
