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

## Signal C: sequence-number blocks

Group candidates by (directory of asset_id, `device`, sequence prefix from
`filenames.sequence_number`); sort each group by sequence number. Let
`j_i = date[i+1] - date[i]`. Look for a pair i < k with:
- `|j_i| >= 1 h` and `|j_k| >= 1 h` and opposite signs,
- `|j_i + j_k| <= max(10 min, 0.05 * |j_i|)`,
- the block `i+1 .. k` has 2 or more assets and fewer assets than the rest
  of the group (the minority is the wrong one), and the sequence numbers in
  `i .. k+1` are consecutive within gaps of 5.
The block is shifted by `est = (j_i - j_k) / 2`; if `est` is within 5 min of
a whole number of hours, round it to that. Proposed `date - est`, confidence
0.7, group `f"shift-seq-{device}-{prefix}{first number}"`, evidence like
`"IMG_0011..IMG_0015 jump 9h 00m back from IMG_0010 and forward again at IMG_0016"`.
Take the first valid k for each i; skip past k afterwards.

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

## Tests: add to `tests/test_detect_dates.py`

Use the existing `mk` helper. At least:
- A: 4 Canon photos with offset "+02:00" whose `(date - offset)` is 3 h after
  `gps_utc` -> 4 findings, same group, proposed 3 h earlier. 2 such photos ->
  no date_shifted (they become date_mismatch via `detect`).
- B: 10 iPhone photos (make Apple) every 10 min on 2015-06-01 10:00–11:30;
  8 Canon photos at 01:05, 01:25, ... (9 h behind, interleaved) -> 8
  findings proposing +9 h. Canon photos at the same times as the iPhone ones
  (no shift) -> nothing. Canon photos on a day with no iPhone photos -> nothing.
- C: IMG_0001..IMG_0010 at 10:00 + i min, IMG_0011..IMG_0013 at 01:11..01:13,
  IMG_0014..IMG_0020 at 10:14.. -> 3 findings proposing +9 h. A sequence with
  a single forward jump (new event the next day) -> nothing.
- Through `detect()`: assets found by `find_shifted` get no date_mismatch.
- Performance: 20,000 synthetic assets across 3 devices run through `detect`
  in under 10 s (mark nothing; just assert elapsed time).

## Done when

`uv run pytest -q` passes in full. Put the final output in your report.

## Don't

- Don't change the other `find_*` rules or their tests, except to share a
  helper (e.g. move the err computation into a function both use).
- No I/O, no third-party packages, no network, no git commands that change state.
- Never read or write under `/Volumes/ext1/Photos Library.photoslibrary` or `../data`.

## Work in small steps

A previous attempt died while generating one very large file write. Edit
`detect_dates.py` in small pieces (one function per edit, never rewrite the
whole file), and run the tests after each step: (1) the sequence index,
(2) signal A + its tests, (3) signal B + tests, (4) signal C + tests,
(5) performance test.
