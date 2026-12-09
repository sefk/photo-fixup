"""Command line: analyze, review, apply, undo."""
from __future__ import annotations

import argparse
import os
import sys

from . import analyze as analyze_mod


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="photofix",
                                description="Find and repair photo metadata errors.")
    sub = p.add_subparsers(dest="command", required=True)

    a = sub.add_parser("analyze", help="scan photos and write findings")
    src = a.add_mutually_exclusive_group(required=True)
    src.add_argument("--library", metavar="PATH", help="a .photoslibrary (read-only)")
    src.add_argument("--folder", metavar="PATH", help="a plain directory of photos")
    a.add_argument("--db", metavar="SNAPSHOT",
                   help="Photos.sqlite snapshot (library mode; one is taken if omitted)")
    a.add_argument("--out", required=True, metavar="DIR")
    a.add_argument("--no-cache", action="store_true",
                   help="ignore cached exiftool results and rescan everything")

    r = sub.add_parser("review", help="inspect findings and record decisions")
    r.add_argument("--out", required=True, metavar="DIR")
    r.add_argument("--approve", action="append", default=[], metavar="ID")
    r.add_argument("--reject", action="append", default=[], metavar="ID")
    r.add_argument("--port", type=int, default=8765)
    r.add_argument("--no-browser", action="store_true")

    for name, helptext in (("apply", "apply approved findings"),
                           ("undo", "restore the values apply changed")):
        s = sub.add_parser(name, help=helptext)
        s.add_argument("--out", required=True, metavar="DIR")
        s.add_argument("--dry-run", action="store_true",
                       help="print what would change; change nothing")
    return p


def _analyze(args, parser) -> int:
    if args.db and not args.library:
        parser.error("--db only applies with --library")
    mode, root = ("library", args.library) if args.library else ("folder", args.folder)
    if not os.path.isdir(root):
        print(f"error: {root} is not a directory", file=sys.stderr)
        return 2
    if args.no_cache:
        try:
            os.unlink(os.path.join(args.out, "cache.sqlite"))
        except FileNotFoundError:
            pass
    analyze_mod.run_analyze(mode, root, args.db, args.out)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "analyze":
        return _analyze(args, parser)
    if args.command == "review":
        from .review import run_review
        return run_review(args.out, args.approve, args.reject, args.port,
                          open_browser=not args.no_browser)
    if args.command == "apply":
        from .apply import run_apply
        return run_apply(args.out, dry_run=args.dry_run)
    from .apply import run_undo
    return run_undo(args.out, dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
