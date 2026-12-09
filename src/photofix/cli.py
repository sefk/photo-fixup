"""argparse CLI: analyze | review | apply | undo."""
from __future__ import annotations

import argparse
import sys

from photofix.analyze import run_analyze


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="photofix", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_analyze = sub.add_parser("analyze", help="scan and find metadata errors")
    src = p_analyze.add_mutually_exclusive_group(required=True)
    src.add_argument("--folder", help="scan a directory tree")
    src.add_argument("--library", help="scan a Photos library")
    p_analyze.add_argument("--db", help="Photos.sqlite snapshot to read")
    p_analyze.add_argument("--no-exif", action="store_true",
                           help="skip exiftool enrichment (library mode only)")
    p_analyze.add_argument("--out", required=True)

    p_review = sub.add_parser("review", help="inspect findings and record decisions")
    p_review.add_argument("--out", required=True)

    p_apply = sub.add_parser("apply", help="apply approved repairs")
    p_apply.add_argument("--out", required=True)
    p_apply.add_argument("--dry-run", action="store_true")

    sub.add_parser("undo", help="restore values changed by apply")

    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "analyze":
        summary = run_analyze(
            out_dir=args.out, folder=args.folder, library=args.library, db=args.db,
            exif=not args.no_exif,
        )
        return 0

    print("not implemented yet", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())