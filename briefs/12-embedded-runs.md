# Brief 12: embedded-vs-shown date: timezones up to 26 h, and constant-offset runs

**How to work:** start editing within your first few steps. Keep edits small and run `uv run pytest -q` after each.

Python project managed by `uv`, package in `src/photofix/`. Standard library
only; don't install packages or edit `pyproject.toml`.

SAFETY: never create, change or delete anything under
`/Volumes/ext1/Photos Library.photoslibrary`; don't touch it, and don't read
`out/`. Never open image files with a file-reading tool.

Rule 4 in `src/photofix/detect_dates.py` (embedded EXIF date vs the date Photos
shows, library mode) produced these on a real library:

- `IMG_3921.HEIC iPhone 11 Pro: embedded EXIF date 2019-12-27T18:34:20 differs from the date Photos shows 2019-12-26T21:34:20 (21h apart)`.
  The EXIF time is New Zealand local (+13:00), Photos shows it in -08:00. Two
  zone offsets can differ by up to 26 hours (+14 vs -12), so:
- **Change 1**: the "timezone-shaped" skip in rule 4 must accept multiples of 15
  minutes up to **26 h** (was 14 h), still within 120 s.

- 507 photos from one `NIKON D5000`, all with the same gap:
  `embedded EXIF date 2013-06-15T12:25:25 differs from the date Photos shows 2009-01-02T08:27:35 (39003h 57m apart)`.
  That is one cause (one clock or one bulk adjustment), so it should be one
  reviewable group, not 507 unrelated findings. Also the D5000 came out in 2009,
  so January 2009 is before the camera existed.
- **Change 2**: add `"NIKON D5000": 2009` to `camera_release_year` in `timeutil.py`
  (leave the release-year rule itself alone).
- **Change 3**: in `src/photofix/detect_shift.py`, add **method D: embedded runs**,
  run inside `check_shifts` after A and C and before B if B exists (an asset still
  gets at most one `date_shifted`):
  - For each device (existing device key), take its eligible assets with
    `date_source == "photos"`, `kind == "photo"` and `exif_date` set, and compute
    `gap = exif_date - date` in seconds.
  - Ignore assets whose gap is within 60 s of zero or timezone-shaped (Change 1's rule).
  - Group the remaining assets of the device by gap rounded to the nearest
    60 s. Every group of **5 or more** assets is a shifted run: each asset gets a
    `date_shifted` finding, proposed = its `exif_date` (with the offset suffix
    helper), confidence 0.7, group id from the existing `group_id(device, first
    asset_id, gap)`, evidence like
    `"507 photos from NIKON D5000 show a date 39003h 57m earlier than the date embedded in each file; the embedded dates are consistent with each other"`.
  - Smaller groups are left to rule 4 (unchanged otherwise).
  The priority rule in `detect.py` already makes `date_shifted` beat `date_mismatch`.

## Tests

Add to `tests/test_detect_dates.py` (21 h zone gap -> no rule-4 finding; 27 h ->
finding) and `tests/test_detect_shift.py` (6 photos with the same multi-year gap
-> 6 `date_shifted` in one group proposing the EXIF dates; 4 photos -> none from
method D; mixed gaps -> only the group of >= 5). Check through `detect.run_all`
that the 6 photos end up with `date_shifted` and not `date_mismatch`.

## Done when

`uv run pytest -q` passes. Report what you changed and the final test summary line.

## Don'ts

- Don't change other rules, `Asset`, or the findings format.
- Don't install packages; don't write outside this repo and temp dirs.
