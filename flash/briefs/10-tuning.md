# Brief 10: fix false alarms found on real data

**How to work:** start writing code within your first few steps; don't plan the whole task up front. Keep each edit small and run `uv run pytest -q` after each piece.

Python project managed by `uv`, package in `src/photofix/`. Standard library
only; don't install packages or edit `pyproject.toml`.

SAFETY: never create, change or delete anything under
`/Volumes/ext1/Photos Library.photoslibrary`; don't touch it, and don't read
`out/` (it holds personal data). Never open image files with a file-reading tool.

The detectors ran on a real 97,000-photo library and produced these false
alarms. Fix each one in the named file, and add a regression test for each
(construct `Asset`s directly) to the existing test file for that detector.
Existing tests that encode the old behaviour may be updated, but say which.

## 1. `detect_shift.py`, method C (sequence numbers): 10,163 false alarms

Real libraries reuse file numbers: several cameras of the same model, and the
counter wrapping at 9999, give many photos with the same `IMG_0176.JPG`. The
method then sorted unrelated photos into one chain. Typical false evidence:
`"photos IMG_0176.JPG-IMG_0176.JPG are numbered between IMG_0176.JPG (2015-11-26T12:22:28) and IMG_0177.JPG (2015-11-26T12:27:00) but dated 2016-05-07T16:01:06-2016-05-07T16:01:06"`.

Change it so that:
- a chain is skipped entirely if any sequence number occurs more than once in it;
- a block B needs at least 2 photos;
- B is only reported when a fitting shift exists (drop the `proposed: null` /
  0.6 case completely);
- assets dated before 1995 are left out of method C (their dates are judged by
  `date_implausible`).

## 2. `detect_dates.py`, rule 4 (embedded EXIF vs shown date): ~3,800 false alarms

- Skip videos for rule 4: Photos' embedded date for converted AVI/MP4 files is
  the conversion date years later, not the capture date.
- Skip when the difference is timezone-shaped: within 120 s of a multiple of
  15 minutes and at most 14 h. (Photos and EXIF disagree about the zone, not the
  moment.)
- Keep the rest at confidence 0.5, but change the evidence to say both values
  and that Photos may have been adjusted on purpose.

## 3. `detect_location.py`, location_outlier: flags real trips

Example: `"location is 3,998 km from photos 1 h 51 min before and 27 min after, which are 540 km apart"`.
- "prev -> next plausible" must now mean the neighbours are within 25 km of each
  other (drop the speed alternative).
- When all three assets have `tz_offset` known, compute the time differences in
  UTC (`date - tz_offset`) instead of local time; otherwise keep local time.

## Done when

`uv run pytest -q` passes. Report what you changed, which old tests you
updated and why, and the final test summary line.

## Don'ts

- Don't change `Asset`, the findings format, or other detectors' behaviour.
- Don't install packages; don't write outside this repo and temp dirs.
