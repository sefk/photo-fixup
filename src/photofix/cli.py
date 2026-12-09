"""Command line: analyze, review, apply, undo."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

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
    if args.command == "apply":
        return _apply(args)
    if args.command == "undo":
        return _undo(args)

    print(NOT_IMPLEMENTED, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
