# Task T10: cut false alarms the real library exposed

## Goal

A library run produced 21,771 findings on 96,938 assets; sampling shows
most of five buckets are false alarms. Fix the five rules below in
`src/photofix/detect_dates.py`, each with a test. Keep the existing tests
passing (the demo fixture test `tests/test_demo_fixture.py` must still score
precision and recall 1.0).

## Read first

`src/photofix/detect_dates.py` (all of it), `tests/test_detect_dates.py`
(reuse `mk`), `DESIGN.md`.

## Fixes

1. **Rule 4 of `find_mismatch` (embedded EXIF vs shown date)** flagged
   3,530 assets. Change it to: skip videos (`kind == "video"`: their
   EXIF-timestamp string is often the import date), and skip any difference
   within 60 s of a whole number of hours up to 14 h, whether or not the
   offset is known (that is a time-zone interpretation, not a wrong date).
   This replaces the current `tz_artifact` condition.

2. **GPS clock error in library mode.** Add a helper
   `_tz_label_only(a, err) -> bool`: True when `a.date_source == "photos"`,
   `a.exif_date` is set and within 120 s of `a.date`, and `err` is within
   2 min of a whole number of hours with `|err| <= 14 h`. (The wall time is
   the camera's own; only Photos' offset is off, so the shown time is not
   wrong.) Also treat `err` within 2 min of a non-zero multiple of 24 h as
   "GPS date stamp bug". In both cases there is no finding: apply this in
   `_shift_gps_runs` (skip such assets) and in `_gps_mismatch` (return None).

3. **Signal C (`_seq_block_findings`)** matched blocks of 300+ photos by
   coincidence. Add two conditions for a block `i+1..k`:
   - at most 50 assets in the block;
   - the photos just outside it are continuous: `0 <= date[k+1] - date[i] <= min(24 h, |est| / 2)`.
   Also fix the evidence wording: the second jump is "back again" when the
   first was forward, "forward again" when the first was back.

4. **Unknown devices**: signals B (`_shift_interleave`) and C must skip
   assets whose `device == "unknown"` (no make/model lumps different cameras
   together).

5. **`_model_ship_year`** matched "Pixel" inside "1.3 Megapixel". A key may
   only match at the start of the model or after a space (as well as the
   existing right-boundary rule).

## Tests (add to `tests/test_detect_dates.py`)

- Rule 4: video with a 7 min difference -> no finding; photo with a 3 h
  difference and a known offset -> no finding; photo with a 2 day 7 min
  difference -> finding.
- GPS: library asset (`date_source="photos"`, `exif_date == date`, offset
  -25200) whose UTC is 3 h after `gps_utc`: no finding from `detect`, even in
  a run of 5. A folder asset (`date_source="exif"`) with the same numbers:
  still a `date_shifted` run. An asset whose err is exactly 24 h: no finding.
- Signal C: a block of 60 shifted photos -> nothing; a block whose outer
  neighbours are 3 days apart -> nothing; the existing 3-photo case still
  flags, and its evidence says "forward again" for a back jump.
- Interleave: the existing positive case with `make=None, model=None` for
  the camera -> nothing.
- `_model_ship_year`: model "1.3 Megapixel" -> None; "Pixel 3" -> 2018;
  "iPhone 4S" -> 2011.

## Done when

`uv run pytest -q` passes in full (report the count), and
`uv run pytest -q tests/test_demo_fixture.py -s` still prints precision and
recall 1.000.

## Don't

- Don't touch other modules. Edit in small steps, one function per edit,
  and run the tests after each.
- Never read or write `out/`, `/Volumes/ext1/Photos Library.photoslibrary`
  or `../data`. No network, no git commands that change state.
