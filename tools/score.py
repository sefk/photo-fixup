#!/usr/bin/env python3
"""Score findings.jsonl against a fixture truth file.

    uv run python tools/score.py OUT_DIR TRUTH.json

A finding matches a truth entry when ``asset_id`` and ``issue`` are equal, so
the same photo reported under two issue codes counts once as a true positive
and once as a false positive. For the matched findings that have a known
correct value and a non-null ``proposed``, "value accuracy" counts how many
proposals are right: dates within 120 s, locations within 1 km. Exits 0.
"""

from __future__ import annotations

import json
import math
import os
import sys
from datetime import datetime

DATE_TOLERANCE = 120.0  # seconds
DISTANCE_TOLERANCE_KM = 1.0
EARTH_RADIUS_KM = 6371.0088


# --------------------------------------------------------------------------
# reading inputs
# --------------------------------------------------------------------------


def read_findings(path: str) -> list[dict]:
    findings = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                print(f"skipping unparsable line: {line[:80]}", file=sys.stderr)
                continue
            if isinstance(record, dict):
                findings.append(record)
    return findings


def read_truth(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    errors = data.get("errors") if isinstance(data, dict) else data
    return [e for e in (errors or []) if isinstance(e, dict)]


# --------------------------------------------------------------------------
# comparing values
# --------------------------------------------------------------------------


def parse_date(value: object) -> datetime | None:
    """The date part of an ISO timestamp, seconds at best, offset ignored."""

    if value is None:
        return None
    text = str(value).strip().replace(" ", "T", 1)
    try:
        return datetime.strptime(text[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = (math.sin(dphi / 2) ** 2
         + math.cos(phi1) * math.cos(phi2) * math.sin(dlmb / 2) ** 2)
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))


def _to_float(value: object) -> float | None:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return None if math.isnan(number) else number


def value_correct(truth_value: dict, proposed: dict) -> bool:
    """Does the proposal match the truth: a date within 120 s or a point within 1 km?"""

    if "date" in truth_value and truth_value["date"] is not None:
        want = parse_date(truth_value.get("date"))
        got = parse_date(proposed.get("date"))
        if want is None or got is None:
            return False
        return abs((want - got).total_seconds()) <= DATE_TOLERANCE

    if "lat" in truth_value or "lon" in truth_value:
        lat, lon = _to_float(truth_value.get("lat")), _to_float(truth_value.get("lon"))
        plat, plon = _to_float(proposed.get("lat")), _to_float(proposed.get("lon"))
        if None in (lat, lon, plat, plon):
            return False
        return haversine_km(lat, lon, plat, plon) <= DISTANCE_TOLERANCE_KM

    return False  # a truth value we do not know how to compare counts as wrong


def has_value(truth_value: object) -> bool:
    return isinstance(truth_value, dict) and any(
        v is not None for v in truth_value.values()
    )


# --------------------------------------------------------------------------
# scoring
# --------------------------------------------------------------------------


def score(findings: list[dict], truth: list[dict]) -> dict:
    """Counts per issue code plus the matched findings worth a value check."""

    truth_keys: dict[tuple[str, str], dict] = {}
    for entry in truth:
        key = (str(entry.get("asset_id")), str(entry.get("issue")))
        truth_keys.setdefault(key, entry)

    seen: set[tuple[str, str]] = set()
    findings_by_key: dict[tuple[str, str], dict] = {}
    for finding in findings:
        key = (str(finding.get("asset_id")), str(finding.get("issue")))
        if key not in seen:
            findings_by_key.setdefault(key, finding)
        seen.add(key)

    codes = {key[1] for key in truth_keys} | {key[1] for key in seen}
    per_code: dict[str, dict] = {}
    matched: list[tuple[dict, dict]] = []
    false_positives: list[dict] = []
    false_negatives: list[dict] = []

    for code in sorted(codes):
        stats = {"tp": 0, "fp": 0, "fn": 0, "value_checked": 0, "value_right": 0}
        per_code[code] = stats
        for key, entry in truth_keys.items():
            if key[1] != code:
                continue
            finding = findings_by_key.get(key) if key in seen else None
            if finding is None:
                stats["fn"] += 1
                false_negatives.append(
                    {"asset_id": key[0], "issue": code,
                     "evidence": f"(not reported; true value "
                                 f"{json.dumps(entry.get('true'))})"}
                )
                continue
            stats["tp"] += 1
            matched.append((entry, finding))
            truth_value = entry.get("true")
            proposed = finding.get("proposed")
            if has_value(truth_value) and isinstance(proposed, dict):
                stats["value_checked"] += 1
                if value_correct(truth_value, proposed):
                    stats["value_right"] += 1
        for key in sorted(seen):
            if key[1] != code or key in truth_keys:
                continue
            stats["fp"] += 1
            finding = findings_by_key[key]
            false_positives.append(
                {"asset_id": key[0], "issue": code,
                 "evidence": str(finding.get("evidence") or "")}
            )

    overall = {"tp": 0, "fp": 0, "fn": 0, "value_checked": 0, "value_right": 0}
    for stats in per_code.values():
        for name, value in stats.items():
            overall[name] += value

    return {
        "per_code": per_code,
        "overall": overall,
        "matched": matched,
        "false_positives": false_positives,
        "false_negatives": false_negatives,
    }


def _ratio(numerator: int, denominator: int) -> str:
    return f"{numerator / denominator:.3f}" if denominator else "   -  "


def print_table(title: str, rows: list[tuple[str, dict]]) -> None:
    print(f"\n{title}")
    print(f"{'issue':<20}{'TP':>5}{'FP':>5}{'FN':>5}"
          f"{'prec':>8}{'recall':>8}{'value ok':>16}")
    print("-" * 72)
    for name, stats in rows:
        precision = _ratio(stats["tp"], stats["tp"] + stats["fp"])
        recall = _ratio(stats["tp"], stats["tp"] + stats["fn"])
        value = (f"{stats['value_right']}/{stats['value_checked']} "
                 f"({_ratio(stats['value_right'], stats['value_checked']).strip()})")
        print(f"{name:<20}{stats['tp']:>5}{stats['fp']:>5}{stats['fn']:>5}"
              f"{precision:>8}{recall:>8}{value:>16}")


def print_lists(result: dict) -> None:
    for label, key in (("false positives", "false_positives"),
                       ("missed (false negatives)", "false_negatives")):
        items = result[key]
        print(f"\n{label}: {len(items)}")
        for item in sorted(items, key=lambda i: (i["issue"], i["asset_id"])):
            evidence = item["evidence"].replace("\n", " ")
            print(f"  {item['issue']:<20}{item['asset_id']}")
            if evidence:
                print(f"      {evidence}")


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[1].strip(), file=sys.stderr)
        return 2
    out_dir, truth_file = argv
    findings_path = os.path.join(out_dir, "findings.jsonl")
    try:
        findings = read_findings(findings_path)
        truth = read_truth(truth_file)
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    result = score(findings, truth)
    print(f"{len(findings)} findings in {findings_path}")
    print(f"{len(truth)} planted errors in {truth_file}")
    print_table("per issue", sorted(result["per_code"].items()))
    print_table("overall", [("ALL", result["overall"])])
    print_lists(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
