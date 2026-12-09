"""Detectors. Each one turns Assets into Findings.

The individual detectors land in a later brief; ``run_all`` is the entry point
the CLI calls, so it exists now with an empty result.
"""

from __future__ import annotations

from .asset import Asset
from .findings import Finding


def run_all(assets: list[Asset]) -> list[Finding]:
    """Run every detector over ``assets`` and return the findings."""

    return []
