"""Review decisions, persisted in OUT/decisions.json as
{finding_id: {"decision": "approved"|"rejected", "at": iso8601, "fp": sha1}}.

`fp` fingerprints the proposed and current values the owner reviewed, so an
approval cannot silently apply a different proposal after `analyze` is rerun
(finding ids are stable across reruns, their contents are not)."""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime
from pathlib import Path

VALID = ("approved", "rejected")


def path(out_dir) -> Path:
    return Path(out_dir) / "decisions.json"


def load(out_dir) -> dict[str, dict]:
    p = path(out_dir)
    if not p.exists():
        return {}
    return json.loads(p.read_text())


def fingerprint(finding: dict) -> str:
    """sha1 of the proposed and current values of a finding (dict form)."""
    blob = json.dumps({"proposed": finding.get("proposed"),
                       "current": finding.get("current")}, sort_keys=True)
    return hashlib.sha1(blob.encode()).hexdigest()


def _load_findings(out_dir) -> dict[str, dict]:
    p = Path(out_dir) / "findings.jsonl"
    if not p.exists():
        return {}
    out = {}
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            f = json.loads(line)
            out[f["id"]] = f
    return out


def record(out_dir, ids: list[str], decision: str,
           findings: dict[str, dict] | None = None) -> dict[str, dict]:
    """Record one decision for each id; returns the full updated mapping.

    Each entry stores the fingerprint of the finding as it is now, taken from
    `findings` ({id: finding dict}) or, when None, OUT/findings.jsonl. An id
    with no known finding gets no `fp` (apply treats that as stale)."""
    if decision not in VALID:
        raise ValueError(decision)
    if findings is None:
        findings = _load_findings(out_dir)
    d = load(out_dir)
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    for i in ids:
        d[i] = {"decision": decision, "at": now}
        if i in findings:
            d[i]["fp"] = fingerprint(findings[i])
    p = path(out_dir)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1, sort_keys=True))
    os.replace(tmp, p)
    return d


def approved_ids(out_dir) -> set[str]:
    return {k for k, v in load(out_dir).items() if v.get("decision") == "approved"}
