import hashlib
from datetime import datetime

from photofix.findings import (
    finding_id,
    finalize,
    read_assets,
    read_findings,
    summarize,
    write_assets,
    write_findings,
    write_summary,
)
from photofix.model import Asset, Finding


def make_finding(asset_id="a1", issue="date_missing", confidence=0.5, **kw):
    defaults = dict(
        asset_id=asset_id,
        path=f"/photos/{asset_id}.jpg",
        category="date",
        issue=issue,
        current={"date": None, "lat": None, "lon": None},
        proposed=None,
        confidence=confidence,
        evidence="because",
    )
    defaults.update(kw)
    return Finding(**defaults)


def make_asset(asset_id, date=None, **kw):
    defaults = dict(
        asset_id=asset_id,
        path=f"/photos/{asset_id}.jpg",
        kind="photo",
        filename=f"{asset_id}.jpg",
        date=date,
        tz_offset=None,
        date_source="exif",
        exif_date=None,
        gps_utc=None,
        lat=None,
        lon=None,
        make=None,
        model=None,
    )
    defaults.update(kw)
    return Asset(**defaults)


# --- finding_id ---------------------------------------------------------


def test_finding_id_format_and_stability():
    a = finding_id("2F6C1E0A", "date_missing")
    assert a.startswith("f-") and len(a) == 12
    assert a == finding_id("2F6C1E0A", "date_missing")  # stable
    assert a != finding_id("2F6C1E0B", "date_missing")
    assert a != finding_id("2F6C1E0A", "location_missing")


def test_finding_id_matches_sha1():
    asset_id, issue = "abc", "date_mismatch"
    expected = "f-" + hashlib.sha1(f"{asset_id}|{issue}".encode()).hexdigest()[:10]
    assert finding_id(asset_id, issue) == expected


# --- finalize -----------------------------------------------------------


def test_finalize_dedupe_keeps_higher_confidence():
    low = make_finding(confidence=0.3, evidence="weak")
    high = make_finding(confidence=0.86, evidence="strong")
    out = finalize([low, high])
    assert len(out) == 1
    assert out[0].evidence == "strong"
    assert out[0].confidence == 0.86


def test_finalize_dedupe_order_independent():
    a = make_finding(confidence=0.9)
    b = make_finding(confidence=0.2)
    assert finalize([b, a])[0] == finalize([a, b])[0]


def test_finalize_keeps_distinct_issues():
    out = finalize([
        make_finding(issue="date_missing"),
        make_finding(issue="date_mismatch"),
    ])
    assert len(out) == 2
    assert [f.issue for f in out] == ["date_mismatch", "date_missing"]


def test_finalize_assigns_stable_ids():
    out = finalize([make_finding()])
    assert out[0].id == finding_id("a1", "date_missing")


def test_finalize_rounds_and_clamps_confidence():
    out = finalize([
        make_finding(asset_id="a", issue="i1", confidence=0.12345),
        make_finding(asset_id="b", issue="i2", confidence=1.7),
        make_finding(asset_id="c", issue="i3", confidence=-0.5),
    ])
    by_issue = {f.issue: f.confidence for f in out}
    assert by_issue["i1"] == 0.12
    assert by_issue["i2"] == 1.0
    assert by_issue["i3"] == 0.0


def test_finalize_sorts_by_asset_then_issue():
    out = finalize([
        make_finding(asset_id="b", issue="date_missing"),
        make_finding(asset_id="a", issue="date_mismatch"),
        make_finding(asset_id="a", issue="date_missing"),
    ])
    assert [(f.asset_id, f.issue) for f in out] == [
        ("a", "date_mismatch"),  # 'date_mismatch' sorts before 'date_missing'
        ("a", "date_missing"),
        ("b", "date_missing"),
    ]


# --- jsonl round trips --------------------------------------------------


def test_findings_jsonl_round_trip(tmp_path):
    fs = finalize([make_finding(), make_finding(asset_id="a2", issue="location_missing", confidence=0.9)])
    p = tmp_path / "findings.jsonl"
    write_findings(p, fs)
    back = read_findings(p)
    assert back == fs


def test_assets_jsonl_round_trip(tmp_path):
    assets = [
        make_asset("a1", date=datetime(2011, 7, 4, 3, 12, 9), lat=1.0, lon=2.0),
        make_asset("a2"),
    ]
    p = tmp_path / "assets.jsonl"
    write_assets(p, assets)
    back = read_assets(p)
    assert back == assets


# --- summarize ----------------------------------------------------------


def test_summarize_basics(tmp_path):
    assets = [
        make_asset("a1", date=datetime(2011, 7, 4)),
        make_asset("a2", date=datetime(2019, 3, 1)),
        make_asset("a3"),  # no date -> "unknown"
    ]
    findings = finalize([
        make_finding(asset_id="a1", issue="date_missing", confidence=0.4),
        make_finding(asset_id="a1", issue="date_missing", confidence=0.95),
        make_finding(asset_id="a2", issue="date_mismatch", confidence=0.6),
        make_finding(asset_id="a3", issue="location_missing", category="location", confidence=0.9),
    ])
    s = summarize(findings, assets, duration_seconds=12.5, mode="folder", source="/photos")
    assert s["assets_scanned"] == 3
    assert s["findings_total"] == 3
    assert s["by_issue"] == {"date_missing": 1, "date_mismatch": 1, "location_missing": 1}
    assert s["by_category"] == {"date": 2, "location": 1}
    assert s["by_year"] == {"2011": 1, "2019": 1, "unknown": 1}
    assert all(isinstance(k, str) for k in s["by_year"])
    # a1's date_missing dedupes to confidence 0.95, so bands are 0.95, 0.6, 0.9
    assert s["by_confidence"] == {"0.0-0.5": 0, "0.5-0.7": 1, "0.7-0.9": 0, "0.9-1.0": 2}
    assert s["duration_seconds"] == 12.5
    assert s["mode"] == "folder"
    assert s["source"] == "/photos"


def test_summarize_confidence_band_edges():
    assets = []
    findings = []
    for i, conf in enumerate([0.0, 0.49, 0.5, 0.69, 0.7, 0.89, 0.9, 1.0]):
        f = make_finding(asset_id=f"a{i}", issue=f"i{i}", confidence=conf)
        findings.append(f)
    s = summarize(finalize(findings), assets, 0.0, "folder", "x")
    assert s["by_confidence"]["0.0-0.5"] == 2
    assert s["by_confidence"]["0.5-0.7"] == 2
    assert s["by_confidence"]["0.7-0.9"] == 2
    assert s["by_confidence"]["0.9-1.0"] == 2


def test_summarize_all_band_keys_present_when_empty():
    s = summarize([], [], 0.0, "folder", "x")
    assert s["by_confidence"] == {"0.0-0.5": 0, "0.5-0.7": 0, "0.7-0.9": 0, "0.9-1.0": 0}
    assert s["by_issue"] == {}
    assert s["by_year"] == {}


def test_write_summary(tmp_path):
    p = tmp_path / "summary.json"
    write_summary(p, {"a": 1, "b": [1, 2]})
    import json
    text = p.read_text()
    assert '"a": 1' in text  # indent=2 style
    assert json.loads(text) == {"a": 1, "b": [1, 2]}
