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

This is step 1 of 3 for `find_shifted`; do ONLY what this brief lists.
Keep your edits small (one function per edit, never rewrite the whole file)
and run the tests after each one. Earlier attempts died while generating one
huge response.

## Also fix: sequence-neighbour lookup is O(n) per asset

`_sequence_neighbours` in `detect_dates.py` loops over every asset for each
candidate, and calls `filenames.sequence_number` (a regex) each time. On a
100,000-asset library with thousands of candidates that is far too slow.
Build an index once per `detect()` call: a dict keyed by
(directory, prefix, device) -> list of (number, asset) sorted by number,
containing only usable neighbours (date set, `date_source != "file"`,
not implausible), and use `bisect` in it. Keep `infer_from_sequence`'s
public signature working (e.g. an optional `index=None` parameter that is
built on demand when not given). Signal C below should use the same index
builder.

## Signal A: GPS clock runs

For each asset with `gps_utc` and a date, compute the clock error `err`
(a timedelta) exactly as `find_mismatch` rule 3 judges it:
- offset known: `err = (date - offset) - gps_utc`.
- offset unknown and lon known: `err = delta - round(lon/15) hours` where
  `delta = date - gps_utc`, but `err = 0` if `delta` is within 2 min of a
  15-min multiple, `|delta| <= 14 h`, and `|delta/3600 - lon/15| <= 2`.
- offset and lon unknown: `err = delta - nearest 15-min multiple of delta` (if `|delta| <= 14h`).
Keep assets with `|err| > 10 min`. Group them by `device`, sort by date, and
split into runs where consecutive `err` values are within 2 min of the run's
median. A run of **3 or more** -> one `date_shifted` finding per asset:
proposed `date - median_err` (keep the asset's offset), confidence 0.85,
group `f"shift-gps-{device}-{first date:%Y%m%d}"`, evidence like
`"12 photos from Canon PowerShot S95 have clocks 9h 00m ahead of their GPS time"`
(format the offset as `Xh YYm`, say "ahead"/"behind").
Shorter runs are left for `find_mismatch`.

Signals B and C come in later steps: have `find_shifted` call a `_shift_gps_runs` function now, and leave room for `_shift_interleave` and `_shift_sequence`.

## Tests: add to `tests/test_detect_dates.py`

Use the existing `mk` helper. At least:
- A: 4 Canon photos with offset "+02:00" whose `(date - offset)` is 3 h after
  `gps_utc` -> 4 findings, same group, proposed 3 h earlier. 2 such photos ->
  no date_shifted (they become date_mismatch via `detect`).
- The sequence index: `infer_from_sequence` still gives the same results (existing tests), and `detect()` on 20,000 assets (half with `date_source="file"` and IMG_ sequence names) finishes in under 10 s.

## Done when

`uv run pytest -q` passes in full. Put the final output in your report.

## Don't

- Don't change the other `find_*` rules or their tests, except to share a
  helper (e.g. move the err computation into a function both use).
- No I/O, no third-party packages, no network, no git commands that change state.
- Never read or write under `/Volumes/ext1/Photos Library.photoslibrary` or `../data`.

