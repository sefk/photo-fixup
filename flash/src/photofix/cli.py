"""Command line: analyze, review, apply, undo."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import webbrowser

from . import decisions as decisions_mod
from . import detect
from .apply import ApplyError, undo as run_undo
from .apply import apply as run_apply
from .findings import write_outputs
from .scan_folder import scan_folder
from .scan_library import scan_library, take_snapshot

NOT_IMPLEMENTED = "not implemented yet"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="photofix",
        description="Find and repair photo metadata errors.",
    )
    sub = parser.add_subparsers(dest="command")

    analyze = sub.add_parser("analyze", help="scan a library or folder for problems")
    source = analyze.add_mutually_exclusive_group(required=True)
    source.add_argument("--library", metavar="PATH", help=".photoslibrary to analyze")
    source.add_argument("--folder", metavar="PATH", help="plain folder tree to analyze")
    analyze.add_argument("--db", metavar="SNAPSHOT", help="Photos.sqlite snapshot to read")
    analyze.add_argument(
        "--no-exiftool",
        action="store_true",
        help="library mode: do not read the originals with exiftool",
    )
    analyze.add_argument("--out", metavar="DIR", required=True, help="output directory")
    analyze.add_argument(
        "--no-progress", action="store_true", help="do not print scan progress"
    )

    review = sub.add_parser("review", help="inspect findings and record decisions")
    review.add_argument("--out", metavar="DIR", required=True, help="analysis output dir")
    review.add_argument(
        "--approve", action="append", default=None, metavar="ID",
        help="approve a finding id (repeatable)",
    )
    review.add_argument(
        "--reject", action="append", default=None, metavar="ID",
        help="reject a finding id (repeatable)",
    )
    review.add_argument(
        "--clear", action="append", default=None, metavar="ID",
        help="drop the decision for a finding id (repeatable)",
    )
    review.add_argument(
        "--approve-where", action="store_true",
        help="approve every finding matching the filters below",
    )
    review.add_argument(
        "--reject-where", action="store_true",
        help="reject every finding matching the filters below",
    )
    review.add_argument("--issue", metavar="ISSUE", help="filter by issue")
    review.add_argument("--group", metavar="GROUP", help="filter by group id")
    review.add_argument(
        "--category", metavar="CATEGORY", help="filter by suspicious category"
    )
    review.add_argument(
        "--min-confidence", metavar="X", type=float, default=None,
        help="lowest confidence to include",
    )
    review.add_argument(
        "--max-confidence", metavar="X", type=float, default=None,
        help="highest confidence to include",
    )
    review.add_argument(
        "--list", action="store_true", dest="list_findings",
        help="print one line per finding and exit",
    )
    review.add_argument("--port", type=int, default=8765, help="review server port")
    review.add_argument(
        "--no-browser", action="store_true", help="do not open a browser window"
    )

    apply_ = sub.add_parser("apply", help="write approved fixes")
    apply_.add_argument("--out", metavar="DIR", required=True, help="analysis output dir")
    apply_.add_argument(
        "--dry-run", action="store_true", help="print what would change, change nothing"
    )
    apply_.add_argument(
        "--library-write",
        action="store_true",
        help="allow a real write in library mode (Photos scripting)",
    )

    undo = sub.add_parser("undo", help="restore values that apply changed")
    undo.add_argument("--out", metavar="DIR", required=True, help="analysis output dir")

    return parser


def _analyze_library(args: argparse.Namespace) -> int:
    library = os.path.abspath(args.library)
    if not os.path.isdir(library):
        print(f"no such library: {library}", file=sys.stderr)
        return 2

    out_dir = args.out
    os.makedirs(out_dir, exist_ok=True)

    db = args.db
    if db is None:
        try:
            db = take_snapshot(library, os.path.join(out_dir, "snapshot"))
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
    elif not os.path.isfile(db):
        print(f"no such snapshot: {db}", file=sys.stderr)
        return 2

    started = time.monotonic()
    assets = scan_library(
        library,
        db,
        os.path.join(out_dir, "cache"),
        use_exiftool=not args.no_exiftool,
        progress=not args.no_progress,
    )
    findings = detect.run_all(assets)
    duration = time.monotonic() - started
    write_outputs(
        out_dir, assets, findings, duration, mode="library", source=library
    )
    print(f"{len(assets)} assets, {len(findings)} findings -> {out_dir}")
    return 0


def _analyze(args: argparse.Namespace) -> int:
    if args.library:
        return _analyze_library(args)
    if not os.path.isdir(args.folder):
        print(f"no such folder: {args.folder}", file=sys.stderr)
        return 2

    out_dir = args.out
    os.makedirs(out_dir, exist_ok=True)
    started = time.monotonic()
    assets = scan_folder(
        args.folder, os.path.join(out_dir, "cache"), progress=not args.no_progress
    )
    findings = detect.run_all(assets)
    duration = time.monotonic() - started
    write_outputs(
        out_dir,
        assets,
        findings,
        duration,
        mode="folder",
        source=os.path.abspath(args.folder),
    )
    print(f"{len(assets)} assets, {len(findings)} findings -> {out_dir}")
    return 0


def _review(args: argparse.Namespace) -> int:
    out = args.out
    if _read_summary(out) is None:
        print(f"no readable summary.json in {out}", file=sys.stderr)
        return 2

    bulk = (args.issue is not None or args.group is not None
            or args.category is not None or args.min_confidence is not None
            or args.max_confidence is not None)

    if args.approve_where or args.reject_where:
        if not bulk:
            print(
                "refusing to decide every finding: give a filter "
                "(--issue, --group, --category, --min-confidence, --max-confidence)",
                file=sys.stderr,
            )
            return 2
        decision = "approved" if args.approve_where else "rejected"
        ids = decisions_mod.select_ids(
            decisions_mod.load_findings(out),
            issue=args.issue,
            min_confidence=args.min_confidence,
            max_confidence=args.max_confidence,
            group=args.group,
            category=args.category,
        )
        try:
            count = decisions_mod.record(out, ids, decision, via="cli")
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(f"{decision} {count}")
        return 0

    if args.approve or args.reject or args.clear:
        wanted = list(args.approve or []) + list(args.reject or [])
        unknown = sorted({str(i) for i in wanted
                          if str(i) not in decisions_mod.known_ids(out)})
        if unknown:  # validate first so a bad id records nothing at all
            print("unknown finding id(s): " + ", ".join(unknown), file=sys.stderr)
            return 2
        try:
            approved = decisions_mod.record(out, args.approve or [], "approved", via="cli")
            rejected = decisions_mod.record(out, args.reject or [], "rejected", via="cli")
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        decisions_mod.clear(out, args.clear or [])
        print(f"approved {approved}, rejected {rejected}")
        return 0

    if args.list_findings:
        return _review_list(out)

    from . import review_server

    url = f"http://127.0.0.1:{args.port}/"
    print(f"review at {url} (Ctrl-C to stop)", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    return review_server.serve(out, port=args.port, show_url=False)


def _review_list(out: str) -> int:
    decisions = decisions_mod.load_decisions(out)
    for finding in decisions_mod.load_findings(out):
        entry = decisions.get(str(finding.get("id"))) or {}
        decision = entry.get("decision") or "-"
        current, proposed = _list_values(finding)
        print(
            f"{finding.get('id')} {finding.get('issue', '-')} "
            f"{_fmt_confidence(finding.get('confidence'))} {decision} "
            f"{finding.get('asset_id', '-')} {current} -> {proposed}"
        )
    return 0


def _list_values(finding: dict) -> tuple[str, str]:
    current = finding.get("current") or {}
    proposed = finding.get("proposed")
    if not isinstance(current, dict):
        return (str(current), _fmt_value(proposed))
    if not isinstance(proposed, dict):
        return (_fmt_current(current), "unknown — needs manual fix")
    return _fmt_current(current), _fmt_proposed(current, proposed)


def _fmt_current(current: dict) -> str:
    parts = []
    for key in ("date", "lat", "lon", "orientation"):
        if current.get(key) not in (None, ""):
            parts.append(_short(str(current[key])))
    return "|".join(parts) or "-"


def _fmt_proposed(current: dict, proposed: dict) -> str:
    keys = [k for k in ("date", "lat", "lon", "orientation") if k in proposed]
    parts = []
    for key in keys:
        value = proposed[key]
        if value is None and current.get(key) not in (None, ""):
            continue  # unchanged by this fix
        parts.append(_short("?" if value is None else str(value)))
    return "|".join(parts) or "-"


def _short(text: str, width: int = 19) -> str:
    text = text.replace("\n", " ")
    return text if len(text) <= width else text[: width - 1] + "…"


def _fmt_confidence(value: object) -> str:
    try:
        return f"{float(value):.2f}"
    except (TypeError, ValueError):
        return "-"


def _apply(args: argparse.Namespace) -> int:
    summary = _read_summary(args.out)
    if summary is None:
        print(f"no readable summary.json in {args.out}", file=sys.stderr)
        return 2

    library_mode = str(summary.get("mode") or "") == "library"
    if library_mode and not args.dry_run and not args.library_write:
        print(
            "library mode writes go through the Photos scripting interface, which "
            "changes the library itself and syncs to iCloud.\n"
            "Nothing has been changed. Check the plan with --dry-run first, then "
            "repeat with --library-write if you really mean it.",
            file=sys.stderr,
        )
        return 2

    try:
        counts = run_apply(args.out, dry_run=args.dry_run)
    except ApplyError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 1 if counts.get("failed") else 0


def _undo(args: argparse.Namespace) -> int:
    if _read_summary(args.out) is None:
        print(f"no readable summary.json in {args.out}", file=sys.stderr)
        return 2
    try:
        counts = run_undo(args.out)
    except ApplyError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 1 if counts.get("failed") else 0


def _read_summary(out_dir: str) -> dict | None:
    try:
        with open(os.path.join(out_dir, "summary.json"), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help(sys.stderr)
        return 2
    if args.command == "analyze":
        return _analyze(args)
    if args.command == "review":
        return _review(args)
    if args.command == "apply":
        return _apply(args)
    if args.command == "undo":
        return _undo(args)

    print(NOT_IMPLEMENTED, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
