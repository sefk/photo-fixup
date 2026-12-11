"""Detectors. Each one turns Assets into Findings.

``run_all`` is the entry point the CLI calls; detectors are appended to its
list as they land, so later briefs only add a line here.
"""

from __future__ import annotations

from .asset import Asset
from .detect_dates import check_dates
from .detect_location import check_locations
from .detect_shift import check_shifts
from .findings import Finding

# An asset gets one date finding: the more certain claim about it wins.
DATE_PRIORITY = (
    "date_implausible",
    "date_missing",
    "date_shifted",
    "date_mismatch",
)


def _rank(finding: Finding) -> int:
    try:
        return DATE_PRIORITY.index(finding.issue)
    except ValueError:  # a date issue we do not know about yet
        return len(DATE_PRIORITY)


def run_all(assets: list[Asset]) -> list[Finding]:
    """Run every detector over ``assets`` and return the findings."""

    date_findings = check_dates(assets) + check_shifts(assets)
    # A location finding is about coordinates, so it stands beside the asset's
    # one date finding rather than competing with it.
    location_findings = check_locations(assets)

    best: dict[str, Finding] = {}
    others: list[Finding] = []
    for finding in date_findings:
        if finding.category != "date":
            others.append(finding)
            continue
        current = best.get(finding.asset_id)
        if current is None or _rank(finding) < _rank(current):
            best[finding.asset_id] = finding

    findings = list(best.values()) + others + location_findings
    return sorted(findings, key=lambda f: f.id)
