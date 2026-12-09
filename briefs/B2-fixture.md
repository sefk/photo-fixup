# B2 fixture

Goal: a script that builds a synthetic photo folder with planted metadata
errors and a ground-truth file, for end-to-end tests of `photofix analyze`.

File you own: `tests/make_fixture.py` (and `tests/test_make_fixture.py`).

`python tests/make_fixture.py OUTDIR` (and importable `build(outdir) -> dict`)
creates OUTDIR with images and writes the truth to `OUTDIR.truth.json` (a sibling file, so it is not scanned).
Use `magick -size 32x24 xc:<color> file.jpg` (vary colors) and one batched
`exiftool` call per file group (`-overwrite_original`). PNG screenshots via
magick too. Set file mtimes with `os.utime` where it matters. Year range
2010-2020. Must run in < 60 s.

Baseline (clean, must produce NO findings), roughly 120 files total:
- `trip/` an iPhone 6 ("Apple"/"iPhone 6") day: 30 photos IMG_0001..IMG_0030,
  every 5-20 min across 08:00-18:00 on 2015-06-13, with DateTimeOriginal,
  OffsetTimeOriginal "-07:00", GPS lat/lon moving smoothly around Yosemite
  (~37.74,-119.59, drift < 5 km), GPSDateStamp/GPSTimeStamp = UTC of the local
  time (local + 7h).
- `trip/` a Canon PowerShot S95 ("Canon"/"Canon PowerShot S95") with no GPS:
  25 photos IMG_1001.. interleaved in time with the iPhone the same day
  (correct clock), no OffsetTime.
- `old/` a Nikon D5000 2011 set: 30 photos DSC_0100.. across 3 days, no GPS,
  correct dates.
- `screens/`: 5 PNG screenshots "Screenshot 2019-03-02 at 10.11.12.png"
  (no EXIF date; mtime matches the name), must not be flagged.
- `scans/`: 4 scans "scan_0001.jpg" with Make "EPSON", Model "Perfection V600",
  DateTimeOriginal = 2018 scan date (scene is older) — must not be flagged.

Planted errors (record each in truth as
`{"asset_id": relpath, "issue": code, "proposed": {...} or null}`):
1. date_missing x3: `misc/IMG_20170704_101500.jpg` with no date tags
   (proposed date 2017-07-04T10:15:00); `misc/PXL_20190812_154501123.jpg`
   (proposed 2019-08-12T15:45:01); `misc/DSC_5555.jpg` no date tags and
   mtime set to 2020-01-05 (proposed null).
2. date_implausible x3: in `old/` the Nikon sequence, two files DSC_0145,
   DSC_0146 inside the run dated 2000-01-01 00:00:xx (proposed null or
   neighbour-based between DSC_0144 and DSC_0147); one iPhone 6 photo dated
   2009-02-01 (before iPhone 6 existed, 2014) `misc/IMG_0999.jpg` (proposed null);
   one dated 2031-05-05 (future) `misc/IMG_7777.jpg`.
3. date_mismatch x2: `misc/IMG_20160302_120000.jpg` whose DateTimeOriginal is
   2014-11-20 09:00:00 (proposed 2016-03-02T12:00:00); one iPhone photo with
   OffsetTimeOriginal -07:00 whose GPS timestamp is 5h37m off from local+7h
   (`misc/IMG_0555.jpg`, has lat/lon; proposed: date derived from GPS UTC
   minus 7h, with offset).
4. date_shifted x1 group: a second camera day `party/`: iPhone 6 photos (20,
   GPS, correct, 2016-09-10 14:00-20:00 in bursts) and a Canon PowerShot S95
   run of 15 photos taken at the same burst moments (within 1 min of an
   iPhone shot) but with clocks +9h00m (so 23:00-05:00). Truth: each Canon
   photo date_shifted, proposed = true time.
5. location_missing x2: two iPhone 6 photos in `trip/` with no GPS, taken 3 and
   8 minutes after located iPhone photos (proposed lat/lon ≈ neighbours,
   within 0.01°).
6. location_invalid x2: one photo with GPS 0,0 (`misc/IMG_0001_null.jpg`,
   no neighbours — proposed null) and one in `trip/` with lat 95.5 (exiftool
   will refuse >90 in GPSLatitude; if so write lat 0 lon 0 instead and note
   it), proposed ≈ neighbours.
7. location_outlier x1: one iPhone photo in `trip/` in the middle of the day
   with lat/lon of Paris (48.85, 2.35), 10 min after and before Yosemite
   photos (proposed ≈ neighbours).

Truth JSON: `{"planted": [...], "clean_count": N, "files": total}`.

Test (`tests/test_make_fixture.py`, skip if exiftool/magick missing, mark
`@pytest.mark.slow`): build into tmp_path, check file count, and spot-check
3 planted values with `exiftool -json`.

Done when: `uv run pytest -q tests/test_make_fixture.py` passes and
`uv run python tests/make_fixture.py .tmp/fx` runs in under 60 s.
