# T3 location tuning (round 2 for B5) — real-library false positives

On the real snapshot, location_outlier fired 43 times; the ones I checked are
false: two original iPhones ("Apple iPhone", 2009, coarse cell-tower fixes)
shooting the same minutes, one reporting 36.2398,-121.3090 and the other
36.3713,-121.9030 (55 km apart), interleaved. P is flagged because its
nearest neighbours in time come from the other phone, though P's own
neighbours (same device, a minute later) agree with P.

Required changes:
1. Outlier only if P's location is **uncorroborated**: no other located
   photo (any device, excluding P) within ±30 min lies within 5 km of P.
2. Skip pairs where A, B or P come from a camera with ≥ 50 % of its
   located photos having `extra["gps_accuracy"]` > 1000 m when that field
   exists (library mode), or model exactly "iPhone" (first-gen, no GPS) —
   their locations are coarse. Simpler acceptable version: require that
   distances exceed 10 × the reported gps_accuracy when present.
3. Also for location_missing: don't use neighbours whose time is identical
   to the second and whose location is identical to many others if that
   creates spurious bracketing? — No: leave missing as is unless you see a
   concrete problem in the snapshot output.

Add tests for (1) and (2). Write `scripts/location_on_snapshot.py` (scan
the snapshot: library="/Volumes/ext1/Photos Library.photoslibrary" is only
for path strings, never accessed; db="/Users/sefk/src/photo-fixup/data/snapshot/Photos.sqlite",
out_dir ".tmp/snap"), print counts by issue and confidence band and 5
examples each with evidence; run it and include the output in your report.

Files: photofix/detect/location.py, tests/test_detect_location.py,
scripts/location_on_snapshot.py. Do not commit.
