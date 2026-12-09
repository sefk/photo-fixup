"""Review decisions, persisted in OUT/decisions.json as
{finding_id: {"decision": "approved"|"rejected", "at": iso8601}}."""
from __future__ import annotations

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


def record(out_dir, ids: list[str], decision: str) -> dict[str, dict]:
    """Record one decision for each id; returns the full updated mapping."""
    if decision not in VALID:
        raise ValueError(decision)
    d = load(out_dir)
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    for i in ids:
        d[i] = {"decision": decision, "at": now}
    p = path(out_dir)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1, sort_keys=True))
    os.replace(tmp, p)
    return d


def approved_ids(out_dir) -> set[str]:
    return {k for k, v in load(out_dir).items() if v.get("decision") == "approved"}
