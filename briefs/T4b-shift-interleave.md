# Task T4: `date_shifted` detector

## Goal

Implement `find_shifted(candidates, all_assets, now)` in
`src/photofix/detect_dates.py` (currently a stub returning []). It finds
*runs* of photos from one device whose clock was off by a constant, and
proposes the corrected dates. All findings from one run share a `group`.

## Read first

`DESIGN.md`, `SPEC.md` (date_shifted row), `src/photofix/model.py`,
`filenames.py`, and the rest of `detect_dates.py` (reuse its helpers; follow
its evidence and proposal style). `detect()` already calls `find_shifted`
before `find_mismatch` and removes flagged assets from later rules.

Only consider candidates with `date_source != "file"`, a date, and not
`is_scan`. Three independent signals, run in this order; an asset found by
one is not considered by the next.


## Scope of this step

This is step 2 of 3 for `find_shifted`; do ONLY what this brief lists.
Keep your edits small (one function per edit, never rewrite the whole file)
and run the tests after each one. Earlier attempts died while generating one
huge response.

## Signal B: interleaving with a trusted device

A *trusted* asset: has `gps_utc` with `|err| <= 10 min` (as computed above),
or its `make` is one of Apple, Google, samsung, HUAWEI, Xiaomi, OnePlus
(case-insensitive; phones keep network time).
For each device D that is not a phone make: sort D's candidate assets by date
and split into runs at gaps > 24 h. For each run with **5 or more** assets
that contains no trusted asset:
- For each shift S in whole hours from -23 to +23 (S != 0), plus +-1 day,
  count `m(S)` = run assets whose `date + S` is within 20 min of some trusted
  asset from another device. Also count `m(0)`.
- Let `S*` maximise `m(S)` (ties -> smallest |S|). Flag the run when
  `m(S*) >= max(5, 0.6 * len(run))`, `m(0) <= 0.2 * len(run)`, and the
  second-best `m(S)` < `0.6 * m(S*)`.
- Findings: proposed `date + S*`, confidence 0.75, group
  `f"shift-interleave-{D}-{first date:%Y%m%d}"`, evidence like
  `"38 photos from Canon PowerShot S95 are 9h 00m behind: shifted 9h they interleave with 12 photos from Apple iPhone 4 (trusted clock)"`.
Use bisect on a sorted list of trusted times so this stays fast for 100,000 assets.


## Tests: add to `tests/test_detect_dates.py`

- B: 10 iPhone photos (make Apple) every 10 min on 2015-06-01 10:00–11:30;
  8 Canon photos at 01:05, 01:25, ... (9 h behind, interleaved) -> 8
  findings proposing +9 h. Canon photos at the same times as the iPhone ones
  (no shift) -> nothing. Canon photos on a day with no iPhone photos -> nothing.

## Done when

`uv run pytest -q` passes in full. Put the final output in your report.

## Don't

- Don't change the other `find_*` rules or their tests, except to share a
  helper (e.g. move the err computation into a function both use).
- No I/O, no third-party packages, no network, no git commands that change state.
- Never read or write under `/Volumes/ext1/Photos Library.photoslibrary` or `../data`.

