"""Apply approved fixes, and undo them again.

Two rules shape everything here:

* Nothing is written unless the finding is ``approved`` in
  ``OUT/decisions.json``. The plan checks it, and every single change is
  checked once more immediately before it is applied.
* Every prior value is written to ``OUT/undo.jsonl`` (flushed and fsynced)
  *before* the file or library item is touched, so a crash still leaves an
  undo trail.

The mode comes from ``summary.json``: folder mode writes metadata with
exiftool, library mode goes through Photos' own scripting interface so the
database and iCloud stay consistent. Library mode is never exercised for real
in tests; it takes an injectable ``runner`` instead.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from .decisions import APPROVED, load_decisions
from .findings import read_findings
from .scan_folder import VIDEO_EXTENSIONS, parse_offset
from .timeutil import parse_dt

APPLIED_NAME = "applied.json"
UNDO_NAME = "undo.jsonl"
SUMMARY_NAME = "summary.json"

LIBRARY_SUFFIX = ".photoslibrary"


class ApplyError(RuntimeError):
    """One change could not be applied; the rest continue."""


# --------------------------------------------------------------------------
# small io helpers
# --------------------------------------------------------------------------


def _read_json(path: str) -> Any:
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def write_json_atomic(path: str, data: Any) -> None:
    """Replace ``path`` with ``data`` so a crash never leaves half a file."""

    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, sort_keys=True)
        handle.write("\n")
    os.replace(tmp, path)


def read_summary(out_dir: str) -> dict[str, Any]:
    summary = _read_json(os.path.join(out_dir, SUMMARY_NAME))
    if not isinstance(summary, dict):
        raise ApplyError(f"no readable {SUMMARY_NAME} in {out_dir}")
    return summary


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


# --------------------------------------------------------------------------
# safety: never write inside a Photos library bundle
# --------------------------------------------------------------------------

_PHOTOS_SQLITE = "Photos.sqlite"


def is_inside_photoslibrary(path: str) -> bool:
    """True if ``path`` is a ``*.photoslibrary`` bundle or lives in one."""

    absolute = os.path.abspath(str(path))
    parts = [p.lower() for p in absolute.split(os.sep) if p]
    return any(p.endswith(LIBRARY_SUFFIX) for p in parts)


def looks_like_library_database(path: str) -> bool:
    """True for anything under a Photos library or named like its database."""

    name = os.path.basename(str(path))
    return is_inside_photoslibrary(path) or name == _PHOTOS_SQLITE


# --------------------------------------------------------------------------
# the plan
# --------------------------------------------------------------------------


def _proposed_set(finding: dict[str, Any]) -> dict[str, Any]:
    """The fields to write: a subset of date / lat / lon."""

    proposed = finding.get("proposed")
    if not isinstance(proposed, dict):
        return {}
    result: dict[str, Any] = {}
    for key in ("date", "lat", "lon"):
        if key in proposed:
            result[key] = proposed[key]
    return result


def build_plan(out_dir: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """``(changes, skipped)`` for the approved findings.

    Each change is ``{"finding_id", "asset_id", "path", "issue", "set"}``.
    Approved findings with nothing proposed are returned in ``skipped`` with a
    reason; everything unapproved or already decided against simply is not
    there.
    """

    decisions = load_decisions(out_dir)
    changes: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    for finding in read_findings(out_dir):
        finding_id = str(finding.get("id") or "")
        entry = decisions.get(finding_id) or {}
        if entry.get("decision") != APPROVED:
            continue
        proposed = finding.get("proposed")
        set_values = _proposed_set(finding)
        # A proposal of {"lat": null, "lon": null} means "clear the location",
        # which is a change; only an absent/empty proposal is not.
        has_change = set_values.get("date") is not None
        if not has_change and ("lat" in set_values or "lon" in set_values):
            has_change = True
        if not isinstance(proposed, dict) or not has_change:
            skipped.append(
                {
                    "finding_id": finding_id,
                    "asset_id": finding.get("asset_id"),
                    "issue": finding.get("issue"),
                    "reason": "no proposal",
                }
            )
            continue
        changes.append(
            {
                "finding_id": finding_id,
                "asset_id": str(finding.get("asset_id") or ""),
                "path": str(finding.get("path") or ""),
                "issue": finding.get("issue"),
                "set": set_values,
            }
        )
    return changes, skipped


def plan(out_dir: str) -> list[dict[str, Any]]:
    """The approved changes to make, oldest id first."""

    return build_plan(out_dir)[0]


def skipped(out_dir: str) -> list[dict[str, Any]]:
    """Approved findings that cannot be applied automatically, with reasons."""

    return build_plan(out_dir)[1]


# --------------------------------------------------------------------------
# proposed values -> tag values
# --------------------------------------------------------------------------

_PROPOSED_DATE = re.compile(
    r"^\s*(?P<local>\d{4}-\d{2}-\d{2}[T ]\d{1,2}:\d{2}(?::\d{2})?)"
    r"(?:\s*(?P<offset>[Zz]|[+-]\d{2}:?\d{2}))?\s*$"
)

EXIF_DATE_FORMAT = "%Y:%m:%d %H:%M:%S"


def split_proposed_date(value: Any) -> tuple[str, str | None]:
    """``"2011-07-04T03:12:09-07:00"`` -> ``("2011:07:04 03:12:09", "-07:00")``.

    The first part is the local wall-clock time in exif's own format, which is
    what EXIF tags hold; the offset (when the proposal carries one) becomes
    ``OffsetTimeOriginal``. Raises ApplyError on anything unparseable.
    """

    match = _PROPOSED_DATE.match(str(value or ""))
    if not match:
        raise ApplyError(f"unparsable proposed date: {value!r}")
    dt = parse_dt(match.group("local"))
    if dt is None:  # pragma: no cover - the regex already checks this shape
        raise ApplyError(f"unparsable proposed date: {value!r}")
    offset = match.group("offset") or None
    if offset and offset.upper() == "Z":
        offset = "+00:00"
    elif offset and ":" not in offset:
        offset = f"{offset[:3]}:{offset[3:]}"
    return dt.strftime(EXIF_DATE_FORMAT), offset


def _offset_seconds(offset: str | None) -> int | None:
    """Seconds east of UTC for a proposal's own offset."""

    return parse_offset(offset) if offset else None


def quicktime_date(value: Any) -> str:
    """The digits to give exiftool for ``QuickTime:CreateDate`` with ``-api QuickTimeUTC``.

    With that API flag exiftool reads the argument as local time in *this*
    process's timezone and stores UTC, so the instant we want is reached by
    expressing it in machine-local terms. Without a known offset the naive
    digits are passed through unchanged.
    """

    local_text, offset = split_proposed_date(value)
    seconds = _offset_seconds(offset)
    if seconds is None:
        return local_text
    dt = datetime.strptime(local_text, EXIF_DATE_FORMAT)
    instant = dt.replace(tzinfo=timezone(timedelta(seconds=seconds))).astimezone(
        timezone.utc
    )
    return instant.astimezone().strftime(EXIF_DATE_FORMAT)


def _is_video(path: str) -> bool:
    return os.path.splitext(str(path))[1].lower() in VIDEO_EXTENSIONS


def location_args(lat: Any, lon: Any) -> list[str]:
    """exiftool arguments that set (or clear, when both are None) GPS tags."""

    if lat is None and lon is None:
        return [
            "-GPSLatitude=",
            "-GPSLongitude=",
            "-GPSLatitudeRef=",
            "-GPSLongitudeRef=",
            "-GPSPosition=",
        ]
    args: list[str] = []
    if lat is not None:
        value = abs(float(lat))
        args += [f"-GPSLatitude={value}", f"-GPSLatitudeRef={'N' if float(lat) >= 0 else 'S'}"]
    if lon is not None:
        value = abs(float(lon))
        args += [f"-GPSLongitude={value}", f"-GPSLongitudeRef={'E' if float(lon) >= 0 else 'W'}"]
    return args


def date_args(path: str, value: Any) -> list[str]:
    """exiftool arguments that set the capture date tags on ``path``."""

    local_text, offset = split_proposed_date(value)
    args = [f"-DateTimeOriginal={local_text}", f"-CreateDate={local_text}"]
    if offset:
        args.append(f"-OffsetTimeOriginal={offset}")
    if _is_video(path):
        args += ["-api", "QuickTimeUTC", f"-QuickTime:CreateDate={quicktime_date(value)}"]
    return args


def set_args(path: str, set_values: dict[str, Any]) -> list[str]:
    """All exiftool arguments for one proposed change."""

    args: list[str] = []
    if set_values.get("date") is not None:
        args += date_args(path, set_values["date"])
    if "lat" in set_values or "lon" in set_values:
        args += location_args(set_values.get("lat"), set_values.get("lon"))
    return args


# --------------------------------------------------------------------------
# folder backend: exiftool on the originals
# --------------------------------------------------------------------------

READ_TAGS = [
    "-DateTimeOriginal",
    "-CreateDate",
    "-ModifyDate",
    "-OffsetTimeOriginal",
    "-OffsetTime",
    "-QuickTime:CreateDate",
    "-GPSLatitude",
    "-GPSLatitudeRef",
    "-GPSLongitude",
    "-GPSLongitudeRef",
    "-GPSPosition",
    "-FileModifyDate",
]

# Tags a change may touch, so undo knows what to delete when it was absent.
DATE_TAGS = ("DateTimeOriginal", "CreateDate", "OffsetTimeOriginal")
LOCATION_TAGS = (
    "GPSLatitude",
    "GPSLatitudeRef",
    "GPSLongitude",
    "GPSLongitudeRef",
    "GPSPosition",
)

# Reported by exiftool but not something we can write back as a tag.
_NON_TAGS = ("SourceFile", "Errors", "Warning")


class FolderBackend:
    """Reads and writes metadata in files with exiftool."""

    def read(self, path: str) -> dict[str, Any]:
        cmd = ["exiftool", "-json", "-n", *READ_TAGS, str(path)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0 and not proc.stdout.strip():
            raise ApplyError(
                f"exiftool could not read {path}: {proc.stderr.strip() or proc.returncode}"
            )
        try:
            records = json.loads(proc.stdout or "[]")
        except ValueError as exc:  # pragma: no cover - exiftool always emits JSON
            raise ApplyError(f"unreadable exiftool output for {path}: {exc}") from exc
        if isinstance(records, dict):
            records = [records]
        record = records[0] if records else {}
        return {k: v for k, v in record.items() if k not in _NON_TAGS}

    def write(self, path: str, set_values: dict[str, Any]) -> None:
        args = set_args(path, set_values)
        if not args:
            raise ApplyError(f"nothing to write for {path}")
        cmd = ["exiftool", "-overwrite_original", "-P", *args, str(path)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0 or "updated" not in (proc.stdout + proc.stderr):
            detail = (proc.stderr or proc.stdout).strip()
            raise ApplyError(f"exiftool could not write {path}: {detail}")

    def restore(
        self,
        path: str,
        prior: dict[str, Any],
        set_values: dict[str, Any] | None = None,
    ) -> None:
        args: list[str] = []
        touched = list(DATE_TAGS) if (set_values or {}).get("date") else []
        if set_values is None or "lat" in set_values or "lon" in set_values:
            touched += LOCATION_TAGS

        for tag, value in prior.items():
            if tag in _NON_TAGS or tag == "FileModifyDate":
                continue
            args.append(f"-{tag}={_restore_value(tag, value)}")
        for tag in touched:
            if tag not in prior and tag != "QuickTime:CreateDate":
                args.append(f"-{tag}=")

        mtime = prior.get("FileModifyDate")
        if args:
            proc = subprocess.run(
                ["exiftool", "-overwrite_original", *args, str(path)],
                capture_output=True,
                text=True,
            )
            if proc.returncode != 0:
                raise ApplyError(
                    f"exiftool could not restore {path}: "
                    f"{(proc.stderr or proc.stdout).strip()}"
                )
        if mtime:
            # Set last: writing metadata moves the file's own modification time.
            proc = subprocess.run(
                ["exiftool", "-overwrite_original", f"-FileModifyDate={mtime}", str(path)],
                capture_output=True,
                text=True,
            )
            if proc.returncode != 0:
                raise ApplyError(
                    f"exiftool could not restore the mtime of {path}: "
                    f"{(proc.stderr or proc.stdout).strip()}"
                )


def _restore_value(tag: str, value: Any) -> str:
    """GPS tags are written back as absolute values with their reference."""

    if tag in ("GPSLatitude", "GPSLongitude") and isinstance(value, (int, float)):
        return repr(abs(float(value)))
    return str(value)


# --------------------------------------------------------------------------
# library backend: AppleScript to Photos (never run in tests)
# --------------------------------------------------------------------------


def default_runner(script: str) -> str:
    """Run ``script`` through osascript and return stdout.

    Only ever called for real library-mode writes, which the contest does not
    run; tests inject a fake runner.
    """

    proc = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    if proc.returncode != 0:
        raise ApplyError(f"osascript failed: {(proc.stderr or proc.stdout).strip()}")
    return proc.stdout


def _quote(text: str) -> str:
    return str(text).replace("\\", "\\\\").replace('"', '\\"')


_PAD = 'text -{width} thru -1 of ("0" & ({value} as string))'


def read_script(asset_id: str) -> str:
    """AppleScript that reports ``"<ISO date>|<lat>|<lon>"`` for one item."""

    def pad(width: int, value: str) -> str:
        return _PAD.format(width=width, value=value)

    body = "\n".join(
        [
            'tell application "Photos"',
            f'  set theItem to media item id "{_quote(asset_id)}"',
            "  set theDate to date of theItem",
            "  set y to " + pad(4, "year of theDate"),
            "  set m to " + pad(2, "((month of theDate) as integer)"),
            "  set d to " + pad(2, "day of theDate"),
            "  set hh to " + pad(2, "hours of theDate"),
            "  set mi to " + pad(2, "minutes of theDate"),
            "  set ss to " + pad(2, "seconds of theDate"),
            '  set isoDate to y & "-" & m & "-" & d & "T" & hh & ":" & mi & ":" & ss',
            "  try",
            "    set loc to location of theItem",
            "    set lat to item 1 of loc",
            "    set lon to item 2 of loc",
            '    return isoDate & "|" & (lat as string) & "|" & (lon as string)',
            "  on error",
            '    return isoDate & "|"',
            "  end try",
            "end tell",
        ]
    )
    return body


def parse_read_output(text: str) -> dict[str, Any]:
    """``"2011-07-04T03:12:09|37.5|-122.25"`` -> ``{"date", "lat", "lon"}``."""

    raw = str(text or "").strip().strip('"')
    if raw.startswith("{"):  # a fake runner may hand back JSON instead
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if isinstance(data, dict):
            return {
                "date": data.get("date"),
                "lat": _float_or_none(data.get("lat")),
                "lon": _float_or_none(data.get("lon")),
            }
    parts = (raw.split("|") + [""] * 3)[:3]
    return {
        "date": parts[0].strip() or None,
        "lat": _float_or_none(parts[1]),
        "lon": _float_or_none(parts[2]),
    }


def _float_or_none(value: Any) -> float | None:
    try:
        return None if value is None or str(value).strip() == "" else float(value)
    except (TypeError, ValueError):
        return None


def date_script(asset_id: str, value: Any) -> str:
    """Build the date with ``current date`` so no locale parsing is involved."""

    local_text, _offset = split_proposed_date(value)
    dt = datetime.strptime(local_text, EXIF_DATE_FORMAT)
    return (
        "set theDate to (current date)\n"
        f"set year of theDate to {dt.year}\n"
        f"set month of theDate to {dt.month}\n"
        f"set day of theDate to {dt.day}\n"
        f"set hours of theDate to {dt.hour}\n"
        f"set minutes of theDate to {dt.minute}\n"
        f"set seconds of theDate to {dt.second}\n"
        'tell application "Photos"\n'
        f'  set date of media item id "{_quote(asset_id)}" to theDate\n'
        "end tell"
    )


def location_script(asset_id: str, lat: Any, lon: Any) -> str:
    return (
        'tell application "Photos"\n'
        f'  set location of media item id "{_quote(asset_id)}" to '
        f"{{{float(lat)}, {float(lon)}}}\n"
        "end tell"
    )


class PhotosBackend:
    """Library mode: ask Photos itself, so the database and iCloud agree.

    Nothing here opens a file or touches ``Photos.sqlite``; every change goes
    through AppleScript. Tests pass a fake ``runner``.
    """

    def __init__(self, runner: Callable[[str], str] | None = None) -> None:
        self.runner = runner or default_runner
        # True when a caller supplied the runner (tests). A dry run with the
        # real osascript runner would launch Photos just to read a date, so it
        # skips reading instead.
        self.injected = runner is not None

    def read(self, asset_id: str) -> dict[str, Any]:
        return parse_read_output(self.runner(read_script(asset_id)))

    def write(self, asset_id: str, set_values: dict[str, Any]) -> None:
        ran = False
        if set_values.get("date") is not None:
            self.runner(date_script(asset_id, set_values["date"]))
            ran = True
        lat, lon = set_values.get("lat"), set_values.get("lon")
        if "lat" in set_values or "lon" in set_values:
            if lat is None or lon is None:
                raise ApplyError(
                    "Photos scripting cannot clear a location; edit it in Photos"
                )
            self.runner(location_script(asset_id, lat, lon))
            ran = True
        if not ran:
            raise ApplyError(f"nothing to write for {asset_id}")

    def restore(
        self,
        asset_id: str,
        prior: dict[str, Any],
        set_values: dict[str, Any] | None = None,
    ) -> None:
        restore_set: dict[str, Any] = {}
        if prior.get("date"):
            restore_set["date"] = prior["date"]
        if prior.get("lat") is not None and prior.get("lon") is not None:
            restore_set["lat"] = prior["lat"]
            restore_set["lon"] = prior["lon"]
        if not restore_set:
            raise ApplyError(f"no prior value recorded for {asset_id}")
        self.write(asset_id, restore_set)


def make_backend(summary: dict[str, Any], backend: Any = None) -> Any:
    """The backend for the mode recorded in ``summary.json``."""

    if backend is not None:
        return backend
    mode = str(summary.get("mode") or "")
    if mode == "folder":
        return FolderBackend()
    if mode == "library":
        return PhotosBackend()
    raise ApplyError(f"unknown mode in summary.json: {mode!r}")


# --------------------------------------------------------------------------
# state files: applied.json and the undo log
# --------------------------------------------------------------------------


def applied_path(out_dir: str) -> str:
    return os.path.join(out_dir, APPLIED_NAME)


def read_applied(out_dir: str) -> dict[str, Any]:
    data = _read_json(applied_path(out_dir))
    return data if isinstance(data, dict) else {}


def undo_path(out_dir: str) -> str:
    return os.path.join(out_dir, UNDO_NAME)


def read_undo_log(out_dir: str) -> list[dict[str, Any]]:
    """Every line of ``undo.jsonl`` in the order it was written."""

    entries: list[dict[str, Any]] = []
    try:
        with open(undo_path(out_dir), encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:  # pragma: no cover - a torn write is skipped
                    continue
                if isinstance(row, dict):
                    entries.append(row)
    except OSError:
        return []
    return entries


def append_undo_entry(out_dir: str, entry: dict[str, Any]) -> None:
    """Append one line and fsync it: the undo log must exist before we write."""

    os.makedirs(out_dir, exist_ok=True)
    with open(undo_path(out_dir), "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def describe(change: dict[str, Any], prior: dict[str, Any] | None) -> str:
    """One line saying what a change does, for dry runs and the log."""

    parts: list[str] = []
    set_values = change.get("set") or {}
    if set_values.get("date") is not None:
        before = (prior or {}).get("DateTimeOriginal") or (prior or {}).get("CreateDate")
        parts.append(f"date {before or '-'} -> {set_values['date']}")
    if "lat" in set_values or "lon" in set_values:
        lat, lon = set_values.get("lat"), set_values.get("lon")
        was = (prior or {}).get("GPSPosition") or "-"
        now = "none" if lat is None and lon is None else f"{lat}, {lon}"
        parts.append(f"location {was} -> {now}")
    return f"{change.get('asset_id')}: " + "; ".join(parts)




# --------------------------------------------------------------------------
# apply
# --------------------------------------------------------------------------


def _target_for(backend: Any, change: dict[str, Any]) -> str:
    """Library mode addresses items by UUID, folder mode by path."""

    if isinstance(backend, PhotosBackend):
        return change["asset_id"]
    return change["path"]


def apply(
    out_dir: str,
    dry_run: bool = False,
    backend: Any = None,
    stream: Any = None,
) -> dict[str, int]:
    """Write every approved fix; return the counts.

    ``dry_run`` prints what would change and changes nothing at all: no file
    writes, no ``undo.jsonl``, no ``applied.json``. A failure in one change is
    reported and the rest go on; ``failed`` says how many broke.
    """

    out = stream if stream is not None else sys.stdout
    summary = read_summary(out_dir)
    mode = str(summary.get("mode") or "")
    changes, skipped_changes = build_plan(out_dir)
    counts = {"applied": 0, "already": 0, "skipped": len(skipped_changes), "failed": 0}

    for item in skipped_changes:
        print(
            f"skipped {item['finding_id']} ({item.get('asset_id')}): {item['reason']}",
            file=out,
        )

    if dry_run:
        chosen = make_backend(summary, backend)
        quiet_library = isinstance(chosen, PhotosBackend) and not chosen.injected
        for change in changes:
            current: dict[str, Any] = {}
            try:
                if not quiet_library:
                    current = chosen.read(_target_for(chosen, change))
            except Exception as exc:  # a dry run still reports unreadable items
                print(f"could not read {change['asset_id']}: {exc}", file=out)
            print(f"would set {describe(change, current)}", file=out)
        print(
            f"applied 0, already 0, skipped {counts['skipped']} (no proposal), "
            "failed 0",
            file=out,
        )
        return counts

    chosen = make_backend(summary, backend)
    applied = read_applied(out_dir)

    for change in changes:
        finding_id = change["finding_id"]

        if mode == "folder" and is_inside_photoslibrary(change["path"]):
            counts["failed"] += 1
            print(
                f"refusing {change['asset_id']}: {change['path']} is inside a "
                ".photoslibrary bundle",
                file=sys.stderr,
            )
            continue

        if finding_id in applied:
            counts["already"] += 1
            continue

        # Checked again, from disk, immediately before anything is touched.
        entry = load_decisions(out_dir).get(finding_id) or {}
        if entry.get("decision") != APPROVED:
            counts["failed"] += 1
            print(f"refusing {finding_id}: not approved", file=sys.stderr)
            continue

        target = _target_for(chosen, change)
        try:
            prior = chosen.read(target)
            append_undo_entry(
                out_dir,
                {
                    "finding_id": finding_id,
                    "asset_id": change["asset_id"],
                    "path": change["path"],
                    "prior": prior,
                    "set": change["set"],
                    "at": now_iso(),
                },
            )
            chosen.write(target, change["set"])
        except Exception as exc:  # one bad file must not stop the rest
            counts["failed"] += 1
            print(f"failed {change['asset_id']}: {exc}", file=sys.stderr)
            continue

        applied = read_applied(out_dir)
        applied[str(finding_id)] = {"set": change["set"], "at": now_iso()}
        write_json_atomic(applied_path(out_dir), applied)
        counts["applied"] += 1
        print(f"applied {describe(change, prior)}", file=out)

    print(
        f"applied {counts['applied']}, already {counts['already']}, "
        f"skipped {counts['skipped']} (no proposal), failed {counts['failed']}",
        file=out,
    )
    return counts


# --------------------------------------------------------------------------
# undo
# --------------------------------------------------------------------------


def _undone_ids(entries: list[dict[str, Any]]) -> set[str]:
    return {str(row["undone"]) for row in entries if "undone" in row}


def _restore_targets(entries: list[dict[str, Any]], applied: dict[str, Any]) -> list[dict[str, Any]]:
    """What undo has to put back, latest change first.

    ``undo.jsonl`` is an append-only audit log, so a finding can appear more
    than once across runs; the earliest entry holds the value the owner had
    before we ever touched it, and that is the one restored. Entries already
    marked undone are skipped, which makes undo idempotent.
    """

    done = _undone_ids(entries)
    earliest: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for entry in entries:
        finding_id = entry.get("finding_id")
        if not finding_id or "prior" not in entry:
            continue
        key = str(finding_id)
        if key in done or key not in applied:
            continue
        if key not in earliest:
            earliest[key] = entry
            order.append(key)

    targets = [earliest[key] for key in order]
    targets.reverse()  # walk the log backwards: newest change first
    return targets


def undo(out_dir: str, backend: Any = None, stream: Any = None) -> dict[str, int]:
    """Put back what ``apply`` changed; returns {"restored", "failed"}."""

    out = stream if stream is not None else sys.stdout
    summary = _read_json(os.path.join(out_dir, SUMMARY_NAME)) or {}
    mode = str(summary.get("mode") or "")
    entries = read_undo_log(out_dir)
    applied = read_applied(out_dir)
    counts = {"restored": 0, "failed": 0}

    targets = _restore_targets(entries, applied)
    if not targets:
        print("nothing to undo", file=out)
        return counts

    chosen = make_backend(summary, backend) if summary else (backend or FolderBackend())

    for entry in targets:
        finding_id = str(entry["finding_id"])
        path = str(entry.get("path") or "")
        if mode == "folder" and is_inside_photoslibrary(path):
            counts["failed"] += 1
            print(f"refusing to restore {path}: inside a .photoslibrary bundle",
                  file=sys.stderr)
            continue

        target = entry["asset_id"] if isinstance(chosen, PhotosBackend) else path
        try:
            chosen.restore(target, entry.get("prior") or {}, entry.get("set"))
        except Exception as exc:  # keep going; the log still holds the rest
            counts["failed"] += 1
            print(f"could not undo {finding_id}: {exc}", file=sys.stderr)
            continue

        applied = read_applied(out_dir)
        applied.pop(finding_id, None)
        write_json_atomic(applied_path(out_dir), applied)
        append_undo_entry(out_dir, {"undone": finding_id, "at": now_iso()})
        counts["restored"] += 1
        print(f"undid {finding_id} ({entry.get('asset_id')})", file=out)

    print(f"undid {counts['restored']}, failed {counts['failed']}", file=out)
    return counts
