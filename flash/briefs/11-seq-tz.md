# Brief 11: sequence-number shifts must respect timezones

**How to work:** start editing within your first few steps. Keep edits small and run `uv run pytest -q` after each.

Python project managed by `uv`, package in `src/photofix/`. Standard library
only; don't install packages or edit `pyproject.toml`.

SAFETY: never create, change or delete anything under
`/Volumes/ext1/Photos Library.photoslibrary`; don't touch it, and don't read
`out/`. Never open image files with a file-reading tool.

After brief 10, method C in `src/photofix/detect_shift.py` still raises false
alarms on phones that travel: an iPhone's dates are local time with a known
`tz_offset`, so a trip to New Zealand (+13:00) makes consecutive photo numbers
look out of order in local time even though the instants are in order. Real
example: `IMG_4124.HEIC-IMG_4125.HEIC` dated `2020-01-01T16:23:19` at +13:00
between `IMG_4123.HEIC` at `2019-12-31T15:50:20` (-08:00) and `IMG_4133.HEIC` at
`2020-01-01T13:01:04` (-08:00).

Change method C so that:

1. Every time comparison and every block boundary uses UTC (`date - tz_offset`)
   for assets whose `tz_offset` is known, and local time otherwise. The proposed
   date is still written in the asset's own local time with its offset suffix.
2. Devices whose clocks set themselves are skipped: if more than half of a
   device's eligible assets have `tz_offset` known, method C ignores that device
   (phones get network time; their shifts show up through GPS time instead).

Add regression tests to `tests/test_detect_shift.py`: the New Zealand example
above (three phone photos with offsets, in order in UTC) gives no finding; a
camera (no offsets) block shifted by 9 h is still found as before.

## Done when

`uv run pytest -q` passes. Report what you changed and the final test summary line.

## Don'ts

- Don't change other detectors, `Asset`, or the findings format.
- Don't install packages; don't write outside this repo and temp dirs.
