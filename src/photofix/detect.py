"""Detectors. Each one turns Assets into Findings.

``run_all`` is the entry point the CLI calls; detectors are appended to its
list as they land, so later briefs only add a line here.
"""

from __future__ import annotations

from .asset import Asset
from .detect_dates import check_dates
from .findings import Finding


def run_all(assets: list[Asset]) -> list[Finding]:
    """Run every detector over ``assets`` and return the findings."""

    findings: list[Finding] = []
    findings.extend(check_dates(assets))
    return findings
