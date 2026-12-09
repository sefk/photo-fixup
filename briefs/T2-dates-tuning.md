# T2 dates tuning (round 2 for B3) — real-library false positives

On the real snapshot `photofix.detect.dates.detect` gave 3,908
date_implausible and 5,407 date_mismatch. Problems:
1. **Ambiguous camera names**: 3,599 "Canon PowerShot S100 before release
   (2011)" — the 2000 Digital ELPH was also sold as "PowerShot S100"; 79
   "Motorola 1.3 Megapixel released 2016" (wrong table entry). Fix: (a) S100
   → 2000; check other table entries for the same trap (S110 also 2001
   Digital ELPH; "Motorola 1.3 Megapixel" remove); (b) **data guard**: if more
   than 5 % (and > 10 photos) of a camera's photos with metadata dates would
   be "before release", treat the table entry as wrong for that camera and
   skip the pre-release rule for it.
2. **Rule (c) exif vs shown date** must not propose reverting to EXIF: in
   this library the shown date is usually the owner's own fix (e.g. EXIF
   2001-01-01 01:00:00, Photos shows 2016-06-27). New rule (c): skip when
   tz_offset is None, or when the difference is within 2 min of a multiple
   of 15 min up to ±14 h (time-zone representation), or when |diff| < 1 day;
   otherwise emit date_mismatch with **proposed None**, confidence 0.35,
   evidence "Photos shows X but the file's embedded date is Y; one of them
   was edited — check which is right". If the EXIF date itself is
   implausible (firmware default/before 1990), skip — Photos' date is the fix.
3. Firmware-default dates near midnight Dec 31 2000 / Jan 1 2001 appear in
   local time (e.g. 2000-12-31 17:37:07 with -07:00 offset is 2001-01-01
   00:37 UTC). Check the default rule against the UTC time too when
   tz_offset is known. (It seems to work already for several; just confirm
   with a test.)

Keep all tests green, add tests for each change. Also write
`scripts/dates_on_snapshot.py` (same pattern: scan_library with
library="/Volumes/ext1/Photos Library.photoslibrary" used only for path
strings, never accessed; db="/Users/sefk/src/photo-fixup/data/snapshot/Photos.sqlite",
out_dir ".tmp/snap") that prints counts by issue and by a short reason key
(prerelease camera / firmware default / future / filename / gps / exif)
and 3 examples each. Run it and include the output in your report.

Files: photofix/cameras.py, photofix/detect/dates.py, tests/test_detect_dates.py,
scripts/dates_on_snapshot.py. Do not commit.
