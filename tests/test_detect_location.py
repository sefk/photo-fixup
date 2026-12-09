import math
import random
import time
from datetime import datetime, timedelta

import pytest

from photofix.detect.location import detect
from photofix.geo import haversine_km, valid
from photofix.model import Asset

NOW = datetime(2026, 12, 1)
T0 = datetime(2020, 6, 1, 12, 0, 0)
YOSEMITE = (37.7412, -119.5934)
SF = (37.7749, -122.4194)
DENVER = (39.7392, -104.9903)
NYC = (40.7128, -74.0060)
SFO = (37.6213, -122.3790)
JFK = (40.6413, -73.7781)


def mk(name, minutes, loc=None, *, cam="iPhone 6", meta=True, screenshot=False,
       scan=False, date=None, seconds=0, tz=None):
    d = date or (T0 + timedelta(minutes=minutes, seconds=seconds))
    return Asset(
        asset_id=name, path=f"/x/{name}.jpg", filename=f"{name}.jpg",
        make="Apple" if "iPhone" in cam else None,
        model=cam if "iPhone" in cam else cam,
        date=d, date_from_metadata=meta,
        lat=loc[0] if loc else None, lon=loc[1] if loc else None,
        is_screenshot=screenshot, is_scan=scan, tz_offset=tz)


def by_id(findings):
    return {f.asset_id: f for f in findings}


def near(loc, dlat=0.0005):
    return (loc[0] + dlat, loc[1])


# ---------------------------------------------------------------- geo

def test_haversine_known_distance():
    assert haversine_km(*SFO, *JFK) == pytest.approx(4150, rel=0.02)
    assert haversine_km(1, 2, 1, 2) == 0


def test_valid():
    assert valid(37.7, -122.4)
    assert not valid(None, 1)
    assert not valid(91, 0)
    assert not valid(0, 181)
    assert not valid(0, 0)
    assert not valid(5e-5, -5e-5)
    assert not valid(float("nan"), 3)
    assert not valid(3, float("inf"))
    assert valid(0, 30)  # equator alone is fine


# ---------------------------------------------------------------- missing

def test_missing_bracketed_close():
    assets = [mk("a", -5, YOSEMITE), mk("p", 0), mk("b", 5, near(YOSEMITE))]
    fs = detect(assets, NOW)
    assert len(fs) == 1
    f = fs[0]
    assert (f.issue, f.asset_id, f.category) == ("location_missing", "p", "location")
    assert f.confidence == 0.85
    assert f.proposed["lat"] == pytest.approx(YOSEMITE[0] + 0.00025, abs=1e-6)
    assert f.proposed["lon"] == pytest.approx(YOSEMITE[1], abs=1e-6)
    assert f.current["lat"] is None
    assert f.group == "event-2020-06-01-11"
    assert f.evidence.startswith("No location; 2 photos within 5 min (iPhone 6)")
    assert "km of each other at" in f.evidence


def test_missing_bracketed_interpolates_by_time():
    a = (37.0, -120.0)
    b = (37.0, -120.0 + 0.0075)   # ~0.66 km apart
    fs = detect([mk("a", -5, a), mk("p", 5), mk("b", 10, b)], NOW)
    assert len(fs) == 1
    # 10 of 15 minutes of the way from a to b
    assert fs[0].proposed["lon"] == pytest.approx(-120.0 + 0.0075 * 10 / 15, abs=1e-6)
    assert fs[0].confidence == 0.85


def test_missing_bracketed_slow_lower_confidence():
    assets = [mk("a", -20, YOSEMITE), mk("p", 0), mk("b", 5, YOSEMITE)]
    f = detect(assets, NOW)[0]
    assert f.confidence == 0.7


def test_missing_bracketed_apart_over_one_km_no_one_side_evidence():
    far = (YOSEMITE[0] + 0.015, YOSEMITE[1])  # ~1.7 km
    assert detect([mk("a", -5, YOSEMITE), mk("p", 0), mk("b", 5, far)], NOW) == []


def test_missing_disagree_over_two_km_no_finding():
    far = (YOSEMITE[0] + 0.05, YOSEMITE[1])  # ~5.5 km
    assert detect([mk("a", -5, YOSEMITE), mk("p", 0), mk("b", 5, far)], NOW) == []


def test_missing_disagreement_blocks_one_side_rule_too():
    far = (YOSEMITE[0] + 0.05, YOSEMITE[1])
    assets = [mk("a1", -8, YOSEMITE), mk("a2", -5, YOSEMITE), mk("p", 0),
              mk("b", 20, far)]
    assert detect(assets, NOW) == []


def test_missing_one_side_two_neighbours():
    assets = [mk("a1", -12, YOSEMITE), mk("a2", -4, near(YOSEMITE, 0.001)), mk("p", 0)]
    f = detect(assets, NOW)[0]
    assert f.asset_id == "p"
    assert f.confidence == 0.6
    # nearest in time
    assert (f.proposed["lat"], f.proposed["lon"]) == (
        round(YOSEMITE[0] + 0.001, 6), round(YOSEMITE[1], 6))
    assert "2 photos within 12 min" in f.evidence


def test_missing_one_side_after():
    assets = [mk("p", 0), mk("b1", 3, YOSEMITE), mk("b2", 9, YOSEMITE)]
    f = detect(assets, NOW)[0]
    assert f.confidence == 0.6 and f.asset_id == "p"


def test_missing_one_side_single_neighbour_is_not_enough():
    assert detect([mk("a", -3, YOSEMITE), mk("p", 0)], NOW) == []


def test_missing_one_side_neighbours_too_old_or_spread():
    # second neighbour 20 min away: beyond the 15 min one-sided window
    assert detect([mk("a1", -20, YOSEMITE), mk("a2", -3, YOSEMITE), mk("p", 0)], NOW) == []
    # neighbours 1 km apart: do not agree within 0.5 km
    assets = [mk("a1", -8, YOSEMITE), mk("a2", -4, (YOSEMITE[0] + 0.009, YOSEMITE[1])),
              mk("p", 0)]
    assert detect(assets, NOW) == []


def test_missing_neighbours_beyond_30_minutes():
    assets = [mk("a", -45, YOSEMITE), mk("p", 0), mk("b", 40, YOSEMITE)]
    assert detect(assets, NOW) == []


def test_missing_other_device_counts_and_named():
    assets = [mk("a", -5, YOSEMITE, cam="Pixel 7"), mk("p", 0, cam="Canon EOS"),
              mk("b", 5, YOSEMITE, cam="iPhone 6")]
    f = detect(assets, NOW)[0]
    assert "(Pixel 7, iPhone 6)" in f.evidence


def test_old_camera_photos_without_phones_nearby_nothing():
    assets = [mk(f"c{i}", i * 3, cam="Canon EOS") for i in range(10)]
    assert detect(assets, NOW) == []


def test_missing_untrusted_times_do_not_count():
    # neighbours with file-system dates / screenshots / scans / pre-1990
    bad = [mk("a", -5, YOSEMITE, meta=False), mk("b", 5, YOSEMITE, screenshot=True),
           mk("c", 3, YOSEMITE, scan=True)]
    assert detect(bad + [mk("p", 0)], NOW) == []
    old = [mk("a", 0, YOSEMITE, date=datetime(1985, 1, 1, 10, 0)),
           mk("b", 0, YOSEMITE, date=datetime(1985, 1, 1, 10, 4)),
           mk("p", 0, date=datetime(1985, 1, 1, 10, 2))]
    assert detect(old, NOW) == []


def test_missing_untrusted_candidates_not_flagged():
    nb = [mk("a", -5, YOSEMITE), mk("b", 5, YOSEMITE)]
    cands = [mk("s", 0, screenshot=True), mk("n", 1, meta=False),
             mk("sc", 2, scan=True), mk("old", 0, date=datetime(1980, 1, 1))]
    assert detect(nb + cands, NOW) == []


def test_missing_rounds_to_6dp():
    a = (37.123456789, -120.987654321)
    f = detect([mk("a", -5, a), mk("p", 0), mk("b", 5, a)], NOW)[0]
    assert f.proposed == {"lat": 37.123457, "lon": -120.987654}


def test_missing_unsorted_input_and_stable_ids():
    assets = [mk("b", 5, YOSEMITE), mk("p", 0), mk("a", -5, YOSEMITE)]
    f1 = detect(assets, NOW)
    f2 = detect(list(reversed(assets)), NOW)
    assert [f.id for f in f1] == [f.id for f in f2]
    assert len(f1) == 1


def test_missing_same_timestamp_neighbours():
    assets = [mk("a", 0, YOSEMITE), mk("p", 0), mk("b", 0, YOSEMITE)]
    fs = detect(assets, NOW)
    assert len(fs) == 1 and fs[0].asset_id == "p"


# ---------------------------------------------------------------- invalid

def test_invalid_null_island_with_neighbours_proposes_location():
    assets = [mk("a", -5, YOSEMITE), mk("p", 0, (0.0, 0.0)), mk("b", 5, YOSEMITE)]
    fs = detect(assets, NOW)
    assert len(fs) == 1
    f = fs[0]
    assert f.issue == "location_invalid" and f.asset_id == "p"
    assert f.confidence == 0.8
    assert f.proposed["lat"] == pytest.approx(YOSEMITE[0], abs=1e-6)
    assert f.current["lat"] == 0.0 and f.current["lon"] == 0.0
    assert f.group == "event-2020-06-01-11"
    assert "null island" in f.evidence


@pytest.mark.parametrize("loc", [(0.0, 0.0), (5e-5, -5e-5), (91.0, 10.0),
                                 (10.0, 181.0), (-95.5, 0.0), (float("nan"), 5.0),
                                 (5.0, float("inf"))])
def test_invalid_without_neighbours_proposes_null(loc):
    fs = detect([mk("p", 0, loc)], NOW)
    assert len(fs) == 1
    assert fs[0].issue == "location_invalid"
    assert fs[0].proposed is None
    assert fs[0].confidence == 0.9


def test_invalid_nan_current_is_json_safe():
    import json
    f = detect([mk("p", 0, (float("nan"), 5.0))], NOW)[0]
    json.dumps(f.to_dict(), allow_nan=False)


def test_invalid_applies_to_screenshots_and_untrusted_dates():
    fs = detect([mk("s", 0, (0.0, 0.0), screenshot=True),
                 mk("n", 10, (95.0, 0.0), meta=False),
                 mk("o", 0, (0.0, 0.0), date=datetime(1970, 1, 1))], NOW)
    assert {f.asset_id for f in fs} == {"s", "n", "o"}
    assert all(f.proposed is None and f.confidence == 0.9 for f in fs)


def test_invalid_not_used_as_evidence_and_not_also_missing():
    assets = [mk("i1", -5, (0.0, 0.0)), mk("p", 0), mk("i2", 5, (0.0, 0.0))]
    fs = detect(assets, NOW)
    assert {(f.asset_id, f.issue) for f in fs} == {
        ("i1", "location_invalid"), ("i2", "location_invalid")}


def test_valid_equatorial_location_is_fine():
    assert detect([mk("p", 0, (0.0, 30.0))], NOW) == []


# ---------------------------------------------------------------- outlier

def test_outlier_fast_travel_flagged():
    # Denver is ~1,520 km from San Francisco; 60 min each way
    assets = [mk("a", -60, SF), mk("p", 0, DENVER), mk("b", 60, near(SF))]
    fs = detect(assets, NOW)
    assert len(fs) == 1
    f = fs[0]
    assert (f.issue, f.asset_id) == ("location_outlier", "p")
    assert f.confidence == 0.8
    assert f.proposed["lat"] == pytest.approx(SF[0] + 0.00025, abs=1e-5)
    assert f.current["lat"] == DENVER[0]
    assert "km" in f.evidence and "60 min" in f.evidence and "km/h" in f.evidence


def test_outlier_very_fast_higher_confidence():
    assets = [mk("a", -60, SF), mk("p", 0, NYC), mk("b", 60, SF)]
    f = detect(assets, NOW)[0]
    assert f.issue == "location_outlier" and f.confidence == 0.9


def test_outlier_tiny_gaps_use_one_minute_floor():
    assets = [mk("a", 0, SF, seconds=-20), mk("p", 0, DENVER),
              mk("b", 0, SF, seconds=20)]
    f = detect(assets, NOW)[0]
    assert f.issue == "location_outlier" and f.confidence == 0.9


def test_outlier_other_devices_count_as_neighbours():
    assets = [mk("a", -30, SF, cam="Pixel 7"), mk("p", 0, DENVER),
              mk("b", 30, SF, cam="Canon EOS")]
    assert detect(assets, NOW)[0].issue == "location_outlier"


def test_outlier_not_flagged_when_slow_enough():
    # Denver is ~1,520 km away; 3 hours between photos: also beyond 2 h window
    assets = [mk("a", -180, SF), mk("p", 0, DENVER), mk("b", 180, SF)]
    assert detect(assets, NOW) == []
    # 1 h 59 min each way is ~770 km/h: too slow to be impossible
    assets = [mk("a", -119, SF), mk("p", 0, DENVER), mk("b", 119, SF)]
    assert detect(assets, NOW) == []


def test_outlier_a_and_b_must_be_close():
    assets = [mk("a", -60, SF), mk("p", 0, DENVER), mk("b", 60, (SF[0] + 0.1, SF[1]))]
    assert detect(assets, NOW) == []  # A and B 11 km apart


def test_outlier_needs_both_neighbours():
    assert detect([mk("a", -60, SF), mk("p", 0, DENVER)], NOW) == []
    assert detect([mk("p", 0, DENVER), mk("b", 60, SF)], NOW) == []


def test_outlier_untrusted_photo_not_flagged():
    assets = [mk("a", -60, SF), mk("p", 0, DENVER, meta=False), mk("b", 60, SF)]
    assert detect(assets, NOW) == []
    assets = [mk("a", -60, SF), mk("p", 0, DENVER, screenshot=True), mk("b", 60, SF)]
    assert detect(assets, NOW) == []


def test_flight_sfo_to_jfk_is_not_an_outlier():
    assets = [mk("s1", 0, SFO), mk("s2", 5, SFO), mk("s3", 12, near(SFO)),
              mk("j1", 140, JFK), mk("j2", 146, JFK), mk("j3", 160, near(JFK))]
    assert detect(assets, NOW) == []


def test_flight_with_single_arrival_photo_then_more_nothing():
    # arrival photo is the start of a consistent cluster
    assets = [mk("s1", 0, SFO), mk("s2", 6, SFO), mk("j1", 119, JFK),
              mk("j2", 125, JFK), mk("j3", 131, JFK)]
    assert detect(assets, NOW) == []


def test_outlier_pair_of_consecutive_far_photos_is_not_flagged():
    # two photos at the new place: P's next neighbour is near P -> real travel
    assets = [mk("a", -60, SF), mk("p1", 0, DENVER), mk("p2", 1, DENVER),
              mk("b", 60, SF)]
    assert detect(assets, NOW) == []


def test_invalid_beats_outlier_and_one_finding_per_asset():
    assets = [mk("a", -60, SF), mk("p", 0, DENVER), mk("b", 60, SF),
              mk("n", 2, (0.0, 0.0))]
    fs = detect(assets, NOW)
    ids = [f.asset_id for f in fs]
    assert len(ids) == len(set(ids))
    assert by_id(fs)["n"].issue == "location_invalid"


# ------------------------------------------------- outlier tuning (round 2)

def with_acc(a, acc):
    a.extra["gps_accuracy"] = acc
    return a


def test_outlier_uncorroborated_control_fires():
    assets = [mk("a", -10, SF), mk("p", 0, DENVER), mk("b", 10, SF)]
    assert detect(assets, NOW)[0].issue == "location_outlier"


def test_outlier_corroborated_by_farther_photo_is_not_flagged():
    # q (another phone, 25 min before) is near p although a and b are not:
    # the two phones disagree, so p is not an uncorroborated outlier.
    assets = [mk("q", -25, near(DENVER), cam="iPhone"), mk("a", -10, SF),
              mk("p", 0, DENVER), mk("b", 10, SF)]
    assert [f for f in detect(assets, NOW) if f.issue == "location_outlier"] == []


def test_outlier_corroboration_after_p_and_window_edge():
    assets = [mk("a", -10, SF), mk("p", 0, DENVER), mk("b", 10, SF),
              mk("q", 29, DENVER, cam="Pixel 7")]
    assert [f for f in detect(assets, NOW) if f.issue == "location_outlier"] == []
    # a corroborator more than 30 min away does not count
    assets = [mk("a", -10, SF), mk("p", 0, DENVER), mk("b", 10, SF),
              mk("q", 31, DENVER, cam="Pixel 7")]
    assert detect(assets, NOW)[0].issue == "location_outlier"


def test_outlier_corroboration_needs_to_be_within_5km():
    assets = [mk("q", -25, (DENVER[0] + 0.1, DENVER[1])),  # ~11 km away
              mk("a", -10, SF), mk("p", 0, DENVER), mk("b", 10, SF)]
    assert detect(assets, NOW)[0].issue == "location_outlier"


def test_outlier_interleaved_original_iphones_not_flagged():
    # the real-library false alarm: two first-gen iPhones with coarse fixes
    # 55 km apart, shooting the same minutes, interleaved
    x, y = (36.2398, -121.3090), (36.3713, -121.9030)
    assets = []
    for i in range(6):
        assets.append(mk(f"x{i}", 2 * i, x, cam="iPhone"))
        assets.append(mk(f"y{i}", 2 * i + 1, y, cam="iPhone"))
    assert detect(assets, NOW) == []


@pytest.mark.parametrize("coarse", ["a", "p", "b"])
def test_outlier_first_gen_iphone_is_coarse(coarse):
    cams = {"a": "iPhone 6", "p": "iPhone 6", "b": "iPhone 6"}
    cams[coarse] = "iPhone"
    assets = [mk("a", -10, SF, cam=cams["a"]), mk("p", 0, DENVER, cam=cams["p"]),
              mk("b", 10, SF, cam=cams["b"])]
    assert detect(assets, NOW) == []


def test_outlier_first_gen_iphone_exact_match_only():
    assets = [mk(n, m, loc, cam="iPhone 3G") for n, m, loc in
              [("a", -10, SF), ("p", 0, DENVER), ("b", 10, SF)]]
    assert detect(assets, NOW)[0].issue == "location_outlier"


def test_outlier_camera_with_mostly_inaccurate_gps_is_coarse():
    # 3 of the camera's 4 located photos report > 1000 m accuracy
    cam = "Pixel 7"
    assets = [with_acc(mk("a", -10, SF, cam=cam), 5000.0),
              with_acc(mk("p", 0, DENVER, cam=cam), 5000.0),
              with_acc(mk("b", 10, SF, cam=cam), 5000.0),
              with_acc(mk("z", 600, near(SF), cam=cam), 5.0)]
    assert detect(assets, NOW) == []


def test_outlier_camera_with_mostly_accurate_gps_is_not_coarse():
    cam = "Pixel 7"
    assets = [with_acc(mk("a", -10, SF, cam=cam), 5.0),
              with_acc(mk("p", 0, DENVER, cam=cam), 5000.0),
              with_acc(mk("b", 10, SF, cam=cam), 5.0),
              with_acc(mk("z", 600, near(SF), cam=cam), 5.0)]
    assert detect(assets, NOW)[0].issue == "location_outlier"


def test_outlier_unknown_accuracy_minus_one_is_ignored():
    assets = [with_acc(mk("a", -10, SF), -1.0), with_acc(mk("p", 0, DENVER), -1.0),
              with_acc(mk("b", 10, SF), None)]
    assert detect(assets, NOW)[0].issue == "location_outlier"


def test_outlier_distance_must_exceed_ten_times_accuracy():
    # SF-Denver is ~1,520 km, so 200 km of reported accuracy (x10) swamps it
    big = [mk("a", -10, SF), with_acc(mk("p", 0, DENVER), 200_000.0), mk("b", 10, SF)]
    assert detect(big, NOW) == []
    big = [with_acc(mk("a", -10, SF), 200_000.0), mk("p", 0, DENVER), mk("b", 10, SF)]
    assert detect(big, NOW) == []
    # 20 km of accuracy (x10 = 200 km) does not
    ok = [mk("a", -10, SF), with_acc(mk("p", 0, DENVER), 20_000.0), mk("b", 10, SF)]
    assert detect(ok, NOW)[0].issue == "location_outlier"


# ------------------------------------------- invalid next to a junk outlier

def test_invalid_gets_proposal_despite_nearby_outlier_photo():
    # fixture trip/IMG_0017: the neighbours include a located photo that is
    # itself an outlier (Paris); it must not make the neighbours "disagree"
    paris = (48.85, 2.35)
    assets = [mk("x0", -40, YOSEMITE), mk("o", -28, paris),
              mk("x1", -18, near(YOSEMITE)), mk("p", 0, (95.5, YOSEMITE[1])),
              mk("x2", 15, near(YOSEMITE, 0.001))]
    fs = by_id(detect(assets, NOW))
    assert fs["o"].issue == "location_outlier"
    p = fs["p"]
    assert p.issue == "location_invalid"
    assert p.proposed is not None
    assert p.proposed["lat"] == pytest.approx(YOSEMITE[0], abs=0.002)
    assert p.confidence == 0.8
    assert "out of range" in p.evidence and "nearby:" in p.evidence


def test_missing_gets_proposal_despite_nearby_outlier_photo():
    paris = (48.85, 2.35)
    assets = [mk("x0", -40, YOSEMITE), mk("o", -28, paris),
              mk("x1", -18, near(YOSEMITE)), mk("p", 0),
              mk("x2", 15, near(YOSEMITE, 0.001))]
    fs = by_id(detect(assets, NOW))
    assert fs["p"].issue == "location_missing"
    assert fs["o"].issue == "location_outlier"


def test_invalid_unflagged_far_neighbour_still_blocks_proposal():
    # a genuinely disagreeing (non-outlier) neighbour keeps the null proposal
    far = (YOSEMITE[0] + 0.05, YOSEMITE[1])
    assets = [mk("a", -5, YOSEMITE), mk("p", 0, (95.5, 10.0)), mk("b", 5, far)]
    f = by_id(detect(assets, NOW))["p"]
    assert f.proposed is None and f.confidence == 0.9


# ------------------------------------------- cameras that never record GPS

def test_missing_on_camera_that_never_records_location_is_capped():
    assets = [mk("a", -5, YOSEMITE), mk("p", 0, cam="Canon PowerShot S95"),
              mk("b", 5, YOSEMITE)]
    f = detect(assets, NOW)[0]
    assert f.issue == "location_missing" and f.asset_id == "p"
    assert f.confidence == 0.5
    assert f.evidence.endswith(
        "(this camera never records location; inferred from other devices)")
    assert f.proposed["lat"] == pytest.approx(YOSEMITE[0], abs=1e-6)


def test_missing_cap_applies_below_threshold_confidence_unchanged():
    # one-side evidence is already 0.6 -> 0.5; a 0.4 would stay (min, not set)
    assets = [mk("a1", -12, YOSEMITE), mk("a2", -4, YOSEMITE),
              mk("p", 0, cam="Canon PowerShot S95")]
    assert detect(assets, NOW)[0].confidence == 0.5


def test_missing_phone_that_lost_gps_keeps_confidence():
    # the iPhone has located photos elsewhere in the scan, so it records GPS
    assets = [mk("a", -5, YOSEMITE, cam="Pixel 7"), mk("p", 0, cam="iPhone 6"),
              mk("b", 5, YOSEMITE, cam="Pixel 7"),
              mk("far", 3 * 24 * 60, SF, cam="iPhone 6")]
    f = [x for x in detect(assets, NOW) if x.asset_id == "p"][0]
    assert f.confidence == 0.85
    assert "never records" not in f.evidence


def test_missing_gps_camera_check_uses_all_assets_not_just_trusted():
    # the camera's only located photo is a screenshot-flagged one: still a
    # device that records GPS
    assets = [mk("a", -5, YOSEMITE, cam="Pixel 7"), mk("p", 0, cam="Canon X"),
              mk("b", 5, YOSEMITE, cam="Pixel 7"),
              mk("s", 5000, SF, cam="Canon X", screenshot=True)]
    f = [x for x in detect(assets, NOW) if x.asset_id == "p"][0]
    assert f.confidence == 0.85


def test_invalid_findings_not_capped_for_gpsless_camera():
    assets = [mk("a", -5, YOSEMITE), mk("p", 0, (0.0, 0.0), cam="Canon X"),
              mk("b", 5, YOSEMITE)]
    f = by_id(detect(assets, NOW))["p"]
    assert f.issue == "location_invalid" and f.confidence == 0.8


# ------------------------------------------------ timezones (round 4)

PDT, CEST, EEST, EDT = -7 * 3600, 2 * 3600, 3 * 3600, -4 * 3600
ATHENS = (35.3391, 25.1333)


def test_outlier_other_timezone_is_not_flagged():
    # P in Greece (+03:00) at 17:52 local; neighbours at ~17:08 / 18:22 local in
    # California (-07:00): in real time they are 10 h apart
    assets = [mk("a", -44, SF, tz=PDT, cam="iPhone 15 Pro"),
              mk("p", 0, ATHENS, tz=EEST, cam="iPhone 15 Pro"),
              mk("b", 30, near(SF), tz=PDT, cam="iPhone 15 Pro")]
    assert detect(assets, NOW) == []


def test_outlier_same_naive_clock_still_flagged_when_offsets_agree():
    assets = [mk("a", -10, SF, tz=PDT), mk("p", 0, DENVER, tz=PDT),
              mk("b", 10, SF, tz=PDT)]
    assert detect(assets, NOW)[0].issue == "location_outlier"


def test_outlier_utc_gap_over_window_is_not_flagged():
    # P's tz differs from A's but equals B's; A is 10 h away in UTC
    assets = [mk("a", -10, SF, tz=PDT), mk("p", 0, DENVER, tz=EEST),
              mk("b", 10, SF, tz=EEST)]
    assert detect(assets, NOW) == []


def test_outlier_uses_utc_gap_for_speed():
    # A is in a timezone 2 h ahead: naive gap 10 min, real gap 130 min
    # (> 2 h window) -> no finding; naive gaps alone would have flagged it
    assets = [mk("a", -10, SF, tz=-5 * 3600), mk("p", 0, DENVER, tz=-7 * 3600),
              mk("b", 10, SF, tz=-7 * 3600)]
    assert detect(assets, NOW) == []
    # with the same offsets on both sides the naive result is unchanged
    assets = [mk("a", -10, SF, tz=PDT), mk("p", 0, DENVER, tz=PDT),
              mk("b", 10, SF, tz=PDT)]
    assert detect(assets, NOW)[0].issue == "location_outlier"


def test_outlier_p_offset_differing_from_both_neighbours_not_flagged():
    assets = [mk("a", -10, SF, tz=PDT), mk("p", 0, DENVER, tz=EDT),
              mk("b", 10, SF, tz=PDT + 0)]
    assert detect(assets, NOW) == []


def test_outlier_unknown_offsets_fall_back_to_naive():
    assets = [mk("a", -10, SF), mk("p", 0, DENVER, tz=PDT), mk("b", 10, SF)]
    assert detect(assets, NOW)[0].issue == "location_outlier"
    assets = [mk("a", -10, SF, tz=PDT), mk("p", 0, DENVER), mk("b", 10, SF, tz=PDT)]
    assert detect(assets, NOW)[0].issue == "location_outlier"


def test_missing_in_other_timezone_is_skipped():
    assets = [mk("a", -5, YOSEMITE, tz=PDT), mk("p", 0, tz=CEST),
              mk("b", 5, YOSEMITE, tz=PDT)]
    assert detect(assets, NOW) == []


def test_missing_same_timezone_found():
    assets = [mk("a", -5, YOSEMITE, tz=PDT), mk("p", 0, tz=PDT),
              mk("b", 5, YOSEMITE, tz=PDT)]
    assert detect(assets, NOW)[0].issue == "location_missing"


def test_missing_matches_if_any_known_neighbour_shares_the_offset():
    assets = [mk("a", -5, YOSEMITE, tz=CEST), mk("p", 0, tz=PDT),
              mk("b", 5, YOSEMITE, tz=PDT)]
    assert detect(assets, NOW)[0].issue == "location_missing"


def test_missing_fixture_like_mix_phone_with_offset_camera_without():
    # folder mode: iPhone photos carry an offset, the Canon has none
    assets = [mk("ph1", -6, YOSEMITE, tz=PDT, cam="iPhone 6"),
              mk("cam", 0, cam="Canon PowerShot S95"),
              mk("ph2", 6, near(YOSEMITE), tz=PDT, cam="iPhone 6"),
              mk("ph3", 400, SF, tz=PDT, cam="iPhone 6")]
    fs = [f for f in detect(assets, NOW) if f.asset_id == "cam"]
    assert len(fs) == 1 and fs[0].issue == "location_missing"
    # and the other way round: a phone without a recorded offset
    assets = [mk("c1", -6, YOSEMITE, cam="Pixel 7"),
              mk("p", 0, tz=PDT, cam="iPhone 6"),
              mk("c2", 6, YOSEMITE, cam="Pixel 7"),
              mk("far", 400, SF, tz=PDT, cam="iPhone 6")]
    fs = [f for f in detect(assets, NOW) if f.asset_id == "p"]
    assert len(fs) == 1


def test_invalid_proposal_skipped_when_neighbours_in_other_timezone():
    assets = [mk("a", -5, YOSEMITE, tz=PDT), mk("p", 0, (95.5, 0.0), tz=CEST),
              mk("b", 5, YOSEMITE, tz=PDT)]
    f = by_id(detect(assets, NOW))["p"]
    assert f.issue == "location_invalid" and f.proposed is None


# ---------------------------------------------------------------- perf

def test_perf_100k_assets():
    rnd = random.Random(7)
    assets = []
    t = datetime(2015, 1, 1)
    cams = ["iPhone 6", "Canon EOS", "Pixel 7"]
    lat, lon = 37.0, -122.0
    for i in range(100_000):
        if rnd.random() < 0.01:   # new place every ~100 photos
            lat, lon = rnd.uniform(-60, 60), rnd.uniform(-170, 170)
            t += timedelta(hours=rnd.uniform(3, 30))
        t += timedelta(seconds=rnd.expovariate(1 / 60))
        located = rnd.random() < 0.6
        loc = (lat + rnd.gauss(0, 0.001), lon + rnd.gauss(0, 0.001)) if located else None
        if located and rnd.random() < 0.005:
            loc = (0.0, 0.0)
        assets.append(Asset(
            asset_id=f"a{i}", path=f"/x/{i}.jpg", filename=f"{i}.jpg",
            model=rnd.choice(cams), date=t, date_from_metadata=rnd.random() < 0.95,
            lat=loc[0] if loc else None, lon=loc[1] if loc else None))
    start = time.perf_counter()
    fs = detect(assets, NOW)
    elapsed = time.perf_counter() - start
    assert elapsed < 10, f"took {elapsed:.1f}s"
    assert len(fs) > 0
    assert len({f.asset_id for f in fs}) == len(fs)
