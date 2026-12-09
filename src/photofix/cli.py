"""Command line: analyze, review, apply, undo."""

from __future__ import annotations

import argparse
import os
import sys
import time

from . import detect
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


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help(sys.stderr)
        return 2
    if args.command == "analyze":
        return _analyze(args)

    print(NOT_IMPLEMENTED, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
