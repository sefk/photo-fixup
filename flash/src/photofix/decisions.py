"""Decisions: the owner's approve/reject record for findings.

Lives entirely in ``OUT/decisions.json`` as
``{"<finding id>": {"decision": "approved"|"rejected", "at": ISO, "via": "cli"|"web"}}``.
Nothing may change a photo unless its finding is approved here.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable
from datetime import datetime
from typing import Any

DECISIONS_NAME = "decisions.json"

APPROVED = "approved"
REJECTED = "rejected"


def path_for(out_dir: str) -> str:
    return os.path.join(out_dir, DECISIONS_NAME)


def load_decisions(out_dir: str) -> dict[str, dict[str, Any]]:
    """The decisions recorded so far; empty when there are none."""

    try:
        with open(path_for(out_dir), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict)}


def _save(out_dir: str, decisions: dict[str, dict[str, Any]]) -> None:
    os.makedirs(out_dir, exist_ok=True)
    target = path_for(out_dir)
    tmp = f"{target}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(decisions, handle, indent=2, sort_keys=True)
        handle.write("\n")
    os.replace(tmp, target)


def known_ids(out_dir: str) -> set[str]:
    from .findings import read_findings

    return {
        str(row.get("id"))
        for row in read_findings(out_dir)
        if row.get("id") is not None
    }


def record(
    out_dir: str,
    ids: list[str],
    decision: str,
    via: str = "cli",
) -> int:
    """Approve or reject ``ids``. Returns how many were recorded.

    Raises ValueError (recording nothing) if an id is not in findings.jsonl
    or the decision is not approved/rejected.
    """

    if decision not in (APPROVED, REJECTED):
        raise ValueError(f"unknown decision: {decision}")
    ids = [str(i) for i in ids]
    unknown = sorted({i for i in ids if i not in known_ids(out_dir)})
    if unknown:
        raise ValueError("unknown finding id(s): " + ", ".join(unknown))

    decisions = load_decisions(out_dir)
    stamp = datetime.now().isoformat(timespec="seconds")
    changed = 0
    for finding_id in ids:
        decisions[finding_id] = {"decision": decision, "at": stamp, "via": via}
        changed += 1
    if ids:
        _save(out_dir, decisions)
    return changed


def clear(out_dir: str, ids: list[str]) -> int:
    """Remove decisions for ``ids`` (back to undecided)."""

    decisions = load_decisions(out_dir)
    removed = 0
    for finding_id in [str(i) for i in ids]:
        if decisions.pop(finding_id, None) is not None:
            removed += 1
    if removed:
        _save(out_dir, decisions)
    return removed


def decision_of(out_dir: str, finding_id: str) -> str | None:
    entry = load_decisions(out_dir).get(str(finding_id)) or {}
    value = entry.get("decision")
    return value if value in (APPROVED, REJECTED) else None


def load_findings(out_dir: str | os.PathLike) -> list[dict]:
    """The finding rows in OUT/findings.jsonl (empty when missing/broken)."""

    from .findings import read_findings

    return read_findings(str(out_dir))


def select_ids(
    findings: Iterable[dict],
    *,
    issue: str | None = None,
    min_confidence: float | None = None,
    max_confidence: float | None = None,
    group: str | None = None,
    category: str | None = None,
) -> list[str]:
    """Ids of the findings matching every given filter (bulk selection).

    `category` matches a finding's own category or any category named in its
    evidence (`suspicious_categories`). Findings with no usable confidence are
    never selected by a confidence bound.
    """

    selected: list[str] = []
    for finding in findings:
        if issue is not None and finding.get("issue") != issue:
            continue
        confidence = _confidence(finding)
        if min_confidence is not None:
            if confidence is None or confidence < min_confidence - 1e-9:
                continue
        if max_confidence is not None:
            if confidence is None or confidence > max_confidence + 1e-9:
                continue
        if group is not None and str(finding.get("group") or "") != str(group):
            continue
        if category is not None and not _has_category(finding, category):
            continue
        selected.append(str(finding["id"]))
    return selected


def _confidence(finding: dict) -> float | None:
    try:
        return float(finding.get("confidence", 0.0))
    except (TypeError, ValueError):
        return None


def _has_category(finding: dict, category: str) -> bool:
    if str(finding.get("category") or "") == str(category):
        return True
    evidence = finding.get("evidence")
    if isinstance(evidence, dict):
        categories = evidence.get("suspicious_categories")
        if isinstance(categories, list) and category in [str(c) for c in categories]:
            return True
    return False
