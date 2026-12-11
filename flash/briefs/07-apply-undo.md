# Brief 07: `apply` and `undo`

**How to work:** start writing code within your first few steps; don't plan the whole task up front. Keep each file write short (under ~150 lines; add more with further edits) and run `uv run pytest -q` after each piece.

Python project managed by `uv`, package in `src/photofix/`. Read `SPEC.md`
("Hard rules", the `apply`/`undo` parts of "Command-line contract") and the
existing `cli.py`, `findings.py`, `decisions.py`, `asset.py`. Standard library
only; don't install packages or edit `pyproject.toml`.

SAFETY — read twice:
- Never create, change or delete anything under
  `/Volumes/ext1/Photos Library.photoslibrary`. Never run library-mode apply for
  real, and never run `osascript` in tests or while developing: library mode is
  tested only with a fake runner.
- No code path may change a photo unless its finding is `approved` in
  `OUT/decisions.json`. Rejected and undecided findings are never touched.
- Folder-mode apply must refuse any path inside a `*.photoslibrary` directory.
- Never open image files with a file-reading tool.

## Where the mode comes from

`summary.json` has `mode` ("folder" or "library") and `source` (the folder or
library path). `apply` and `undo` read it from there.

## `src/photofix/apply.py`

`plan(out) -> list[dict]`: one change per approved finding with a non-null
`proposed`: `{"finding_id", "asset_id", "path", "issue", "set": {...}}` where
`set` is the proposed dict (`date` and/or `lat`/`lon`). Skip (and list as
skipped, with a reason) approved findings whose `proposed` is null.

Backends, chosen by mode:

**FolderBackend** (exiftool):
- `read(path) -> dict` of the current tag values that a change may touch:
  run `exiftool -json -n -DateTimeOriginal -CreateDate -ModifyDate -OffsetTimeOriginal -OffsetTime -QuickTime:CreateDate -GPSLatitude -GPSLatitudeRef -GPSLongitude -GPSLongitudeRef -GPSPosition -FileModifyDate path`
  (keep the keys exactly as exiftool reports them; absent tags are absent).
- `write(path, set)` with one `exiftool -overwrite_original -P` call:
  - date `"YYYY-MM-DDTHH:MM:SS[±HH:MM]"` -> `-DateTimeOriginal=`, `-CreateDate=`
    (exif format `YYYY:MM:DD HH:MM:SS`), and `-OffsetTimeOriginal=±HH:MM` when the
    offset is given. For videos (`.mov .mp4 .m4v`) also set `-QuickTime:CreateDate=`
    with `-api QuickTimeUTC` (so the local time + offset is converted correctly).
  - lat/lon numbers -> `-GPSLatitude=`, `-GPSLatitudeRef=N|S`, `-GPSLongitude=`,
    `-GPSLongitudeRef=E|W` (absolute values with refs); lat/lon both None ->
    delete them (`-GPSLatitude=` `-GPSLongitude=` `-GPSLatitudeRef=` `-GPSLongitudeRef=` `-GPSPosition=`).
- `restore(path, prior)`: set every tag in `prior` back to its value and delete
  every tag that the change touched but that was absent in `prior`. Then restore
  the file's mtime from `prior["FileModifyDate"]` if present (exiftool `-FileModifyDate=`).

**PhotosBackend** (library mode, via AppleScript; never run for real here):
- Constructed with `runner`, a callable `runner(script: str) -> str` that defaults
  to running `osascript -e script`. Tests pass a fake.
- `read(asset_id)`: script returning the media item's date and location;
  `tell application "Photos" to get {date, location} of media item id "<UUID>"`
  — parse what the fake returns as JSON-ish text; keep it simple: have the script
  build a string `"<ISO date>|<lat>|<lon>"`.
- `write(asset_id, set)`: `set date of media item id "<UUID>" to date "<...>"`
  (build the date with AppleScript `current date` and set year, month, day,
  hours, minutes, seconds to avoid locale parsing), `set location of ... to {lat, lon}`.
- `restore(asset_id, prior)`: write back the prior date/location.
- Never touches files or `Photos.sqlite`.

`apply(out, dry_run=False, backend=None) -> dict` (counts):
1. Load findings, decisions, summary; build the plan.
2. For each change, check its finding is approved *again* right before acting.
3. Idempotent: `OUT/applied.json` maps finding id -> `{"set": ..., "at": ...}`.
   Skip a change already in `applied.json` (count it as `already`).
4. Dry run: print `would set <asset_id>: date A -> B` (and/or location) for each
   change and change nothing: no writes to files, no `undo.jsonl`, no `applied.json`.
5. Otherwise: `prior = backend.read(...)`; append
   `{"finding_id", "asset_id", "path", "prior": prior, "set": set, "at": ISO}` to
   `OUT/undo.jsonl` and flush+fsync *before* calling `backend.write(...)`; then
   record in `applied.json` (atomic write).
6. Print a summary line: `applied N, already M, skipped K (no proposal), failed F`.
   A failure in one change (exiftool error) is reported and the rest continue;
   exit code 1 if any failed.

`undo(out, backend=None) -> dict`: walk `undo.jsonl` in reverse; for each entry
whose finding id is in `applied.json`, `backend.restore(...)` then remove it from
`applied.json`. Undo is idempotent (a second undo does nothing). Keep
`undo.jsonl` as an audit log; mark restored entries by appending
`{"undone": finding_id, "at": ...}` lines, and skip those on the next undo.
If a finding was applied twice across runs, restore the *earliest* prior value.

## CLI

`./photofix apply --out DIR [--dry-run]` and `./photofix undo --out DIR`.
Library mode: `apply` without `--dry-run` must additionally require the flag
`--library-write` (print an explanation and exit 2 without it). There is no flag
that approves findings from `apply`.

## Tests: `tests/test_apply.py`

Use real JPEGs made with `tests/fixturegen.make_photo` in `tmp_path`, a folder-mode
OUT dir produced by calling the analyze CLI on that folder (or a hand-written
`findings.jsonl`/`summary.json`), and decisions recorded with `decisions.record`.
Cover:
- dry-run prints the change and leaves the file byte-identical (compare sha1) and
  creates no `undo.jsonl`/`applied.json`;
- apply changes only approved findings: an undecided and a rejected finding's files
  stay byte-identical;
- the new DateTimeOriginal/GPS values read back with exiftool are the proposed ones;
- a second apply changes nothing (`already` count, file sha1 unchanged);
- undo restores the original tag values (DateTimeOriginal, GPS absent again);
  a second undo does nothing;
- clearing a location (proposed lat/lon None) removes GPS tags; undo brings them back;
- a folder whose path contains `.photoslibrary` is refused;
- library mode with a fake runner: approved finding -> the fake receives a script
  containing the UUID; unapproved -> no script; `apply` CLI in library mode without
  `--library-write` exits 2 and the fake receives nothing.

## Done when

`uv run pytest -q` passes (all tests, old and new). Report what you built and the
final test summary line.

## Don'ts

- Don't run `osascript`. Don't touch any `.photoslibrary`.
- Don't change detectors, review, `Asset`, or the findings format.
- Don't install packages; don't write outside this repo and temp dirs.
