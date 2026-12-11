# B7 apply / undo

Goal: `apply` (only approved findings, undo log first, idempotent,
dry-run) and `undo`, with two backends.

Files you own: `photofix/apply.py`, `tests/test_apply.py`.

Inputs in OUT: `findings.jsonl` (see SPEC.md), `decisions.json` via
`photofix/decisions.py` (`approved_ids`), `summary.json` which contains
`"mode": "folder"|"library"` and `"root"` (folder path or library path).

API:
- `run_apply(out_dir, dry_run=False, backend=None) -> int`
- `run_undo(out_dir, dry_run=False, backend=None) -> int`
- Backend protocol: `read(finding) -> dict` (current values of the fields
  in finding.proposed), `write(finding, values: dict)`.
  - `FolderBackend(root)`: uses exiftool. Dates: write DateTimeOriginal,
    CreateDate (and OffsetTimeOriginal/OffsetTime when the proposed ISO has an
    offset; for videos also QuickTime:CreateDate in UTC with
    `-api QuickTimeUTC`). Location: GPSLatitude/GPSLatitudeRef/GPSLongitude/
    GPSLongitudeRef (or delete GPS tags when proposed lat/lon are None).
    `-overwrite_original -P`. read() returns the raw prior tag values needed
    to restore exactly, including absent tags (restore = delete them).
    Paths must be inside root (resolve and check; refuse otherwise).
  - `LibraryBackend(library_path, runner=None)`: AppleScript via
    `osascript` to Photos: `tell application "Photos" to set date of
    media item id "<uuid>/L0/001" to date "..."` (build the date with
    AppleScript `current date` + set year/month/day/time to avoid locale
    parsing) and `set location of media item id ... to {lat, lon}`. read()
    gets current date/location the same way. `runner` is injectable
    (default subprocess osascript) so tests never talk to Photos. Never
    writes files or Photos.sqlite. In this contest it is never run for real.
- Apply rules:
  - Only findings whose id is in approved_ids AND whose `proposed` is not
    null. Findings with proposed null are reported as "approved but nothing to
    apply".
  - If several approved findings change the same field of the same asset,
    apply the highest-confidence one and report the others as conflicts.
  - Before each write, append the prior values to `OUT/undo.jsonl`
    ({"finding_id","asset_id","path","prior":{...},"new":{...},"at"}) and
    fsync; then write; then append the finding id to `OUT/applied.jsonl`.
  - Idempotent: a finding already in applied.jsonl (and not since undone)
    is skipped, so a second apply changes nothing.
  - `--dry-run` prints "WOULD CHANGE <asset_id>: date X -> Y" lines and
    touches no file in OUT or the photos (no undo log either).
  - Print a summary: applied / skipped / conflicts / errors.
- Undo: walk undo.jsonl in reverse; for entries not yet undone, write the
  prior values back, record in `OUT/undone.jsonl`, and drop them from the
  applied set so apply could re-run. Idempotent.

Tests (exiftool-backed ones skip if exiftool or magick is absent): make tiny
JPEGs in tmp_path with magick + exiftool, write findings.jsonl /
summary.json / decisions via `decisions.record`; check: unapproved findings
untouched; approved date + location applied and visible via exiftool;
dry-run changes nothing (compare file bytes and OUT listing); second apply
changes nothing; undo restores the exact prior tags including absence;
LibraryBackend generates the expected AppleScript with a fake runner;
path outside root refused.

Done when: `uv run pytest -q tests/test_apply.py` passes.
