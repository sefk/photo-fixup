# Task T12: signal B must count distinct partner photos

## Goal

On the real library, signal B (`_interleave_run` in
`src/photofix/detect_dates.py`) flags 500 Nikon D5000 photos taken over
10 hours on one day as "5h behind: shifted 5h they interleave with 310
photos from Apple iPhone". That day has only **8** iPhone photos. The 310
is the number of *camera* photos that landed within 20 min of one of those
8 phone photos. A dense burst next to a handful of phone photos is not
proof of a clock error. Interleaving needs many *distinct* partner photos.

## Read first

`src/photofix/detect_dates.py` (`_count_interleaved`, `_interleave_run`,
`_shift_interleave`), and the interleave tests in `tests/test_detect_dates.py`.

## Changes

1. `_count_interleaved` also returns, for the best device, the number of
   **distinct** trusted photos (distinct indexes into that device's
   `times` list) that were the nearest match within 20 min of some shifted
   run time. Keep the existing return values. Update every caller.
2. In `_interleave_run`, additionally require at the best shift:
   `distinct_partners >= max(5, 0.2 * len(run))`.
3. The evidence text must report the distinct partner count, e.g.
   "shifted 9h they interleave with 12 photos from Apple iPhone (trusted
   clock)" where 12 is distinct partner photos, not matched run photos.

## Tests (add to `tests/test_detect_dates.py`)

- Burst: 100 camera photos 6 min apart (10 h) on one day and 8 phone
  photos spread across the same span once shifted by +5 h, nothing near
  unshifted -> no `date_shifted`.
- The existing positive interleave test still passes, and its evidence
  now names the distinct partner count (assert the number).
- `tests/test_demo_fixture.py` still gives precision and recall 1.0.

## Done when

`uv run pytest -q` passes in full (report the count), and
`uv run pytest -q tests/test_demo_fixture.py -s` prints precision and
recall 1.000.

## Don't

- Don't change other signals or modules. Edit in small steps.
- Never read or write `out/`, `/Volumes/ext1/Photos Library.photoslibrary`
  or `../data`. Nothing may be written under the Photos library. No network,
  no git commands that change state.
