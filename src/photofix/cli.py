"""argparse CLI: analyze | review | apply | undo."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from photofix import apply as apply_mod
from photofix import review
from photofix.analyze import run_analyze
from photofix.findings import read_findings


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
    p_review.add_argument("--approve", action="append", default=[],
                          metavar="ID", help="approve a finding id (repeatable)")
    p_review.add_argument("--reject", action="append", default=[],
                          metavar="ID", help="reject a finding id (repeatable)")
    p_review.add_argument("--list", action="store_true",
                          help="print one line per finding")
    p_review.add_argument("--port", type=int, default=8765)
    p_review.add_argument("--no-browser", action="store_true")

    p_apply = sub.add_parser("apply", help="apply approved repairs")
    p_apply.add_argument("--out", required=True)
    p_apply.add_argument("--dry-run", action="store_true")

    p_undo = sub.add_parser("undo", help="restore values changed by apply")
    p_undo.add_argument("--out", required=True)
    p_undo.add_argument("--dry-run", action="store_true")

    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "analyze":
        summary = run_analyze(
            out_dir=args.out, folder=args.folder, library=args.library, db=args.db,
            exif=not args.no_exif,
        )
        return 0

    if args.command == "review":
        return run_review(args)

    if args.command in ("apply", "undo"):
        return run_apply_undo(args)

    print("not implemented yet", file=sys.stderr)
    return 1


def run_apply_undo(args) -> int:
    counts = getattr(apply_mod, args.command)(args.out, dry_run=args.dry_run)
    print(f"{args.command}: " + " ".join(f"{k}={v}" for k, v in counts.items()))
    if counts.get("failed", 0):
        return 1
    return 0


def run_review(args) -> int:
    out_dir = Path(args.out)
    findings_path = out_dir / "findings.jsonl"
    if not findings_path.exists():
        print(f"review: no findings at {findings_path} -- run analyze first",
              file=sys.stderr)
        return 2

    if args.approve or args.reject:
        both = sorted(set(args.approve) & set(args.reject))
        if both:
            print("review: id given as both --approve and --reject: "
                  + ", ".join(both), file=sys.stderr)
            return 2
        try:
            if args.approve:
                review.record(out_dir, args.approve, "approved")
            if args.reject:
                review.record(out_dir, args.reject, "rejected")
        except ValueError as exc:
            print(f"review: {exc}", file=sys.stderr)
            return 2
        print(f"review: approved {len(args.approve)}, rejected {len(args.reject)}")
        return 0

    if args.list:
        decisions = review.load_decisions(out_dir)
        for f in read_findings(findings_path):
            entry = decisions.get(f.id)
            decision = entry.get("decision") if isinstance(entry, dict) else "-"
            print(f"{f.id}  {decision or '-'}  {f.issue}  {f.confidence}  {f.asset_id}")
        return 0

    review.serve(out_dir, port=args.port, open_browser=not args.no_browser)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())