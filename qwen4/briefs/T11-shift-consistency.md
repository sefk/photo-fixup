# Task T11: make date_shifted signals B and C hold up on a real library

## Goal

On the real library, signal B (`_shift_interleave`) flags about 2,000
photos, and they contradict each other. One Nikon has runs flagged 3 h,
1 h and 9 h behind within three weeks, while the phone and camera are in
the same time zone; a real clock error does not jump around like that.
Signal C (`_seq_block_findings`) flags about 800 photos on iPhones. Those
are saved or imported images that reuse the phone's IMG counter, not clock
errors. Tighten both in `src/photofix/detect_dates.py`.

## Read first

`src/photofix/detect_dates.py` (`_shift_interleave`, `_interleave_run`,
`_count_interleaved`, `_shift_sequence`, `_is_phone_make`),
`tests/test_detect_dates.py` (the existing interleave and sequence tests).

## Changes

1. **Signal C skips phones.** In `_shift_sequence`, drop assets where
   `_is_phone_make(a.make)` is true (phones keep network time).

2. **Signal B contrast.** In `_interleave_run`, compute `m(S)` for every
   tried shift, as now. Additionally require
   `m(S*) >= 3 * mean(m(S) for S != S*)` (use 0.5 as the floor of that mean).
   This rejects runs at home, where a dense phone timeline matches many
   shifts.

3. **Signal B consistency per device.** Change `_shift_interleave` to
   first collect the candidate runs of a device, each with its `S*`, and
   only then emit findings. Drop a candidate run when another candidate run
   of the same device within 90 days (first-date to first-date) has a
   different `S*`. Runs that agree, or have no other candidates within
   90 days, are kept.

4. Confidence for signal B findings: 0.7 (was 0.75).

## Tests (add to `tests/test_detect_dates.py`)

- C: the existing 3-photo IMG_ case with `make="Apple"` -> no
  `date_shifted`; with `make="Canon"` -> still flagged.
- B contrast: phone photos every 15 min from 08:00 to 22:00 on one day and
  a camera run of 8 photos, 10 min apart, starting at 01:00 the same day
  (nothing near it unshifted; many hour shifts land it inside the phone's
  day) -> nothing.
- B consistency: two camera runs 10 days apart, one 9 h behind and one 3 h
  behind phone runs -> neither flagged. Two runs 10 days apart, both 9 h
  behind -> both flagged.
- The existing positive interleave test still passes, and so does
  `tests/test_demo_fixture.py` (precision and recall 1.0).

## Done when

`uv run pytest -q` passes in full (report the count), and
`uv run pytest -q tests/test_demo_fixture.py -s` prints precision and
recall 1.000.

## Don't

- Don't change other signals or modules. Edit in small steps.
- Never read or write `out/`, `/Volumes/ext1/Photos Library.photoslibrary`
  or `../data`. No network, no git commands that change state.
