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

This is step 3 of 3 for `find_shifted`; do ONLY what this brief lists.
Keep your edits small (one function per edit, never rewrite the whole file)
and run the tests after each one. Earlier attempts died while generating one
huge response.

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


Reuse the sequence index builder already in `detect_dates.py`.

## Tests: add to `tests/test_detect_dates.py`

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

