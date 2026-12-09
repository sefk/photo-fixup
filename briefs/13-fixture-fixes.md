# Brief 13: two detector bugs found by the planted-error fixture

**How to work:** start editing within your first few steps; small edits; run `uv run pytest -q` after each.

Python project managed by `uv`. Standard library only. SAFETY: nothing under
any `*.photoslibrary`; don't read `out/`; never open image files with a
file-reading tool.

Reproduce with:
```
rm -rf .tmp/fx .tmp/fx-truth.json .tmp/fxout
uv run python tools/make_fixture.py .tmp/fx
./photofix analyze --folder .tmp/fx --out .tmp/fxout --no-progress
uv run python tools/score.py .tmp/fxout .tmp/fx-truth.json
```

1. **Method C misses a block by seconds** (`src/photofix/detect_shift.py`).
   `canon/IMG_1010..1012` are dated 2011-03-19T12:11:21..13:31:22, between
   IMG_1009 (2011-03-20T12:11:26) and IMG_1013 (2011-03-20T13:34:38). A +24 h
   shift puts IMG_1010 at 12:11:21, 5 s *before* IMG_1009, so "all of B within
   [P.last, N.first]" fails and nothing is reported. Detection already uses a
   600 s tolerance; use the same when fitting: B's shifted dates must lie within
   [P.last - 600 s, N.first + 600 s]. Regression test with this exact data.

2. **location_missing uses an outlier as evidence** (`src/photofix/detect_location.py`).
   `photos/IMG_0082.JPG` has no location; its neighbour 1 min earlier is a
   planted outlier at Sydney (-33.87,151.21), so the proposal is Sydney.
   Assets that get a `location_outlier` or `location_invalid` finding must not be
   used as neighbour evidence for `location_missing` (nor as `before`/`after`).
   Compute outliers first, then build the neighbour index without them.
   Regression test: SF photos 2 min apart, one outlier in Sydney, one missing
   right after it -> proposal is the SF location.

## Done when

`uv run pytest -q` passes and the score run shows date_shifted recall 1.0 and
location_missing value accuracy 4/4. Report the score table.
