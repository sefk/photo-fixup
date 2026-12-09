# Task T9: demo fixture with planted errors + end-to-end detection test

## Goal

A script that builds a realistic synthetic photo folder with planted errors
and a manifest of what was planted, and an integration test that runs
`analyze` on it and checks precision, recall and proposed values. This is
how we measure the detectors.

## Read first

`SPEC.md` (issue codes), `tests/fixtures.py` (`make_image`), `src/photofix/analyze.py`,
`detect_dates.py`, `detect_location.py` (read the rules so the planted
cases are realistic, but do NOT tune detectors to the fixture: if a planted
case is missed, report it, don't change detector code).

## Files

### `tests/demo_fixture.py`

`build(root: Path) -> list[dict]` creates the folder and returns the
manifest; also runnable: `uv run python tests/demo_fixture.py OUTDIR` writes
the images and `OUTDIR/../manifest.json` (manifest OUTSIDE the photo folder).
Each manifest entry: `{"asset_id", "issue", "proposed"}` where `proposed`
is `{"date": "YYYY-MM-DDTHH:MM:SS"}` (compare on the naive wall time, first
19 chars), `{"lat", "lon"}`, or null when no value can be inferred.

Use `make_image` (one exiftool call per file is fine; ~70 files). Use
different solid colours. Scenes (all times local wall time):

1. `trip/` iPhone: make "Apple", model "iPhone 6", offset "-07:00",
   `IMG_0100.JPG` .. `IMG_0119.JPG`, 2015-06-01 10:00 + 5 min * i, GPS around
   37.7749, -122.4194 (add up to 0.0005 deg jitter), `gps_utc` = local + 7 h.
   Plant:
   - `IMG_0105.JPG`: no GPS at all -> `location_missing`, proposed the
     location of the nearer neighbour (IMG_0104 or IMG_0106; tests accept
     within 0.01 deg).
   - `IMG_0110.JPG`: GPS 48.8584, 2.2945 (Paris) -> `location_outlier`,
     proposed ~ SF (within 0.01 deg).
   - `IMG_0113.JPG`: GPS 0,0 -> `location_invalid`, proposed ~ SF.
2. `trip/` Canon: make "Canon", model "Canon PowerShot S95", no GPS, no
   offset, `IMG_5001.JPG` .. `IMG_5010.JPG` at 2015-06-01 01:02 + 9 min * i
   (true time is 9 h later, interleaved with the iPhone photos) ->
   `date_shifted` each, proposed +9 h. (Note: these also have no GPS while
   near located photos; after a shift is applied they would get locations,
   but do not list location_missing for them in the manifest; the scoring
   ignores extra location_missing findings on assets that also have a
   date_shifted finding.)
3. `nikon/` make "NIKON CORPORATION", model "NIKON D90", no GPS:
   `DSC_0001.JPG` .. `DSC_0021.JPG` at 2016-03-10 09:00 + 3 min * i, except:
   - `DSC_0008`..`DSC_0010` are 5 h early (04:21 etc.) -> `date_shifted`,
     proposed +5 h.
   - `DSC_0015` dated 2000-01-01 00:00:00 -> `date_implausible`, proposed the
     sequence interpolation (09:42:00).
4. `gpsclock/` make "Canon", model "Canon EOS 5D Mark II", offset "+02:00",
   GPS around 41.9028, 12.4964 (Rome), `IMG_7001..IMG_7004` at 2017-09-02
   14:00 + 10 min * i whose `gps_utc` is local - 2 h - 3 h (the camera clock is
   3 h fast) -> `date_shifted`, proposed -3 h.
5. `misc/`:
   - `IMG_20170815_143000.jpg`: no date tags at all (mtime 2020-01-05) ->
     `date_missing`, proposed 2017-08-15T14:30:00.
   - `holiday.jpg`: no date tags, mtime 2019-05-05 -> `date_missing`, proposed null.
   - `IMG_20180101_120000.jpg`: DateTimeOriginal 2018-01-03 15:00:00 ->
     `date_mismatch`, proposed 2018-01-01T12:00:00.
   - `IMG_4001.JPG`: make Apple, model "iPhone 6", dated 2012-05-05 10:00 ->
     `date_implausible`, proposed null.
   - `IMG_4002.JPG`: make Apple, model "iPhone 8", dated 2031-02-02 ->
     `date_implausible`, proposed null.
   - `IMG_4003.JPG`: make Apple, "iPhone 8", 2019-07-07 18:00:00, offset "+01:00",
     GPS 51.5, -0.12, gps_utc 2019-07-07 13:30:00 (should be 17:00) ->
     `date_mismatch`, proposed 2019-07-07T14:30:00.
6. `negatives/` (must produce NO findings):
   - `scan0001.jpg`, `scan0002.jpg`: no date tags.  (scans)
   - `Screenshot 2019-03-03 at 10.00.00.png`: DateTimeOriginal 2019-03-03 10:00:00, no GPS.
   - `IMG-20190404-WA0001.jpg`: DateTimeOriginal 2019-04-05 09:00 (WhatsApp, 1 day).
   - `old/` 10 photos `PICT0001..PICT0010.JPG`, make "OLYMPUS", model "C-2000Z", 2003-08-08 12:00 + 7 min * i, no GPS, nothing located that day.
   - `hike/` 6 photos Apple "iPhone 8" 2019-09-09 08:00 + 30 min * i walking
     north 3 km per step from 46.5, 8.0, offset "+02:00", gps_utc correct.
   - `flight/` Apple "iPhone 8": 2019-10-10 08:00 at 37.62, -122.38
     (offset -07:00, gps_utc correct) and 2019-10-10 21:00 local... use offset
     "+02:00", 2019-10-11 07:00 local at 49.0, 2.55, gps_utc correct.

### `tests/test_demo_fixture.py`

Build the fixture into `tmp_path` once (module-scoped fixture), run
`analyze.run_analyze(out, folder=root)`, read findings, then:
- Score: a finding is a true positive if (asset_id, issue) is in the manifest.
  Ignore `location_missing` findings on assets with a manifest date_shifted
  entry. Print precision, recall, and the missed/extra lists (use `-s`
  friendly prints).
- Assert recall >= 0.9 and precision >= 0.9.
- For each matched entry with a non-null proposal: date proposals within 60 s,
  location proposals within 0.01 deg. Collect mismatches and assert none,
  printing them.
- No finding at all for any asset under `negatives/`.

## Done when

`uv run pytest -q` runs. If the demo test fails because a detector misses a
planted case, do NOT change detector code: leave the failing assertion,
and list each miss/extra/wrong proposal in your report with your diagnosis
(which rule, why). Also run `uv run pytest -q tests/test_demo_fixture.py -s`
and include its printed score.

## Don't

- Don't modify anything under `src/`. Don't weaken the thresholds.
- Never read or write under `/Volumes/ext1/Photos Library.photoslibrary` or `../data`.
- No third-party packages, no network, no git commands that change state.
