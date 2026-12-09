# Task T7: `apply` and `undo`

## Goal

`./photofix apply --out DIR [--dry-run]` changes only findings the user
approved in `review`, logging every prior value first; `./photofix undo --out DIR`
restores them. Folder mode writes file metadata with exiftool. Library mode
goes through Photos' AppleScript interface via an injectable runner (it is
tested only with a fake runner and dry-run; it must never be run for real in
this project).

## Read first

`SPEC.md` (hard rules, apply/undo bullets), `DESIGN.md` (output dir table),
`src/photofix/review.py` (`approved_ids`), `findings.py`, `model.py`,
`exif.py`, `cli.py`, `tests/fixtures.py`.

## `src/photofix/apply.py`

- `plan(out_dir) -> list[Finding]`: approved findings (by `review.approved_ids`)
  with a non-null `proposed`, not already in `applied.json`. Findings that
  are approved but have `proposed: null` are reported as skipped.
- Mode comes from `summary.json` (`"folder"` or `"library"`).
- `apply(out_dir, dry_run=False, backend=None) -> dict` with counts
  `{"applied": n, "skipped": n, "already": n, "failed": n}`.
  - For each planned finding: `prior = backend.read(finding)`;
    `changes = backend.changes(finding, prior)` (dict of field -> new value);
    if `changes` is empty (already at the proposed value) -> mark applied,
    count "already". Dry run: print
    `would change <asset_id>: DateTimeOriginal '2000:01:01 00:00:00' -> '2015:06:01 10:01:00'`
    per field and change nothing at all (no undo.jsonl, no applied.json, no
    file writes). Real run: append `{"id", "asset_id", "path", "prior", "new", "at"}`
    to `undo.jsonl`, flush + `os.fsync`, THEN `backend.write(finding, changes)`,
    then add the id to `applied.json` (atomic write). A failing write is
    counted "failed", printed, and the id is not marked applied.
  - Running apply twice changes nothing the second time.
- `undo(out_dir, dry_run=False, backend=None) -> dict`: for every id in
  `applied.json`, take its latest `undo.jsonl` entry and `backend.restore(entry)`
  (in reverse order of application), remove the id from `applied.json`, and
  append `{"id", "undone": true, "at"}` to `undo.jsonl`. Running undo twice
  is harmless.

### Folder backend (`FolderBackend(root)`)

- Safety: refuse (raise) any path that is not inside `root` (resolve both)
  or that contains `.photoslibrary` anywhere in it.
- `read(f)`: `exiftool -json -n` for the tags below; return a dict of tag ->
  value or None.
- Photos (non-video): date fields `DateTimeOriginal`, `CreateDate`,
  `OffsetTimeOriginal`; location fields `GPSLatitude`, `GPSLatitudeRef`,
  `GPSLongitude`, `GPSLongitudeRef`.
- Videos (mov mp4 m4v 3gp): date fields `QuickTime:CreateDate` written with
  `-api QuickTimeUTC=1` as `YYYY:MM:DD HH:MM:SS+hh:mm` when the offset is
  known; location `Keys:GPSCoordinates` as `"lat, lon"`.
- `changes(f, prior)`: from `f.proposed` — date `"2015-06-01T10:01:00+02:00"`
  -> `DateTimeOriginal`/`CreateDate` `"2015:06:01 10:01:00"` and
  `OffsetTimeOriginal "+02:00"` (only if the proposal has an offset); lat/lon
  -> the GPS tags with refs from the sign and absolute values. Leave out
  fields whose prior already equals the new value (compare numerically for
  GPS, tolerance 1e-6).
- `write(f, changes)`: one `exiftool -overwrite_original -n` call with
  `-TAG=VALUE` args on that one file; check the exit code.
- `restore(entry)`: write `prior` back; a prior of None deletes the tag
  (`-TAG=`).

### Library backend (`PhotosBackend(runner=run_osascript)`)

- `run_osascript(script: str) -> str` runs `osascript -e`; tests replace it.
- Media item reference: `media item id "<UUID>/L0/001"` inside
  `tell application "Photos"`.
- `read(f)`: script returning date as `yyyy-mm-ddThh:mm:ss` (build it from
  the date's year/month/day/hours/minutes/seconds inside AppleScript) and
  `location` (a `{lat, lon}` list or missing value); parse it.
- `changes(f, prior)`: `date` (naive local wall time, the proposal's offset
  dropped: Photos takes the Mac's local time; note this in a comment) and/or
  `location` `[lat, lon]`.
- `write`: date via `set d to current date` then set `year`, `month`,
  `day`, `hours`, `minutes`, `seconds` of `d` (set day to 1 first to avoid
  month rollover), then `set date of m to d`; location via
  `set location of m to {lat, lon}`. Never touch the database or originals
  directly.
- `restore(entry)`: same scripts with the prior values (a missing location
  cannot be cleared through AppleScript: print a warning and leave it).
- Validate the UUID with a regex (`^[0-9A-F-]{36}$`, case-insensitive)
  before putting it in a script.

## `src/photofix/cli.py`

Replace the `apply` and `undo` stubs. `apply --out DIR [--dry-run]`,
`undo --out DIR [--dry-run]`. Print counts at the end; exit 0, or 1 if any
failed. Build the backend from summary.json: folder -> `FolderBackend(source)`,
library -> `PhotosBackend()`.

## Tests: `tests/test_apply.py`

Use `tests/fixtures.make_image` in `tmp_path`, write findings/assets/summary
with the `findings` writers (or run `analyze.run_analyze` on the fixture
folder), record decisions with `review.record`.
- Nothing approved -> apply changes no file (compare bytes) and writes no undo log.
- Rejected finding is not applied; approved one is.
- Approved date finding: file's DateTimeOriginal becomes the proposal;
  undo.jsonl has the prior value; second apply -> nothing changes (file
  bytes identical, counts "already" or zero planned).
- Approved location finding on a 0,0 photo: GPS becomes the proposal; undo
  restores 0,0. Approved location on a photo with no GPS: undo removes the
  GPS tags again.
- `--dry-run` via `cli.main`: prints "would change", file bytes and DIR
  listing unchanged.
- Undo restores the original DateTimeOriginal; undo twice is harmless.
- FolderBackend refuses a path outside root and a path containing `.photoslibrary`.
- PhotosBackend with a fake runner: records the scripts; apply on an approved
  library finding sends a script containing `media item id "<UUID>/L0/001"`
  and `set date of`; an invalid UUID raises; no real osascript is ever run
  in tests.

## Done when

`uv run pytest -q` passes in full. Put the output in your report.

## Don't

- No code path may write without the finding being approved in
  decisions.json. No "approve all" flag in apply.
- Never run osascript for real, never talk to Photos.app.
- Never read or write under `/Volumes/ext1/Photos Library.photoslibrary` or `../data`.
- No third-party packages, no network, no git commands that change state.
