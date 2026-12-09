"""Apply approved findings, and undo them.

Safety properties (see SPEC.md):
- only findings approved in OUT/decisions.json with a non-null `proposed`
  are ever written;
- the prior values are appended to OUT/undo.jsonl and fsynced *before* each
  write; only then is the file / Photos item changed, and finally the finding
  is recorded in OUT/applied.jsonl;
- a finding that is applied (and not since undone) is skipped, so apply is
  idempotent;
- `dry_run` touches nothing: no photo and no file in OUT.

Bookkeeping files (all JSON lines under OUT):
- undo.jsonl    {"seq","finding_id","asset_id","path","prior","new","at"}
- applied.jsonl {"seq","finding_id","at"}   seq refers to the undo entry
- undone.jsonl  {"seq","finding_id","at"}   seq refers to the undo entry

An undo entry is "live" when it is in applied.jsonl and not in undone.jsonl.
Undo walks every entry not yet undone in reverse order, which also repairs
the case where a crash left an undo entry without an applied record.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Callable, Protocol

from . import decisions

VIDEO_EXTS = {".mov", ".mp4", ".m4v", ".3gp", ".3g2"}
LOCATION_KEYS = ("lat", "lon")


class PathOutsideRoot(ValueError):
    """A finding's path resolves outside the backend's root."""


class Backend(Protocol):
    def read(self, finding) -> dict: ...
    def write(self, finding, values: dict) -> None: ...


# ---------------------------------------------------------------- helpers

def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _read_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    rows = []
    for line in p.read_text().splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def _append_jsonl(p: Path, row: dict) -> None:
    """Append one line and force it to disk before returning."""
    with open(p, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, sort_keys=True) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def _fields(proposed: dict) -> set[str]:
    """Logical fields a proposal changes: 'date' and/or 'location'."""
    out = set()
    if "date" in proposed:
        out.add("date")
    if any(k in proposed for k in LOCATION_KEYS):
        out.add("location")
    return out


def _new_values(finding) -> dict:
    """Logical values to write: only the fields in `proposed`; a location
    change always carries both lat and lon (missing half taken from current)."""
    prop = finding.proposed or {}
    new: dict = {}
    if "date" in prop:
        new["date"] = prop["date"]
    if any(k in prop for k in LOCATION_KEYS):
        cur = finding.current or {}
        for k in LOCATION_KEYS:
            new[k] = prop[k] if k in prop else cur.get(k)
    return new


def _load_findings(out: Path) -> list:
    rows = _read_jsonl(out / "findings.jsonl")
    return [SimpleNamespace(**r) for r in rows]


def _is_video(path: str) -> bool:
    return Path(path).suffix.lower() in VIDEO_EXTS


# ---------------------------------------------------------- folder backend

def _exif_dt(d: datetime) -> str:
    return d.strftime("%Y:%m:%d %H:%M:%S")


def _fmt_offset(d: datetime) -> str | None:
    off = d.utcoffset()
    if off is None:
        return None
    secs = int(off.total_seconds())
    sign = "+" if secs >= 0 else "-"
    secs = abs(secs)
    return f"{sign}{secs // 3600:02d}:{secs % 3600 // 60:02d}"


def folder_tag_plan(path: str, values: dict) -> dict:
    """Map logical values to {exiftool tag: value or None (= delete)}.

    Pure; used both to build the write command and to know which tags to read
    for the undo log."""
    plan: dict = {}
    video = _is_video(path)
    if values.get("date"):
        d = datetime.fromisoformat(values["date"])
        if video:
            # With an offset, `-api QuickTimeUTC` makes exiftool store the UTC
            # instant, whatever this machine's time zone. Without one the naive
            # value is stored as written.
            off = _fmt_offset(d)
            plan["QuickTime:CreateDate"] = _exif_dt(d) + (off or "")
        else:
            off = _fmt_offset(d)
            plan["EXIF:DateTimeOriginal"] = _exif_dt(d)
            plan["EXIF:CreateDate"] = _exif_dt(d)
            if off is not None:
                plan["EXIF:OffsetTimeOriginal"] = off
                plan["EXIF:OffsetTime"] = off
    if any(k in values for k in LOCATION_KEYS):
        grp = "XMP" if video else "EXIF"
        lat, lon = values.get("lat"), values.get("lon")
        if lat is None or lon is None:
            for t in ("GPSLatitude", "GPSLatitudeRef", "GPSLongitude", "GPSLongitudeRef"):
                plan[f"{grp}:{t}"] = None
        else:
            plan[f"{grp}:GPSLatitude"] = abs(float(lat))
            plan[f"{grp}:GPSLatitudeRef"] = "N" if float(lat) >= 0 else "S"
            plan[f"{grp}:GPSLongitude"] = abs(float(lon))
            plan[f"{grp}:GPSLongitudeRef"] = "E" if float(lon) >= 0 else "W"
    return plan


def folder_write_args(path: str, plan: dict) -> list[str]:
    args = ["exiftool", "-overwrite_original", "-P", "-n"]
    if any(isinstance(v, str) and re.search(r"[+-]\d\d:\d\d$", v)
           for t, v in plan.items() if t.startswith("QuickTime:")):
        args += ["-api", "QuickTimeUTC"]
    for tag, val in plan.items():
        args.append(f"-{tag}=" if val is None else f"-{tag}={val}")
    args.append(path)
    return args


class FolderBackend:
    """Writes embedded metadata with exiftool, only inside `root`."""

    def __init__(self, root, exiftool: str = "exiftool"):
        self.root = Path(root).resolve()
        self.exiftool = exiftool

    def check(self, finding) -> Path:
        p = Path(finding.path).resolve()
        if p != self.root and self.root not in p.parents:
            raise PathOutsideRoot(f"{finding.path} is outside {self.root}")
        if not p.is_file():
            raise FileNotFoundError(str(p))
        return p

    def read(self, finding) -> dict:
        """Raw prior values of every tag a write would touch; absent = None."""
        p = self.check(finding)
        plan = folder_tag_plan(str(p), _new_values(finding))
        raw = {tag: None for tag in plan}
        if plan:
            # Raw stored values (no QuickTimeUTC conversion) so restore is exact.
            cmd = [self.exiftool, "-j", "-G0", "-n"]
            cmd += [f"-{t}" for t in plan] + [str(p)]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0:
                raise RuntimeError(f"exiftool read failed: {res.stderr.strip()}")
            data = json.loads(res.stdout)[0]
            for tag in plan:
                if tag in data:
                    raw[tag] = data[tag]
        return {"raw": raw}

    def write(self, finding, values: dict) -> None:
        """`values` is logical ({"date","lat","lon"}) or {"raw": {tag: v|None}}."""
        p = self.check(finding)
        plan = values["raw"] if "raw" in values else folder_tag_plan(str(p), values)
        if not plan:
            return
        res = subprocess.run(folder_write_args(str(p), plan),
                             capture_output=True, text=True)
        if res.returncode != 0 or not re.search(r"^\s*1 \w+ files updated", res.stdout, re.M):
            raise RuntimeError(
                f"exiftool write failed: {(res.stderr or res.stdout).strip()}")


# --------------------------------------------------------- library backend

_UUID = re.compile(r"^[0-9A-Fa-f-]+$")


def _default_runner(script: str) -> str:
    res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"osascript failed: {res.stderr.strip()}")
    return res.stdout.strip()


def _item_ref(asset_id: str) -> str:
    if not _UUID.match(asset_id):
        raise ValueError(f"not a Photos uuid: {asset_id!r}")
    return f'media item id "{asset_id}/L0/001"'


def applescript_set_date(asset_id: str, iso_date: str) -> str:
    """Build the date from `current date` and its components: no locale parsing."""
    d = datetime.fromisoformat(iso_date)
    seconds = d.hour * 3600 + d.minute * 60 + d.second
    return "\n".join([
        'tell application "Photos"',
        "  set d to current date",
        "  set day of d to 1",
        f"  set year of d to {d.year}",
        f"  set month of d to {d.month}",
        f"  set day of d to {d.day}",
        f"  set time of d to {seconds}",
        f"  set date of {_item_ref(asset_id)} to d",
        "end tell",
    ])


def applescript_set_location(asset_id: str, lat, lon) -> str:
    if lat is None or lon is None:
        loc = "missing value"
    else:
        loc = "{%.8f, %.8f}" % (float(lat), float(lon))
    return "\n".join([
        'tell application "Photos"',
        f"  set location of {_item_ref(asset_id)} to {loc}",
        "end tell",
    ])


def applescript_read(asset_id: str) -> str:
    """Prints 'y|m|d|secs|lat|lon' (lat, lon are 'none' when unset)."""
    return "\n".join([
        'tell application "Photos"',
        f"  set m to {_item_ref(asset_id)}",
        "  set d to date of m",
        "  set loc to location of m",
        '  set out to (year of d as string) & "|" & ((month of d as integer) as string)'
        ' & "|" & (day of d as string) & "|" & (time of d as string)',
        "  if loc is missing value then",
        '    set out to out & "|none|none"',
        "  else",
        '    set out to out & "|" & (item 1 of loc as string) & "|" & (item 2 of loc as string)',
        "  end if",
        "  return out",
        "end tell",
    ])


class LibraryBackend:
    """Changes dates/locations through Photos' own AppleScript interface.

    Never touches files or Photos.sqlite. `runner(script) -> stdout` is
    injectable so tests never talk to Photos."""

    def __init__(self, library_path, runner: Callable[[str], str] | None = None):
        self.library_path = Path(library_path)
        self.runner = runner or _default_runner

    def read(self, finding) -> dict:
        fields = _fields(finding.proposed or {})
        out = self.runner(applescript_read(finding.asset_id))
        y, m, d, secs, lat, lon = out.strip().split("|")
        secs = int(float(secs))
        dt = datetime(int(y), int(m), int(d), secs // 3600, secs % 3600 // 60, secs % 60)
        vals: dict = {}
        if "date" in fields:
            vals["date"] = dt.isoformat()
        if "location" in fields:
            vals["lat"] = None if lat == "none" else float(lat)
            vals["lon"] = None if lon == "none" else float(lon)
        return vals

    def write(self, finding, values: dict) -> None:
        if values.get("date"):
            self.runner(applescript_set_date(finding.asset_id, values["date"]))
        if any(k in values for k in LOCATION_KEYS):
            self.runner(applescript_set_location(
                finding.asset_id, values.get("lat"), values.get("lon")))


# ------------------------------------------------------------------ setup

def _backend_from_summary(out: Path) -> Backend:
    s = json.loads((out / "summary.json").read_text())
    mode, root = s.get("mode"), s.get("root")
    if mode == "folder" and root:
        return FolderBackend(root)
    if mode == "library" and root:
        return LibraryBackend(root)
    raise ValueError(f"summary.json has no usable mode/root: {mode!r} {root!r}")


def _state(out: Path) -> tuple[list[dict], set[int], set[int]]:
    undo = _read_jsonl(out / "undo.jsonl")
    applied = {r["seq"] for r in _read_jsonl(out / "applied.jsonl")}
    undone = {r["seq"] for r in _read_jsonl(out / "undone.jsonl")}
    return undo, applied, undone


def _describe(finding, field: str) -> str:
    cur, prop = finding.current or {}, finding.proposed or {}
    if field == "date":
        return f"date {cur.get('date')} -> {prop.get('date')}"
    new = _new_values(finding)
    return (f"location ({cur.get('lat')}, {cur.get('lon')}) -> "
            f"({new.get('lat')}, {new.get('lon')})")


# ------------------------------------------------------------------ apply

def run_apply(out_dir, dry_run: bool = False, backend: Backend | None = None) -> int:
    out = Path(out_dir)
    if not (out / "findings.jsonl").exists():
        print(f"error: {out / 'findings.jsonl'} not found; run analyze first")
        return 2
    try:
        if backend is None:
            backend = _backend_from_summary(out)
    except (OSError, ValueError) as e:
        print(f"error: cannot choose a backend: {e}")
        return 2

    approved = decisions.approved_ids(out)
    stored = decisions.load(out)
    findings = []
    stale = 0
    for f in _load_findings(out):
        if f.id not in approved:
            continue
        fp = decisions.fingerprint({"proposed": f.proposed, "current": f.current})
        if stored[f.id].get("fp") != fp:  # also covers legacy entries with no fp
            stale += 1
            print(f"STALE APPROVAL {f.id}: finding changed since review; re-review it")
            continue
        findings.append(f)
    undo, applied_seqs, undone_seqs = _state(out)
    applied_ids = {e["finding_id"] for e in undo
                   if e["seq"] in applied_seqs and e["seq"] not in undone_seqs}

    no_proposal = [f for f in findings if not f.proposed]
    for f in no_proposal:
        print(f"approved but nothing to apply: {f.id} {f.asset_id} ({f.issue})")
    findings = [f for f in findings if f.proposed]

    # Conflicts: per asset and field, the already-applied finding wins, then
    # the highest confidence (ties: lowest id). Losers are not applied at all.
    claimed: dict[tuple[str, str], str] = {}
    conflicts: list[tuple] = []
    todo: list = []
    skipped = 0
    order = sorted(findings, key=lambda f: (f.id not in applied_ids,
                                            -float(f.confidence), f.id))
    for f in order:
        keys = {(f.asset_id, fld) for fld in _fields(f.proposed)}
        winner = next((claimed[k] for k in sorted(keys) if k in claimed), None)
        if winner is not None:
            conflicts.append((f, winner))
            print(f"CONFLICT {f.asset_id}: {f.id} ({f.issue}, {f.confidence}) "
                  f"loses to {winner}")
            continue
        for k in keys:
            claimed[k] = f.id
        if f.id in applied_ids:
            skipped += 1
        else:
            todo.append(f)
    todo.sort(key=lambda f: f.id)

    applied = errors = 0
    for f in todo:
        try:
            check = getattr(backend, "check", None)
            if dry_run:
                if check:
                    check(f)
                for fld in sorted(_fields(f.proposed)):
                    print(f"WOULD CHANGE {f.asset_id}: {_describe(f, fld)}")
                applied += 1
                continue
            new = _new_values(f)
            prior = backend.read(f)
            seq = len(undo) + 1
            entry = {"seq": seq, "finding_id": f.id, "asset_id": f.asset_id,
                     "path": f.path, "prior": prior, "new": new, "at": _now()}
            out.mkdir(parents=True, exist_ok=True)
            _append_jsonl(out / "undo.jsonl", entry)
            undo.append(entry)
            try:
                backend.write(f, new)
            except Exception:
                _append_jsonl(out / "undone.jsonl", {
                    "seq": seq, "finding_id": f.id, "at": _now(),
                    "reason": "write failed"})
                raise
            _append_jsonl(out / "applied.jsonl",
                          {"seq": seq, "finding_id": f.id, "at": _now()})
            applied += 1
            print(f"APPLIED {f.asset_id}: {', '.join(_describe(f, x) for x in sorted(_fields(f.proposed)))}")
        except Exception as e:  # one bad file must not stop the rest
            errors += 1
            print(f"ERROR {f.asset_id} ({f.id}): {e}")

    label = "would apply" if dry_run else "applied"
    print(f"{label}: {applied}  skipped (already applied): {skipped}  "
          f"conflicts: {len(conflicts)}  errors: {errors}  "
          f"approved but nothing to apply: {len(no_proposal)}  stale: {stale}")
    return 1 if errors else 0


# ------------------------------------------------------------------- undo

def run_undo(out_dir, dry_run: bool = False, backend: Backend | None = None) -> int:
    out = Path(out_dir)
    undo, _applied, undone_seqs = _state(out)
    if not undo:
        print("nothing to undo")
        return 0
    try:
        if backend is None:
            backend = _backend_from_summary(out)
    except (OSError, ValueError) as e:
        print(f"error: cannot choose a backend: {e}")
        return 2

    restored = errors = 0
    for e in reversed(undo):
        if e["seq"] in undone_seqs:
            continue
        target = SimpleNamespace(asset_id=e["asset_id"], path=e["path"],
                                 proposed=None, current={})
        try:
            if dry_run:
                check = getattr(backend, "check", None)
                if check:
                    check(target)
                print(f"WOULD RESTORE {e['asset_id']}: {json.dumps(e['prior'], sort_keys=True)}")
                restored += 1
                continue
            backend.write(target, e["prior"])
            _append_jsonl(out / "undone.jsonl",
                          {"seq": e["seq"], "finding_id": e["finding_id"], "at": _now()})
            restored += 1
            print(f"RESTORED {e['asset_id']} ({e['finding_id']})")
        except Exception as ex:
            errors += 1
            print(f"ERROR {e['asset_id']} ({e['finding_id']}): {ex}")
    label = "would restore" if dry_run else "restored"
    print(f"{label}: {restored}  errors: {errors}")
    return 1 if errors else 0
