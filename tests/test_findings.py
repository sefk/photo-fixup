import json
import os

from photofix.asset import Asset, iso_with_offset
from photofix.findings import (
    Finding,
    confidence_band,
    finding_id,
    make_finding,
    read_assets,
    read_findings,
    write_outputs,
)


def _asset(**overrides) -> Asset:
    base = dict(
        asset_id="sub/a.jpg",
        path="/pics/sub/a.jpg",
        filename="a.jpg",
        date="2011-07-04T03:12:09",
        tz_offset=-25200,
        lat=37.0,
        lon=-122.0,
    )
    base.update(overrides)
    return Asset(**base)


def test_iso_with_offset():
    assert iso_with_offset("2011-07-04T03:12:09", -25200) == "2011-07-04T03:12:09-07:00"
    assert iso_with_offset("2011-07-04T03:12:09", 9 * 3600) == "2011-07-04T03:12:09+09:00"
    assert iso_with_offset("2011-07-04T03:12:09", None) == "2011-07-04T03:12:09"
    assert iso_with_offset(None, -25200) is None


def test_finding_ids_are_stable():
    first = make_finding(_asset(), "date", "date_shifted", {"date": "x"}, 0.86, "why")
    second = make_finding(_asset(), "date", "date_shifted", {"date": "y"}, 0.5, "other")
    other_issue = make_finding(_asset(), "location", "location_missing", None, 0.4, "x")

    assert first.id == second.id == finding_id("sub/a.jpg", "date_shifted")
    assert first.id.startswith("f-") and len(first.id) == 12
    assert other_issue.id != first.id


def test_make_finding_records_current_values():
    finding = make_finding(
        _asset(), "date", "date_mismatch", {"date": "2011-07-04T12:12:09-07:00"},
        0.9142, "gps time is 9h ahead", group="g1",
    )
    assert finding.current == {
        "date": "2011-07-04T03:12:09-07:00",
        "lat": 37.0,
        "lon": -122.0,
    }
    assert finding.confidence == 0.91
    assert finding.group == "g1"

    undated = make_finding(_asset(date=None, tz_offset=None), "date", "date_missing",
                           None, 0.3, "no date anywhere")
    assert undated.current["date"] is None


def test_confidence_bands():
    assert confidence_band(0.0) == "0.00-0.50"
    assert confidence_band(0.49) == "0.00-0.50"
    assert confidence_band(0.5) == "0.50-0.70"
    assert confidence_band(0.7) == "0.70-0.90"
    assert confidence_band(0.89) == "0.70-0.90"
    assert confidence_band(0.9) == "0.90-1.00"
    assert confidence_band(1.0) == "0.90-1.00"


def test_write_outputs(tmp_path):
    out = str(tmp_path / "out")
    assets = [
        _asset(),
        _asset(asset_id="b.jpg", path="/pics/b.jpg", date=None, tz_offset=None),
    ]
    findings = [
        make_finding(assets[0], "date", "date_shifted", {"date": "x"}, 0.95, "e"),
        make_finding(assets[0], "location", "location_outlier", None, 0.6, "e"),
        make_finding(assets[1], "date", "date_missing", None, 0.2, "e"),
    ]

    write_outputs(out, assets, findings, duration_s=1.234, mode="folder", source="/pics")

    for name in ("findings.jsonl", "assets.jsonl", "summary.json"):
        assert os.path.exists(os.path.join(out, name)), name

    rows = read_findings(out)
    assert len(rows) == 3
    assert [r["id"] for r in rows] == sorted(r["id"] for r in rows)
    with open(os.path.join(out, "findings.jsonl"), encoding="utf-8") as handle:
        lines = [line for line in handle.read().splitlines() if line.strip()]
    assert len(lines) == 3
    assert all(json.loads(line)["category"] in ("date", "location") for line in lines)

    reloaded = read_assets(out)
    assert [a.asset_id for a in reloaded] == ["sub/a.jpg", "b.jpg"]
    assert reloaded[0].lon == -122.0

    with open(os.path.join(out, "summary.json"), encoding="utf-8") as handle:
        summary = json.load(handle)

    assert summary["mode"] == "folder"
    assert summary["source"] == "/pics"
    assert summary["assets_scanned"] == 2
    assert summary["findings_total"] == 3
    assert summary["by_issue"] == {"date_missing": 1, "date_shifted": 1, "location_outlier": 1}
    assert summary["by_category"] == {"date": 2, "location": 1}
    assert summary["by_year"] == {"2011": 2, "unknown": 1}
    assert summary["by_confidence"] == {
        "0.00-0.50": 1,
        "0.50-0.70": 1,
        "0.70-0.90": 0,
        "0.90-1.00": 1,
    }
    assert summary["scan_seconds"] == 1.2
    assert summary["generated_at"]
