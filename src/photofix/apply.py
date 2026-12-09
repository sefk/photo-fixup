"""Apply approved repairs, and undo them.

Safety: nothing here writes to a media file unless the finding's id is marked
approved in `DIR/decisions.json` (see `review.approved_ids`). Every prior
value is appended to `DIR/undo.jsonl` (flushed and fsynced) *before* the
write happens, and the finding id is added to `DIR/applied.json` after a
successful write.

Two backends:

- `FolderBackend`: folder mode, exiftool writes the file metadata.
- `PhotosBackend`: library mode, AppleScript through Photos' own interface.
  Tested only with a fake runner and dry-runs; never run for real here.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from photofix import review
from photofix.findings import read_findings
from photofix.model import Finding, parse_exif_datetime, parse_offset

VIDEO_EXT = {"mov", "mp4", "m4v", "3gp"}

_PHOTO_TAGS = (
    "DateTimeOriginal", "CreateDate", "OffsetTimeOriginal",
    "GPSLatitude", "GPSLatitudeRef", "GPSLongitude", "GPSLongitudeRef",
)
_VIDEO_TAGS = ("QuickTime:CreateDate", "Keys:GPSCoordinates")

_GPS_TOL = 1e-6
_UUID_RE = re.compile(r"^[0-9A-F-]{36}$", re.IGNORECASE)


def _is_video(path) -> bool:
    return Path(path).suffix.lower().lstrip(".") in VIDEO_EXT


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


# ------------------------------------------------------------- out dir state

def _load_applied(out_dir) -> list[str]:
    """Finding ids applied and not undone, in application order."""
    path = Path(out_dir) / "applied.json"
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as fh:
        data = json.load(fh)
    return [str(i) for i in data] if isinstance(data, list) else []


def _save_applied(out_dir, ids) -> None:
    """Atomic write of applied.json."""
    path = Path(out_dir) / "applied.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / (path.name + f".tmp{os.getpid()}")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(list(ids), fh, ensure_ascii=False, indent=2)
        fh.write("\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _append_undo(out_dir, entry: dict) -> None:
    """Append one line to undo.jsonl, flushed and fsynced."""
    path = Path(out_dir) / "undo.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def _read_undo(out_dir) -> list[dict]:
    path = Path(out_dir) / "undo.jsonl"
    if not path.exists():
        return []
    entries = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                entries.append(json.loads(line))
    return entries


def _summary(out_dir) -> dict:
    path = Path(out_dir) / "summary.json"
    if not path.exists():
        return {}
    try:
        with path.open(encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


# ------------------------------------------------------------------- planning

def plan(out_dir) -> list[Finding]:
    """Approved findings with a non-null `proposed`, not yet applied."""
    out_dir = Path(out_dir)
    approved = review.approved_ids(out_dir)
    applied = set(_load_applied(out_dir))
    findings_path = out_dir / "findings.jsonl"
    findings = read_findings(findings_path) if findings_path.exists() else []
    return [f for f in findings
            if f.id in approved and f.proposed and f.id not in applied]


def skipped(out_dir) -> list[Finding]:
    """Approved findings with `proposed: null`: nothing concrete to write."""
    out_dir = Path(out_dir)
    approved = review.approved_ids(out_dir)
    findings_path = out_dir / "findings.jsonl"
    findings = read_findings(findings_path) if findings_path.exists() else []
    return [f for f in findings if f.id in approved and not f.proposed]


def _default_backend(out_dir) -> "FolderBackend | PhotosBackend":
    """Pick the backend from summary.json: folder -> exiftool, library -> Photos."""
    summary = _summary(out_dir)
    if summary.get("mode") == "library":
        return PhotosBackend()
    return FolderBackend(summary.get("source") or ".")


# ---------------------------------------------------------------------- apply

def apply(out_dir, dry_run: bool = False, backend=None) -> dict:
    """Apply every approved finding with a proposed value.

    Returns counts {"applied", "skipped", "already", "failed"}. In a dry run
    nothing at all is written (no undo.jsonl, no applied.json, no file writes)
    and "applied" counts the findings that *would* change.
    """
    out_dir = Path(out_dir)
    if backend is None:
        backend = _default_backend(out_dir)

    counts = {"applied": 0, "skipped": len(skipped(out_dir)),
              "already": 0, "failed": 0}
    applied_ids = _load_applied(out_dir)
    applied_set = set(applied_ids)

    for f in plan(out_dir):
        try:
            prior = backend.read(f)
            changes = backend.changes(f, prior)
        except Exception as exc:
            counts["failed"] += 1
            print(f"apply: failed {f.asset_id}: {exc}", file=sys.stderr)
            continue

        if not changes:
            # Already at the proposed value.
            counts["already"] += 1
            if not dry_run and f.id not in applied_set:
                applied_ids.append(f.id)
                applied_set.add(f.id)
                _save_applied(out_dir, applied_ids)
            continue

        if dry_run:
            for tag, value in changes.items():
                print(f"would change {f.asset_id}: {tag} "
                      f"'{prior.get(tag)}' -> '{value}'")
            counts["applied"] += 1
            continue

        # Log the prior value first, durable, before anything changes.
        _append_undo(out_dir, {
            "id": f.id,
            "asset_id": f.asset_id,
            "path": f.path,
            "prior": prior,
            "new": changes,
            "at": _now(),
        })
        try:
            backend.write(f, changes)
        except Exception as exc:
            counts["failed"] += 1
            print(f"apply: failed {f.asset_id}: {exc}", file=sys.stderr)
            continue
        counts["applied"] += 1
        if f.id not in applied_set:
            applied_ids.append(f.id)
            applied_set.add(f.id)
            _save_applied(out_dir, applied_ids)

    return counts


# ----------------------------------------------------------------------- undo

def undo(out_dir, dry_run: bool = False, backend=None) -> dict:
    """Restore the prior value of everything apply changed.

    For each id in applied.json the latest undo.jsonl entry is restored
    (reverse order of application), the id leaves applied.json, and an
    {"undone": true} marker is appended to undo.jsonl. Running undo twice is
    harmless. Returns {"restored", "failed"}.
    """
    out_dir = Path(out_dir)
    if backend is None:
        backend = _default_backend(out_dir)

    applied_ids = _load_applied(out_dir)
    entries = _read_undo(out_dir)

    # Latest application entry per finding id.
    latest: dict[str, dict] = {}
    for entry in entries:
        if "prior" in entry and entry.get("id"):
            latest[entry["id"]] = entry

    counts = {"restored": 0, "failed": 0}
    for fid in reversed(applied_ids):
        entry = latest.get(fid)
        if entry is None:
            continue
        if dry_run:
            print(f"would restore {entry.get('asset_id')}: "
                  f"{json.dumps(entry.get('prior'), ensure_ascii=False, sort_keys=True)}")
            counts["restored"] += 1
            continue
        try:
            backend.restore(entry)
        except Exception as exc:
            counts["failed"] += 1
            print(f"undo: failed {entry.get('asset_id')}: {exc}", file=sys.stderr)
            continue
        counts["restored"] += 1
        applied_ids.remove(fid)
        _save_applied(out_dir, applied_ids)
        _append_undo(out_dir, {"id": fid, "undone": True, "at": _now()})

    return counts


# ---------------------------------------------------------- folder backend

def _offset_tag(seconds: int | None) -> str | None:
    """7200 -> '+02:00'. None stays None."""
    if seconds is None:
        return None
    sign = "+" if seconds >= 0 else "-"
    seconds = abs(seconds)
    return f"{sign}{seconds // 3600:02d}:{seconds % 3600 // 60:02d}"


class FolderBackend:
    """Folder mode: exiftool reads and writes the file metadata.

    Refuses any path outside `root` or containing `.photoslibrary`, so it
    can never write into a Photos library.
    """

    def __init__(self, root):
        self.root = Path(root).resolve()

    def _safe(self, path) -> Path:
        raw = str(path)
        if ".photoslibrary" in raw:
            raise ValueError(f"refusing path inside a Photos library: {path}")
        resolved = Path(raw).resolve()
        if not resolved.is_relative_to(self.root):
            raise ValueError(f"path is not inside {self.root}: {path}")
        if any(".photoslibrary" in part for part in resolved.parts):
            raise ValueError(f"refusing path inside a Photos library: {path}")
        return resolved

    def read(self, f: Finding) -> dict:
        """Exif tags of the finding's file, tag -> value or None."""
        path = self._safe(f.path)
        video = _is_video(path)
        tags = _VIDEO_TAGS if video else _PHOTO_TAGS
        cmd = ["exiftool", "-json", "-n", "-q", "-q"]
        if video:
            cmd += ["-api", "QuickTimeUTC=1"]
        cmd += [f"-{tag}" for tag in tags]
        cmd.append(str(path))
        proc = subprocess.run(cmd, capture_output=True, text=True)
        meta = {}
        out = proc.stdout.strip()
        if out:
            rows = json.loads(out)
            meta = rows[0] if rows else {}
        return {tag: meta.get(tag) for tag in tags}

    def changes(self, f: Finding, prior: dict) -> dict:
        """field -> new value for the fields that would actually change."""
        changes: dict = {}
        prop = f.proposed or {}
        video = _is_video(f.path)

        if prop.get("date"):
            wall, offset = _parse_prop_date(prop["date"])
            if wall is not None:
                if video:
                    new = wall.strftime("%Y:%m:%d %H:%M:%S")
                    if offset is not None:
                        new += _offset_tag(offset)
                    if not _same_dt(prior.get("QuickTime:CreateDate"), wall, offset):
                        changes["QuickTime:CreateDate"] = new
                else:
                    new = wall.strftime("%Y:%m:%d %H:%M:%S")
                    if _same_dt(prior.get("DateTimeOriginal"), wall, None):
                        pass
                    else:
                        changes["DateTimeOriginal"] = new
                        changes["CreateDate"] = new
                    offset_tag = _offset_tag(offset) if offset is not None else None
                    if offset_tag is not None and not _same_offset(
                            prior.get("OffsetTimeOriginal"), offset):
                        changes["OffsetTimeOriginal"] = offset_tag

        lat = prop.get("lat")
        lon = prop.get("lon")
        if video:
            if lat is not None and lon is not None:
                if not _same_gps(prior.get("Keys:GPSCoordinates"), float(lat), float(lon)):
                    changes["Keys:GPSCoordinates"] = f"{float(lat)}, {float(lon)}"
        else:
            if lat is not None and not _same_num(prior.get("GPSLatitude"), float(lat)):
                changes["GPSLatitude"] = abs(float(lat))
                changes["GPSLatitudeRef"] = "S" if lat < 0 else "N"
            if lon is not None and not _same_num(prior.get("GPSLongitude"), float(lon)):
                changes["GPSLongitude"] = abs(float(lon))
                changes["GPSLongitudeRef"] = "W" if lon < 0 else "E"

        return changes

    def write(self, f: Finding, changes: dict) -> None:
        """One exiftool call that writes the changes to that one file."""
        path = self._safe(f.path)
        self._write_tags(path, changes, video=_is_video(path))

    def restore(self, entry: dict) -> None:
        """Write the prior values back; a prior of None deletes the tag."""
        path = self._safe(entry["path"])
        prior = entry.get("prior") or {}
        self._write_tags(path, prior, video=_is_video(path))

    def _write_tags(self, path: Path, tags: dict, video: bool) -> None:
        cmd = ["exiftool", "-overwrite_original", "-n", "-q", "-q"]
        if video:
            cmd += ["-api", "QuickTimeUTC=1"]
        for tag, value in tags.items():
            cmd.append(f"-{tag}=" + ("" if value is None else str(value)))
        cmd.append(str(path))
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(
                f"exiftool failed for {path}: {proc.stderr.strip()[:200]}")


def _parse_prop_date(iso_str: str) -> tuple:
    """'2015-06-01T10:01:00+02:00' -> (naive wall datetime, offset seconds)."""
    wall = parse_exif_datetime(iso_str)
    offset = parse_offset(iso_str[19:]) if len(iso_str) > 19 else None
    return wall, offset


def _same_dt(prior_value, wall, offset: int | None) -> bool:
    """True when the prior value is already the proposed wall time (and offset)."""
    prior = parse_exif_datetime(str(prior_value)) if prior_value else None
    if prior is None or wall is None:
        return False
    if prior.replace(microsecond=0) != wall.replace(microsecond=0):
        return False
    if offset is None:
        return True
    return _same_offset_from_value(prior_value, offset)


def _same_offset(prior_value, offset_seconds: int) -> bool:
    return prior_value is not None and _same_offset_from_value(prior_value, offset_seconds)


def _same_offset_from_value(value, offset_seconds: int) -> bool:
    # The value may carry the offset inline ("2015:06:01 10:01:00+02:00")
    # or be a bare OffsetTimeOriginal tag ("+02:00"); both parse via
    # parse_offset on the tail or the whole string.
    text = str(value).strip()
    for candidate in (text[19:], text):
        if parse_offset(candidate) == offset_seconds:
            return True
    return False


def _same_num(a, b: float) -> bool:
    try:
        return a is not None and abs(float(a) - b) <= _GPS_TOL
    except (TypeError, ValueError):
        return False


def _same_gps(prior_value, lat: float, lon: float) -> bool:
    """prior Keys:GPSCoordinates is 'lat, lon', signed."""
    if prior_value is None:
        return False
    parts = str(prior_value).split(",")
    if len(parts) != 2:
        return False
    try:
        return (abs(float(parts[0]) - lat) <= _GPS_TOL
                and abs(float(parts[1]) - lon) <= _GPS_TOL)
    except ValueError:
        return False


# --------------------------------------------------------- library backend

def run_osascript(script: str) -> str:
    """Run an AppleScript through osascript and return its stdout.

    The real one; tests always inject a fake runner instead. Library-mode
    apply is never run for real in this project.
    """
    proc = subprocess.run(["osascript", "-e", script],
                          capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"osascript failed: {proc.stderr.strip()[:200]}")
    return proc.stdout


def _validate_uuid(asset_id: str) -> str:
    if not _UUID_RE.match(str(asset_id)):
        raise ValueError(f"not a Photos asset UUID: {asset_id!r}")
    return str(asset_id).upper()


def _iso_to_script_date(iso_str: str) -> tuple:
    """'2015-06-01T10:01:00...' -> (year, month, day, hour, minute, second)."""
    wall = parse_exif_datetime(iso_str)
    if wall is None:
        raise ValueError(f"unparseable date: {iso_str!r}")
    return (wall.year, wall.month, wall.day,
            wall.hour, wall.minute, wall.second)


def _set_date_script(asset_id: str, parts: tuple) -> str:
    """AppleScript setting a media item's date from wall-time parts.

    `set day of d to 1` happens before the month is changed so a day like 31
    does not roll over into the next month.
    """
    year, month, day, hour, minute, second = parts
    ref = _media_ref(asset_id)
    return f'''
tell application "Photos"
\tset m to {ref}
\tset d to current date
\tset year of d to {year}
\tset day of d to 1
\tset month of d to {month}
\tset day of d to 1
\tset hours of d to {hour}
\tset minutes of d to {minute}
\tset seconds of d to {second}
\tset date of m to d
end tell'''


def _media_ref(asset_id: str) -> str:
    return f'media item id "{_validate_uuid(asset_id)}/L0/001"'


_READ_SCRIPT = '''
tell application "Photos"
\tset m to media item id "{ref}"
\tset d to date of m
\tset dateStr to _two(year of d as integer) & "-" & _two(month of d as integer) & "-" & _two(day of d) & "T" & _two(hours of d) & ":" & _two(minutes of d) & ":" & _two(seconds of d)
\tset locStr to "missing"
\ttry
\t\tset loc to location of m
\t\tif loc is not missing value then
\t\t\tset locStr to (item 1 of loc as text) & ", " & (item 2 of loc as text)
\t\tend if
\ton error
\t\tset locStr to "missing"
\tend try
\treturn "date:" & dateStr & linefeed & "location:" & locStr
end tell

on two(n)
\tif n < 10 then return "0" & (n as text)
\treturn n as text
end two'''


class PhotosBackend:
    """Library mode: talks to Photos through its AppleScript interface only.

    `runner` defaults to `run_osascript`; tests inject a fake. Never touches
    Photos.sqlite or the originals directly.
    """

    def __init__(self, runner=run_osascript):
        self.runner = runner

    def read(self, f: Finding) -> dict:
        """{"date": naive ISO string or None, "location": [lat, lon] or None}."""
        ref = _media_ref(f.asset_id)  # validates the UUID
        script = _READ_SCRIPT.format(ref=ref)
        prior = {"date": None, "location": None}
        for line in self.runner(script).splitlines():
            line = line.strip()
            if line.startswith("date:"):
                value = line[5:].strip()
                prior["date"] = None if value in ("", "missing") else value
            elif line.startswith("location:"):
                value = line[9:].strip()
                if value not in ("", "missing"):
                    parts = [p.strip() for p in value.split(",")]
                    if len(parts) == 2:
                        try:
                            prior["location"] = [float(parts[0]), float(parts[1])]
                        except ValueError:
                            pass
        return prior

    def changes(self, f: Finding, prior: dict) -> dict:
        changes: dict = {}
        prop = f.proposed or {}
        if prop.get("date"):
            # Photos takes the Mac's local wall time: drop the proposal's
            # offset and keep the naive local time as-is.
            new = prop["date"]
            if len(new) > 19:
                new = new[:19]
            if prior.get("date") != new:
                changes["date"] = new
        lat, lon = prop.get("lat"), prop.get("lon")
        if lat is not None and lon is not None:
            new_loc = [float(lat), float(lon)]
            old = prior.get("location")
            if old is None or not (
                    abs(old[0] - new_loc[0]) <= _GPS_TOL
                    and abs(old[1] - new_loc[1]) <= _GPS_TOL):
                changes["location"] = new_loc
        return changes

    def write(self, f: Finding, changes: dict) -> None:
        _validate_uuid(f.asset_id)  # before anything reaches a script
        if "date" in changes:
            parts = _iso_to_script_date(changes["date"])
            self.runner(_set_date_script(f.asset_id, parts))
        if "location" in changes:
            lat, lon = changes["location"]
            self.runner(
                f'tell application "Photos"\n'
                f'\tset m to {_media_ref(f.asset_id)}\n'
                f'\tset location of m to {{{lat}, {lon}}}\n'
                f'end tell')

    def restore(self, entry: dict) -> None:
        """Write the prior values back.

        A missing location cannot be cleared through AppleScript: warn and
        leave whatever the asset has.
        """
        _validate_uuid(entry.get("asset_id"))
        prior = entry.get("prior") or {}
        if prior.get("date"):
            parts = _iso_to_script_date(prior["date"])
            self.runner(_set_date_script(entry["asset_id"], parts))
        else:
            print("undo: warning: prior date is missing; leaving the "
                  "asset's date alone", file=sys.stderr)
        if prior.get("location") is None:
            print("undo: warning: a missing location cannot be cleared "
                  "through AppleScript; leaving it", file=sys.stderr)
        else:
            lat, lon = prior["location"]
            self.runner(
                f'tell application "Photos"\n'
                f'\tset m to {_media_ref(entry["asset_id"])}\n'
                f'\tset location of m to {{{lat}, {lon}}}\n'
                f'end tell')