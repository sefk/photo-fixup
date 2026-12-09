"""location_invalid, location_missing and location_outlier."""

import time
from datetime import datetime, timedelta

from photofix.asset import Asset
from photofix.detect import run_all
from photofix.detect_location import (
    check_locations,
    events_for,
    haversine_km,
    is_eligible,
    is_valid_location,
)

BASE = datetime(2011, 7, 4, 3, 0, 0)
SF = (37.7749, -122.4194)
SF_NEAR = (37.7760, -122.4180)  # ~0.2 km from SF
NY = (40.7128, -74.0060)
SFO = (37.6213, -122.3790)
LHR = (51.4700, -0.4543)
LONDON = (51.5074, -0.1278)


def at(minutes: int, base: datetime = BASE) -> str:
    return (base + timedelta(minutes=minutes)).isoformat(timespec="seconds")


def make(asset_id: str, minutes: int | None = None, **overrides) -> Asset:
    """An iPhone photo at ``minutes`` past the hour, unless overridden."""

    fields = dict(
        asset_id=f"{asset_id}.jpg",
        path=f"/pics/{asset_id}.jpg",
        filename=f"IMG_{asset_id}.JPG",
        make="Apple",
        model="iPhone 4",
        date=at(minutes) if minutes is not None else None,
        date_source="exif" if minutes is not None else "none",
    )
    fields.update(overrides)
    return Asset(**fields)


def located(asset_id: str, minutes: int, latlon=SF, **overrides) -> Asset:
    lat, lon = latlon
    return make(asset_id, minutes, lat=lat, lon=lon, **overrides)


def issues(findings) -> dict[str, str]:
    return {f.asset_id: f.issue for f in findings}


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def test_haversine_matches_known_distances():
    assert haversine_km(*SF, *SF) == 0.0
    assert abs(haversine_km(0, 0, 0, 1) - 111.19) < 0.5
    assert 8400 < haversine_km(*SFO, *LHR) < 8700


def test_validity_rules():
    assert is_valid_location(located("ok", 0))
    assert not is_valid_location(make("none", 0))
    assert not is_valid_location(make("zero", 0, lat=0.0, lon=0.0))
    assert not is_valid_location(make("nearzero", 0, lat=0.0005, lon=-0.0005))
    assert not is_valid_location(make("lat", 0, lat=123.4, lon=0.5))
    assert not is_valid_location(make("lon", 0, lat=0.5, lon=190.0))
    assert not is_valid_location(make("nan", 0, lat=float("nan"), lon=1.0))
    assert not is_valid_location(make("half", 0, lat=37.0, lon=None))


def test_eligibility():
    assert is_eligible(located("a", 0))
    assert not is_eligible(make("nodate"))
    assert not is_eligible(make("filedate", 0, date_source="file"))
    assert not is_eligible(make("shot", 0, is_screenshot=True))
    assert not is_eligible(make("scan", 0, is_scan=True))


def test_event_ids_break_on_two_hour_gaps():
    assets = [located("a", 0), located("b", 30), located("c", 30 + 121)]
    events = events_for(assets)
    assert events["a.jpg"] == "ev-2011-07-04T030000"
    assert events["b.jpg"] == events["a.jpg"]
    assert events["c.jpg"].startswith("ev-") and events["c.jpg"] != events["a.jpg"]


# --------------------------------------------------------------------------
# location_invalid
# --------------------------------------------------------------------------


def test_null_island_takes_a_nearby_neighbours_location():
    findings = [f for f in check_locations([located("bad", 10, (0.0, 0.0)),
                                            located("good", 7)])]
    assert len(findings) == 1
    finding = findings[0]
    assert finding.issue == "location_invalid"
    assert finding.category == "location"
    assert finding.confidence == 0.95
    assert finding.proposed == {"lat": SF[0], "lon": SF[1]}
    assert "location 0.0,0.0 is null island" in finding.evidence
    assert "iPhone 4" in finding.evidence
    assert finding.current["lat"] == 0.0


def test_out_of_range_latitude_is_invalid():
    findings = check_locations([located("bad", 10, (123.4, -122.4)),
                                located("good", 12)])
    assert len(findings) == 1
    finding = findings[0]
    assert finding.issue == "location_invalid"
    assert "latitude 123.4 out of range" in finding.evidence
    assert finding.proposed == {"lat": SF[0], "lon": SF[1]}


def test_invalid_without_a_neighbour_clears_the_location():
    findings = check_locations([located("bad", 0, (0.0, 0.0)),
                                located("far", 45)])
    assert len(findings) == 1
    finding = findings[0]
    assert finding.issue == "location_invalid"
    assert finding.proposed == {"lat": None, "lon": None}


def test_invalid_applies_to_screenshots_too():
    findings = check_locations([located("shot", 0, (0.0, 0.0),
                                        is_screenshot=True)])
    assert issues(findings) == {"shot.jpg": "location_invalid"}


# --------------------------------------------------------------------------
# location_missing
# --------------------------------------------------------------------------


def test_missing_between_two_agreeing_neighbours():
    findings = check_locations([located("before", 7),
                                make("gap", 10, model="Canon"),
                                located("after", 15, SF_NEAR)])
    assert len(findings) == 1
    finding = findings[0]
    assert finding.issue == "location_missing"
    assert finding.confidence == 0.85
    assert finding.proposed == {"lat": SF[0], "lon": SF[1]}
    assert finding.group == "ev-2011-07-04T030700"  # the event's first photo
    assert finding.evidence == (
        "no location; iPhone 4 photo 3 min earlier at 37.7749,-122.4194 "
        "and 5 min later 0.2 km away"
    )


def test_missing_neighbours_far_apart_drop_to_0_4():
    findings = check_locations([located("before", 7),
                                make("gap", 10),
                                located("after", 13, NY)])
    assert findings[0].confidence == 0.4


def test_missing_agreeing_but_wider_than_ten_minutes_is_0_7():
    findings = check_locations([located("before", 0),
                                make("gap", 20),
                                located("after", 40, SF_NEAR)])
    assert findings[0].confidence == 0.7


def test_missing_with_one_close_neighbour_is_0_6():
    findings = check_locations([make("gap", 20), located("before", 15)])
    assert findings[0].confidence == 0.6
    assert "1 h" not in findings[0].evidence


def test_missing_with_one_neighbour_twenty_minutes_away_is_0_4():
    findings = check_locations([located("before", 0), make("gap", 20)])
    assert len(findings) == 1
    finding = findings[0]
    assert finding.issue == "location_missing"
    assert finding.confidence == 0.4
    assert finding.proposed == {"lat": SF[0], "lon": SF[1]}


def test_missing_does_not_copy_the_location_of_an_outlier():
    # The fixture's case: the photo a minute before this one is planted in
    # Sydney, so it cannot say where the missing one was -- its SF neighbours
    # can.
    sydney = (-33.87, 151.21)
    findings = check_locations(
        [located("before", 0), located("odd", 2, sydney), make("gap", 4),
         located("after", 6)]
    )
    assert issues(findings) == {
        "odd.jpg": "location_outlier",
        "gap.jpg": "location_missing",
    }
    finding = next(f for f in findings if f.asset_id == "gap.jpg")
    assert finding.proposed == {"lat": SF[0], "lon": SF[1]}
    assert "-33.87" not in finding.evidence


def test_missing_with_no_neighbours_is_not_a_finding():
    assert check_locations([make("old", 0), located("muchlater", 60 * 24)]) == []


def test_screenshot_without_location_is_ignored():
    findings = check_locations([located("before", 7),
                                make("shot", 10, is_screenshot=True),
                                located("after", 13)])
    assert findings == []


def test_scan_without_location_is_ignored():
    assert check_locations([make("scan", 10, is_scan=True),
                            located("before", 7)]) == []


# --------------------------------------------------------------------------
# location_outlier
# --------------------------------------------------------------------------


def test_photo_across_the_country_between_two_local_ones():
    findings = check_locations([located("before", 0),
                                located("odd", 5, NY),
                                located("after", 11, SF_NEAR)])
    assert issues(findings) == {"odd.jpg": "location_outlier"}
    finding = findings[0]
    assert finding.confidence == 0.8
    assert finding.proposed == {"lat": SF[0], "lon": SF[1]}
    assert finding.evidence == (
        "location is 4,129 km from photos 5 min before and 6 min after, "
        "which are 0.2 km apart"
    )


def test_a_real_flight_is_not_an_outlier():
    findings = check_locations([located("sfo", 0, SFO),
                                located("lhr", 11 * 60, LHR),
                                located("london", 12 * 60, LONDON)])
    assert findings == []


def test_drift_between_two_distant_places_is_left_alone():
    # Neither neighbour can explain the middle one, so nothing is proposed.
    findings = check_locations([located("sf", 0),
                                located("ny", 5, NY),
                                located("london", 10, LONDON)])
    assert findings == []


def test_neighbours_more_than_six_hours_away_are_not_evidence():
    findings = check_locations([located("before", 0),
                                located("odd", 7 * 60, NY),
                                located("after", 14 * 60)])
    assert findings == []


def test_neighbours_that_are_themselves_travelling_are_not_evidence():
    # The false alarm from the real library: 540 km between the neighbours in
    # a little over two hours is a trip, and this photo took part in it.
    los_angeles = (34.0522, -118.2437)
    findings = check_locations(
        [
            located("before", 0, SF),
            located("odd", 111, NY),  # 1 h 51 min later
            located("after", 138, los_angeles),  # and 27 min after that
        ]
    )
    assert findings == []


def test_neighbours_a_short_hop_apart_are_still_one_place_enough():
    # Under 25 km apart counts as staying put; further than that is travelling.
    hop = (SF[0] + 0.3, SF[1])  # ~33 km north of SF
    assert check_locations([located("before", 0),
                            located("odd", 100, NY),
                            located("after", 200, hop)]) == []
    nearby = (SF[0] + 0.2, SF[1])  # ~22 km north of SF
    assert len(
        check_locations([located("before", 0),
                         located("odd", 100, NY),
                         located("after", 200, nearby)])
    ) == 1


def test_outlier_gaps_are_measured_in_utc_when_the_zones_are_known():
    # Local times span 17 hours, so this looked like different outings; in UTC
    # the three photos are an hour and a minute apart.
    tokyo = (35.6762, 139.6503)
    findings = check_locations(
        [
            located("before", None, SF, date="2011-07-04T05:00:00",
                    date_source="exif", tz_offset=-7 * 3600),
            located("odd", None, tokyo, date="2011-07-04T22:00:00",
                    date_source="exif", tz_offset=9 * 3600),
            located("after", None, SF_NEAR, date="2011-07-04T23:06:00",
                    date_source="exif", tz_offset=9 * 3600),
        ]
    )
    assert issues(findings) == {"odd.jpg": "location_outlier"}
    assert findings[0].evidence.endswith(
        "1 h before and 1 h 6 min after, which are 0.2 km apart"
    )


def test_fast_but_not_faster_than_a_jet_is_not_flagged():
    # 60 km in 5 min is 720 km/h: fast, but a plane does that routinely.
    nearby = (SF[0] + 0.54, SF[1])  # ~60 km north of SF
    assert check_locations([located("before", 0),
                            located("hop", 5, nearby),
                            located("after", 10)]) == []
    # The same hop over an hour is ordinary driving.
    assert check_locations([located("before", 0),
                            located("drive", 60, nearby),
                            located("after", 120)]) == []


# --------------------------------------------------------------------------
# together, and at scale
# --------------------------------------------------------------------------


def test_at_most_one_location_finding_per_asset():
    # Junk coordinates win over "missing" even though both could be said.
    findings = check_locations([located("bad", 0, (0.0, 999.0)),
                                located("before", -5),
                                located("after", 5)])
    assert len(findings) == 1
    assert findings[0].issue == "location_invalid"


def test_run_all_keeps_date_and_location_findings_apart():
    junk = make("junk", None, date_source="file", lat=0.0, lon=0.0)
    findings = run_all([junk])
    by_issue = {f.issue for f in findings if f.asset_id == "junk.jpg"}
    assert by_issue == {"date_missing", "location_invalid"}
    ids = [f.id for f in findings]
    assert ids == sorted(ids)


def test_twenty_thousand_assets_in_a_few_seconds():
    assets = []
    for index in range(20_000):
        lat = 37.0 + (index % 50) * 0.001
        if index % 10 == 0:
            assets.append(make(f"a{index}", index, lat=None, lon=None))
        else:
            assets.append(located(f"a{index}", index, (lat, -122.4)))
    started = time.monotonic()
    findings = check_locations(assets)
    elapsed = time.monotonic() - started
    assert elapsed < 5.0, f"check_locations took {elapsed:.1f}s"
    assert len(findings) == 2_000  # the unlocated ones, nothing else
