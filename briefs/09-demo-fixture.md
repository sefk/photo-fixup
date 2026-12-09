# Brief 09: synthetic fixture with planted errors, and a scorer

**How to work:** start writing code within your first few steps; don't plan the whole task up front. Keep each file write short (under ~150 lines; add more with further edits) and run `uv run pytest -q` after each piece.

Python project managed by `uv`. Read `SPEC.md` ("What counts as an error",
"Findings format") and `tests/fixturegen.py`. Standard library only, plus the
external programs `exiftool`, `magick`, `ffmpeg`. Don't install packages or
edit `pyproject.toml`.

SAFETY: never create, change or delete anything under
`/Volumes/ext1/Photos Library.photoslibrary`; don't touch it. Never open image
files with a file-reading tool.

## `tools/make_fixture.py`

`uv run python tools/make_fixture.py DEST [--seed 1]` creates a folder of small
synthetic photos (64x48 JPEGs via `tests/fixturegen.make_photo`; import it by
adding the repo's `tests` dir to `sys.path`) that looks like a small family
library, plus `DEST/../<name of DEST>-truth.json` (outside the folder, so it is
not scanned) listing the planted errors. Deterministic for a given seed. Aim for
about 250 files; it should run in under a minute (use one exiftool call per file
at most; that's what `make_photo` does).

Background (correct) photos:
- An "iPhone 4" (Make Apple) shooting a few photos a day across 2011-2012 at
  several places (San Francisco 37.77,-122.42; Lake Tahoe 39.09,-120.03; Paris
  48.857,2.352; New York 40.71,-74.0), with correct DateTimeOriginal, OffsetTimeOriginal,
  GPS position and GPS time. File names `IMG_0001.JPG` upward.
- A "Canon PowerShot S95" with no GPS, correct dates, at the same events
  (interleaved within minutes of the iPhone photos), file names `IMG_1001.JPG` upward
  in a different subfolder. Many Canon photos legitimately have no location and
  some are taken far (> 2 h) from any iPhone photo: those are NOT errors.
- A few old scanned prints (`scan_0001.jpg`, Make "EPSON", Model "Perfection V600")
  dated in the 1970s-80s: NOT errors.
- A few screenshots (`Screenshot 2012-03-04 at 10.11.12.png` — a PNG made with magick,
  dates in metadata may be absent): NOT errors unless planted below.
- Android-style files named `IMG_20120515_143000.jpg` with matching dates.

Planted errors (record each affected file in the truth file):
- `date_missing`: 6 photos with no date tags at all (2 of them with dates in the file name).
- `date_implausible`: 2 photos at 1970-01-01 00:00:00, 1 at 2000-01-01 00:00:05,
  1 in 2031, 1 iPhone 4 photo dated 2005.
- `date_mismatch`: 3 Android-named files whose EXIF date is days away from the name;
  2 iPhone photos whose GPS time disagrees with the local time + offset by 3-5 hours
  (not a whole timezone story: make it e.g. 3h 17m).
- `date_shifted`: one Paris event where 12 Canon photos are dated 9 hours ahead of
  the truth while 10 iPhone photos interleave correctly; and one Canon block
  (sequence numbers in the middle of a run) dated 1 day behind.
- `location_missing`: 4 iPhone photos with GPS stripped, in the middle of located
  iPhone sequences (neighbours within 5 min).
- `location_invalid`: 2 photos at 0,0; 1 with latitude 95 (write the raw tag value with
  exiftool; if exiftool refuses out-of-range values, use a different junk value it accepts
  and note it).
- `location_outlier`: 2 photos in the middle of a San Francisco sequence placed in
  Sydney (-33.87,151.21).

Truth file format: `{"errors": [{"asset_id": "<path relative to DEST>", "issue": "<code>",
"true": {"date": "YYYY-MM-DDTHH:MM:SS"} or {"lat": .., "lon": ..} or null}]}`.
`true` is the correct value when known (for missing dates without name dates: null;
for invalid locations: the neighbours' location).

## `tools/score.py`

`uv run python tools/score.py OUT_DIR TRUTH.json` reads `OUT_DIR/findings.jsonl`
and prints, per issue code and overall: true positives, false positives, false
negatives, precision, recall; a finding matches a truth entry when asset_id and
issue are equal. Also "value accuracy": of the matched findings with a `true`
value and a non-null `proposed`, how many proposed values are right (dates
within 120 s, locations within 1 km; compare the date part only up to seconds and
ignore any `±HH:MM` suffix). Then list every false positive and false negative
(asset_id, issue, evidence) so a person can inspect them. Exit 0.

## Done when

```
rm -rf .tmp/fx .tmp/fx-truth.json .tmp/fxout
uv run python tools/make_fixture.py .tmp/fx
./photofix analyze --folder .tmp/fx --out .tmp/fxout
uv run python tools/score.py .tmp/fxout .tmp/fx-truth.json
```
all run without errors (the scores can be anything — the detectors are not
yours to change), and `uv run pytest -q` still passes. Add a quick test
`tests/test_tools.py` that runs `make_fixture` on a tmp dir with `--seed 2`
and checks the truth file lists every issue code from the spec. Report the
score output.

## Don'ts

- Don't change anything under `src/photofix/` (report detector problems instead).
- Don't install packages; don't write outside this repo and temp dirs.
