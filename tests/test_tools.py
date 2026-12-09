"""tools/make_fixture.py and tools/score.py against a real fixture run."""

import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(REPO, "tools")
sys.path.insert(0, TOOLS)

import make_fixture  # noqa: E402
import score  # noqa: E402

# Every issue code the spec says a finding may carry.
SPEC_ISSUES = {
    "date_missing",
    "date_implausible",
    "date_mismatch",
    "date_shifted",
    "location_missing",
    "location_invalid",
    "location_outlier",
}


def test_fixture_truth_lists_every_spec_issue(tmp_path):
    dest = tmp_path / "fx"
    make_fixture.main([str(dest), "--seed", "2"])

    truth_file = make_fixture.truth_path(str(dest))
    assert os.path.dirname(truth_file) == str(tmp_path)  # outside the fixture
    with open(truth_file, encoding="utf-8") as handle:
        data = json.load(handle)

    errors = data["errors"]
    issues = {entry["issue"] for entry in errors}
    assert issues == SPEC_ISSUES

    ids = {entry["asset_id"] for entry in errors}
    for entry in errors:
        assert not os.path.isabs(entry["asset_id"])
        assert os.path.exists(os.path.join(str(dest), entry["asset_id"]))
        assert "true" in entry
    # No file is planted twice, and the fixture really holds files.
    assert len(ids) == len(errors)
    media = [
        name
        for _, _, names in os.walk(str(dest))
        for name in names
    ]
    assert len(media) > 100


def test_score_counts_matches_and_values(tmp_path):
    truth = {
        "errors": [
            {"asset_id": "a.jpg", "issue": "date_missing",
             "true": {"date": "2011-07-04T10:00:00"}},
            {"asset_id": "b.jpg", "issue": "location_outlier",
             "true": {"lat": 37.77, "lon": -122.42}},
            {"asset_id": "c.jpg", "issue": "date_shifted", "true": None},
        ]
    }
    findings = [
        # right value (60 s off), offset suffix ignored
        {"asset_id": "a.jpg", "issue": "date_missing", "evidence": "x",
         "proposed": {"date": "2011-07-04T10:01:00-07:00"}},
        # wrong location (Sydney), so it counts as a value miss
        {"asset_id": "b.jpg", "issue": "location_outlier", "evidence": "y",
         "proposed": {"lat": -33.87, "lon": 151.21}},
        # matched with no known truth value: not value-checked
        {"asset_id": "c.jpg", "issue": "date_shifted", "evidence": "z",
         "proposed": {"date": "2011-07-05T10:00:00"}},
        # a finding nobody planted: false positive
        {"asset_id": "d.jpg", "issue": "location_missing", "evidence": "w",
         "proposed": None},
    ]

    out = tmp_path / "out"
    out.mkdir()
    truth_file = tmp_path / "truth.json"
    with open(out / "findings.jsonl", "w", encoding="utf-8") as handle:
        for finding in findings:
            handle.write(json.dumps(finding) + "\n")
    with open(truth_file, "w", encoding="utf-8") as handle:
        json.dump(truth, handle)

    assert score.main([str(out), str(truth_file)]) == 0

    result = score.score(findings, truth["errors"])
    assert result["overall"]["tp"] == 3
    assert result["overall"]["fp"] == 1
    assert result["overall"]["fn"] == 0
    assert result["overall"]["value_checked"] == 2
    assert result["overall"]["value_right"] == 1
    assert [f["asset_id"] for f in result["false_positives"]] == ["d.jpg"]


def test_score_date_and_location_value_rules():
    assert score.value_correct({"date": "2011-07-04T10:00:00"},
                               {"date": "2011-07-04T10:02:00"})
    assert not score.value_correct({"date": "2011-07-04T10:00:00"},
                                   {"date": "2011-07-04T10:02:01"})
    assert not score.value_correct({"date": "2011-07-04T10:00:00"}, {})
    # about 950 m north of the truth is still inside the kilometre
    assert score.value_correct({"lat": 37.77, "lon": -122.42},
                               {"lat": 37.7786, "lon": -122.42})
    assert not score.value_correct({"lat": 37.77, "lon": -122.42},
                                   {"lat": 37.87, "lon": -122.42})


def test_score_reports_unreadable_inputs(tmp_path):
    missing = tmp_path / "nope"
    assert score.main([str(missing), str(tmp_path / "truth.json")]) == 2
