# Brief 04: date_shifted by interleaving with another device

**How to work:** start writing code within your first few steps; don't plan the whole task up front. Keep each file write short (under ~150 lines; add more with further edits) and run `uv run pytest -q` after each piece.

Python project managed by `uv`, package in `src/photofix/`. Read `SPEC.md`
("What counts as an error") and the existing `asset.py`, `findings.py`,
`timeutil.py`, `detect_dates.py`, `detect_shift.py`, `detect.py`. Standard
library only; don't install packages or edit `pyproject.toml`.

SAFETY: never create, change or delete anything under
`/Volumes/ext1/Photos Library.photoslibrary`; don't touch it. Never open image
files with a file-reading tool.

## The situation

A family takes a Canon camera (no GPS) and an iPhone (GPS, timezone known) on a
trip. The Canon's clock is still on home time, 9 hours off. At each event both
devices took photos within minutes of each other, but in the library the Canon
photos sit 9 hours away from the iPhone photos. We detect this by finding the one
constant shift that makes the Canon run line up with the reference photos.

## Method B, added to `src/photofix/detect_shift.py`

Use the existing helpers there (device key, eligible, runs, group id, proposed
date formatting).

- **reference assets** for a device D: eligible assets of *other* devices that
  have `gps_utc` or a known `tz_offset`, excluding assets already found shifted by
  method A or C. Keep them sorted by date, as a list of datetimes for `bisect`.
- For each run R of device D (D itself has no `tz_offset` on these assets — skip
  runs where most assets have `tz_offset` known or have `gps_utc`) with at least
  3 assets, and not already shifted by method A or C:
  - Take the reference datetimes in [R.first - 15h, R.last + 15h]. Need at least 3.
  - `score(s)` for a shift s in seconds: the fraction of R's assets whose
    `date - s` is within 15 minutes of some reference datetime (use bisect).
  - Evaluate s from -14h to +14h in steps of 15 minutes. Let s* be the best score
    (ties: smallest |s|), and s2 the best score among shifts more than 1 hour from s*.
  - Fire when: |s*| >= 30 min, score(s*) >= 0.6, score(0) <= 0.3,
    and score(s*) - score(s2) >= 0.2.
  - Confidence: min(0.85, 0.5 + 0.4 * (score(s*) - score(0))), rounded to 2 places.
  - Evidence: `"8 of 10 photos from Canon PowerShot S95 line up with 12 photos from iPhone 4 when moved -9h00m; 0 line up as dated"`
    (name the reference device that contributed the most matches).
  - All assets in R get a `date_shifted` finding with proposed `date - s*` and the
    run's group id.

Hook it into `check_shifts` after methods A and C, so the API stays the same and an
asset still gets at most one `date_shifted` finding.

Performance: 100,000 assets must finish in well under a minute. Use bisect on the
sorted reference list; don't loop over all references per photo.

## Tests: add to `tests/test_detect_shift.py`

Construct `Asset`s directly. Cover:
- the trip above: 10 Canon photos (no tz, no GPS) dated 9 h ahead, 12 iPhone photos
  (tz known, gps_utc set) over the same real 2 hours -> 10 findings, proposed date =
  date - 9h, one group;
- a 1-hour shift where the runs partly overlap as dated (Canon dated 1 h ahead) -> detected with shift 1h;
- negative: the Canon and iPhone photos genuinely interleave as dated -> nothing;
- negative: Canon photos in the morning, iPhone photos in the evening with no shift
  that lines up most of them -> nothing;
- negative: only 2 reference photos -> nothing;
- a run already shifted by method A is not reported twice.

## Done when

`uv run pytest -q` passes (all tests, old and new). Report what you built and the
final test summary line.

## Don'ts

- Don't change `Asset` fields, the findings format, or the behaviour of methods A and C
  (their tests must still pass unchanged).
- Don't install packages; don't write outside this repo and temp dirs.
