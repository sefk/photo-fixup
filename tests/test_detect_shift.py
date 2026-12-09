"""date_shifted: GPS time runs and file sequence numbers."""

from datetime import datetime, timedelta

import pytest

from photofix.asset import Asset
from photofix.detect import run_all
from photofix.detect_dates import check_dates
from photofix.detect_shift import (
    check_shifts,
    device_key,
    group_id,
    runs_for,
    seq_number,
    sets_its_own_clock,
)

HOUR = 3600


def _asset(**overrides) -> Asset:
    base = dict(
        asset_id="a.jpg",
        path="/pics/a.jpg",
        filename="IMG_1234.JPG",
        kind="photo",
        make="Canon",
        model="PowerShot S95",
        date="2011-07-04T10:00:00",
        date_source="exif",
    )
    base.update(overrides)
    return Asset(**base)


def _canon_run(count=5, start_hour=10, tz=-7 * HOUR, gps_lag=None, **extra):
    """``count`` hourly Canon photos; ``gps_lag`` = how far GPS trails."""

    assets = []
    for index in range(count):
        date = datetime(2011, 7, 4, start_hour) + timedelta(hours=index)
        fields = dict(
            asset_id=f"c{index}.jpg",
            path=f"/pics/c{index}.jpg",
            filename=f"IMG_{9000 + index}.JPG",
            make="Canon",
            model="PowerShot S95",
            date=date.isoformat(timespec="seconds"),
            date_source="exif",
            tz_offset=tz,
        )
        if gps_lag is not None and index < len(gps_lag):
            lag = gps_lag[index]
            if lag is not None:
                # date - (gps + tz) == lag  ->  gps = date - tz - lag
                gps = date - timedelta(seconds=lag)
                if tz is not None:
                    gps -= timedelta(seconds=tz)
                fields["gps_utc"] = gps.isoformat(timespec="seconds")
        fields.update(extra)
        assets.append(Asset(**fields))
    return assets


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def test_device_key_and_eligibility():
    assert device_key(_asset()) == "Canon PowerShot S95"
    assert device_key(_asset(make=None, model=None)) == "unknown"
    assert device_key(_asset(make="Canon", model=None)) == "Canon"


def test_runs_split_on_gaps_longer_than_three_hours():
    assets = _canon_run(count=3)
    assets.append(_asset(asset_id="late.jpg", path="/pics/late.jpg",
                         date="2011-07-04T16:00:01"))
    runs = runs_for(assets)
    assert [len(r) for r in runs] == [3, 1]


def test_runs_ignore_ineligible_assets():
    assets = _canon_run(count=2)
    assets.append(_asset(asset_id="f.jpg", path="/pics/f.jpg", date_source="file"))
    assets.append(_asset(asset_id="s.jpg", path="/pics/s.jpg", is_screenshot=True))
    assert [len(r) for r in runs_for(assets)] == [2]


# --------------------------------------------------------------------------
# method A: GPS time
# --------------------------------------------------------------------------


def test_gps_run_shifted_by_nine_hours():
    # 4 of the 5 photos have GPS; every one says the clock is 9h ahead.
    assets = _canon_run(count=5, gps_lag=[9 * HOUR] * 4)
    findings = check_shifts(assets)

    assert len(findings) == 5
    assert {f.issue for f in findings} == {"date_shifted"}
    assert len({f.group for f in findings}) == 1
    assert findings[0].group == group_id("Canon PowerShot S95", "c0.jpg", 9 * HOUR)

    by_asset = {f.asset_id: f for f in findings}
    assert by_asset["c0.jpg"].proposed == {"date": "2011-07-04T01:00:00-07:00"}
    assert by_asset["c4.jpg"].proposed == {"date": "2011-07-04T05:00:00-07:00"}
    assert {f.confidence for f in findings} == {0.85}
    assert findings[0].evidence == (
        "4 of 5 photos from Canon PowerShot S95 in this run have GPS time "
        "9h00m behind the clock; shifted by -9h00m"
    )


def test_many_agreeing_photos_raise_confidence():
    assets = _canon_run(count=12, start_hour=0, gps_lag=[9 * HOUR] * 12)
    findings = check_shifts(assets)
    assert len(findings) == 12
    assert {f.confidence for f in findings} == {0.9}


def test_without_an_offset_the_hours_are_only_a_timezone():
    # date - gps_utc = 7h21m; the nearest quarter hour (7h15m) is a timezone,
    # so what is left over - 6 minutes - is the clock error.
    assets = _canon_run(count=3, tz=None, gps_lag=[7 * HOUR + 1260] * 3)
    findings = check_shifts(assets)

    assert len(findings) == 3
    assert findings[0].group == group_id("Canon PowerShot S95", "c0.jpg", 360)
    assert findings[0].proposed == {"date": "2011-07-04T09:54:00"}
    assert "GPS time 6m behind the clock; shifted by -6m" in findings[0].evidence


def test_scattered_deltas_are_not_a_shift():
    lags = [9 * HOUR, 9 * HOUR, 9 * HOUR, 10 * HOUR]
    assert check_shifts(_canon_run(count=4, gps_lag=lags)) == []


def test_two_gps_photos_are_not_enough():
    assert check_shifts(_canon_run(count=5, gps_lag=[9 * HOUR, 9 * HOUR])) == []


def test_small_deltas_are_clock_jitter():
    assert check_shifts(_canon_run(count=4, gps_lag=[60] * 4)) == []


def test_videos_do_not_contribute_gps_time():
    assets = _canon_run(count=3, gps_lag=[9 * HOUR] * 3)
    for asset in assets:
        asset.kind = "video"
    assert check_shifts(assets) == []


def test_each_device_is_shifted_on_its_own():
    canon = _canon_run(count=3, gps_lag=[9 * HOUR] * 3)
    iphone = _canon_run(
        count=3, start_hour=0, gps_lag=[-5 * HOUR] * 3,
        make="Apple", model="iPhone 4",
    )
    for index, asset in enumerate(iphone):
        asset.asset_id = f"i{index}.jpg"

    findings = check_shifts(canon + iphone)
    assert len(findings) == 6
    assert len({f.group for f in findings}) == 2
    canon_findings = [f for f in findings if f.asset_id.startswith("c")]
    assert all(f.proposed["date"].endswith("-07:00") for f in canon_findings)
    assert sum(1 for f in findings if "+5h00m" in f.evidence) == 3


# --------------------------------------------------------------------------
# method C: file sequence numbers
# --------------------------------------------------------------------------


def _numbered(entries, make="Canon", model="PowerShot S95", tz=None):
    """``entries`` of (sequence number, date[, offset]) as photos from one camera.

    ``tz`` is the UTC offset every asset gets; a per-entry third element wins.
    """

    assets = []
    for entry in entries:
        number, dt = entry[0], entry[1]
        offset = entry[2] if len(entry) > 2 else tz
        name = f"IMG_{number:04d}.JPG"
        assets.append(
            Asset(
                asset_id=name,
                path=f"/pics/{name}",
                filename=name,
                make=make,
                model=model,
                date=dt.isoformat(timespec="seconds"),
                tz_offset=offset,
                date_source="exif",
            )
        )
    return assets


def _hourly(start, first_number, count):
    return [
        (first_number + step, start + timedelta(hours=step)) for step in range(count)
    ]


@pytest.mark.parametrize(
    "name, expected",
    [
        ("IMG_1234.JPG", 1234),
        ("DSC01234.JPG", 1234),
        ("P1010001.JPG", 1010001),
        ("/pics/IMG_0042.jpg", 42),
        ("IMG_1234", 1234),
        ("IMG_12.JPG", None),  # only two digits
        ("vacation.jpg", None),
        ("IMG_20110704_031209.jpg", None),  # a date, not a counter
        ("2011-07-04.jpg", None),
        ("IMG_0042-burst.jpg", None),
        (None, None),
    ],
)
def test_seq_number(name, expected):
    assert seq_number(name) == expected


def test_sequence_block_dated_before_its_neighbours():
    day = datetime(2011, 7, 4)
    assets = _numbered(
        _hourly(day + timedelta(hours=10), 1, 10)  # IMG_0001..0010, 10:00-19:00
        + [  # numbered next, but about 9h too early
            (11, day + timedelta(hours=10, minutes=30)),
            (12, day + timedelta(hours=11, minutes=30)),
            (13, day + timedelta(hours=12, minutes=30)),
        ]
        + _hourly(day + timedelta(hours=22), 14, 7)  # IMG_0014..0020, 22:00 on
    )
    findings = check_shifts(assets)

    assert [f.asset_id for f in sorted(findings, key=lambda f: f.asset_id)] == [
        "IMG_0011.JPG",
        "IMG_0012.JPG",
        "IMG_0013.JPG",
    ]
    assert {f.issue for f in findings} == {"date_shifted"}
    assert len({f.group for f in findings}) == 1
    assert {f.confidence for f in findings} == {0.75}

    by_asset = {f.asset_id: f for f in findings}
    assert by_asset["IMG_0011.JPG"].proposed == {"date": "2011-07-04T19:30:00"}
    assert by_asset["IMG_0013.JPG"].proposed == {"date": "2011-07-04T21:30:00"}
    assert findings[0].evidence == (
        "photos IMG_0011.JPG-IMG_0013.JPG are numbered between "
        "IMG_0010.JPG (2011-07-04T19:00:00) and IMG_0014.JPG "
        "(2011-07-04T22:00:00) but dated 2011-07-04T10:30:00-"
        "2011-07-04T12:30:00"
    )


def test_sequence_shift_takes_the_smallest_offset_that_fits():
    # The neighbours leave a four hour window, so eight hours is enough to
    # put the block between them even though nine would also work.
    day = datetime(2011, 7, 4)
    assets = _numbered(
        _hourly(day + timedelta(hours=10), 1, 10)
        + [
            (11, day + timedelta(hours=11)),
            (12, day + timedelta(hours=12)),
            (13, day + timedelta(hours=13)),
        ]
        + _hourly(day + timedelta(hours=23), 14, 7)
    )
    findings = {f.asset_id: f for f in check_shifts(assets)}
    assert len(findings) == 3
    assert findings["IMG_0011.JPG"].proposed == {"date": "2011-07-04T19:00:00"}


def test_sequence_block_too_wide_for_the_window_is_not_reported():
    # Nothing could be proposed for this block, so nothing is claimed: no
    # offset moves six hours of photos into the neighbours' window.
    day = datetime(2011, 7, 4)
    assets = _numbered(
        _hourly(day + timedelta(hours=10), 1, 10)
        + _hourly(day + timedelta(hours=1), 11, 6)  # six hours, far too early
        + _hourly(day + timedelta(hours=20), 17, 4)
    )
    assert check_shifts(assets) == []


def test_monotonic_sequence_is_left_alone():
    assets = _numbered(_hourly(datetime(2011, 7, 4, 10), 1, 20))
    assert check_shifts(assets) == []


def test_a_jump_in_the_numbers_starts_a_new_chain():
    day = datetime(2011, 7, 4)
    assets = _numbered(
        _hourly(day + timedelta(hours=10), 1, 3)  # IMG_0001..0003
        + _hourly(day + timedelta(hours=1), 40, 3)  # a jump: 0040..0042, early
        + _hourly(day + timedelta(hours=13), 43, 3)
    )
    # The early block has no predecessor inside its own chain, so nothing is
    # claimed about it.
    assert check_shifts(assets) == []


def test_shifted_block_at_the_end_of_a_chain_is_not_flagged():
    day = datetime(2011, 7, 4)
    assets = _numbered(
        _hourly(day + timedelta(hours=10), 1, 7) + _hourly(day, 8, 3)
    )
    assert check_shifts(assets) == []


def test_reused_sequence_numbers_skip_the_whole_chain():
    """Two cameras of one model share numbers, so the chain means nothing."""

    day = datetime(2011, 7, 4)
    entries = (
        _hourly(day + timedelta(hours=10), 1, 10)
        + [(11, day + timedelta(hours=10, minutes=30)),
           (12, day + timedelta(hours=11, minutes=30)),
           (13, day + timedelta(hours=12, minutes=30))]
        + _hourly(day + timedelta(hours=22), 14, 7)
    )
    assets = _numbered(entries)
    assert len(check_shifts(assets)) == 3  # the block is reported on its own

    # A second camera's IMG_0005, taken months later, lands in this chain.
    assets.append(
        Asset(
            asset_id="other-IMG_0005.jpg",
            path="/pics/other/IMG_0005.JPG",
            filename="IMG_0005.JPG",
            make="Canon",
            model="PowerShot S95",
            date="2016-05-07T16:01:06",
            date_source="exif",
        )
    )
    assert check_shifts(assets) == []


def test_one_photo_between_neighbours_is_not_a_shift():
    # The shape of the common false alarm: a single unrelated photo, numbered
    # in sequence, dated months away from its neighbours.
    assets = _numbered(
        [
            (174, datetime(2015, 11, 26, 12, 20)),
            (175, datetime(2015, 11, 26, 12, 22)),
            (176, datetime(2015, 11, 26, 12, 22, 28)),
            (177, datetime(2016, 5, 7, 16, 1, 6)),
            (178, datetime(2015, 11, 26, 12, 27)),
        ]
    )
    assert check_shifts(assets) == []


def test_dates_before_digital_cameras_are_left_out_of_method_c():
    def shifted_run(year: int):
        day = datetime(year, 7, 4)
        return _numbered(
            _hourly(day + timedelta(hours=10), 1, 10)
            + [(11, day + timedelta(hours=10, minutes=30)),
               (12, day + timedelta(hours=11, minutes=30)),
               (13, day + timedelta(hours=12, minutes=30))]
            + _hourly(day + timedelta(hours=22), 14, 7)
        )

    assert len(check_shifts(shifted_run(2011))) == 3
    # A 1994 date is judged by date_implausible, not by its neighbours.
    assert check_shifts(shifted_run(1994)) == []


def test_sequence_shifts_are_per_camera():
    day = datetime(2011, 7, 4)
    entries = (
        _hourly(day + timedelta(hours=10), 1, 10)
        + [(11, day + timedelta(hours=10, minutes=30)),
           (12, day + timedelta(hours=11, minutes=30)),
           (13, day + timedelta(hours=12, minutes=30))]
        + _hourly(day + timedelta(hours=22), 14, 7)
    )
    canon = _numbered(entries)
    # The same numbers on another camera say nothing about this one.
    nikon = _numbered(_hourly(day + timedelta(hours=10), 1, 20), make="Nikon")
    assert len(check_shifts(canon + nikon)) == 3


def test_a_trip_abroad_is_in_order_once_offsets_are_subtracted():
    """A real library: New Zealand photos out of order only in local time."""

    entries = [
        (4121, datetime(2019, 12, 31, 14, 50, 20), -8 * HOUR),
        (4122, datetime(2019, 12, 31, 15, 20, 20), -8 * HOUR),
        (4123, datetime(2019, 12, 31, 15, 50, 20), -8 * HOUR),
        # Two photos taken in New Zealand (+13:00) whose UTC instants sit
        # exactly where their numbers say they should.
        (4124, datetime(2020, 1, 1, 16, 23, 19), 13 * HOUR),
        (4125, datetime(2020, 1, 1, 16, 25, 41), 13 * HOUR),
        (4133, datetime(2020, 1, 1, 13, 1, 4), -8 * HOUR),
        (4134, datetime(2020, 1, 1, 13, 31, 4), -8 * HOUR),
    ]
    assert check_shifts(_numbered(entries, make="Apple", model="iPhone 11")) == []

    # Read as plain local time the same photos look like a block that is hours
    # out of place, which is the false alarm this brief is about.
    naive = _numbered([(n, d) for n, d, _ in entries], make="Apple", model="iPhone 11")
    assert sorted(f.asset_id for f in check_shifts(naive)) == [
        "IMG_4124.JPG",
        "IMG_4125.JPG",
    ]


def test_offsets_are_subtracted_before_comparing_with_neighbours():
    """Two offsets out of seven: too few to excuse the device, enough to use."""

    entries = [
        (1, datetime(2020, 1, 1, 10, 0), None),
        (2, datetime(2020, 1, 1, 11, 0), None),
        (3, datetime(2020, 1, 1, 12, 0), None),
        # 03:00 and 04:00 UTC on the 1st, written as +13:00 wall clock.
        (4, datetime(2020, 1, 2, 5, 0), 13 * HOUR),
        (5, datetime(2020, 1, 2, 6, 0), 13 * HOUR),
        (6, datetime(2020, 1, 1, 21, 0), None),
        (7, datetime(2020, 1, 1, 22, 0), None),
    ]
    phone = _numbered(entries, make="Apple", model="iPhone 11")
    assert check_shifts(phone) == []

    # Read as local time the same block is nine hours too late, and is found.
    naive = _numbered(
        [(n, d) for n, d, _ in entries], make="Apple", model="iPhone 11"
    )
    findings = check_shifts(naive)
    assert sorted(f.asset_id for f in findings) == [
        "IMG_0004.JPG",
        "IMG_0005.JPG",
    ]


def test_camera_block_shifted_by_nine_hours_is_still_found():
    """No offsets anywhere: judged exactly as it always was."""

    day = datetime(2011, 7, 4)
    assets = _numbered(
        _hourly(day + timedelta(hours=10), 1, 10)  # IMG_0001..0010, 10:00-19:00
        + [  # numbered next, but about 9h too early
            (11, day + timedelta(hours=10, minutes=30)),
            (12, day + timedelta(hours=11, minutes=30)),
            (13, day + timedelta(hours=12, minutes=30)),
        ]
        + _hourly(day + timedelta(hours=22), 14, 7)  # IMG_0014..0020, 22:00 on
    )
    assert all(a.tz_offset is None for a in assets)

    findings = check_shifts(assets)
    assert sorted(f.asset_id for f in findings) == [
        "IMG_0011.JPG",
        "IMG_0012.JPG",
        "IMG_0013.JPG",
    ]
    by_asset = {f.asset_id: f for f in findings}
    assert by_asset["IMG_0011.JPG"].proposed == {"date": "2011-07-04T19:30:00"}
    assert by_asset["IMG_0013.JPG"].proposed == {"date": "2011-07-04T21:30:00"}
    assert findings[0].evidence == (
        "photos IMG_0011.JPG-IMG_0013.JPG are numbered between "
        "IMG_0010.JPG (2011-07-04T19:00:00) and IMG_0014.JPG "
        "(2011-07-04T22:00:00) but dated 2011-07-04T10:30:00-"
        "2011-07-04T12:30:00"
    )


def test_devices_that_set_their_own_clock_are_left_out_of_method_c():
    """Network-time dates mean the numbers add nothing GPS time does not say."""

    day = datetime(2020, 1, 4)
    entries = (
        _hourly(day + timedelta(hours=10), 1, 10)
        + [(11, day + timedelta(hours=10, minutes=30)),
           (12, day + timedelta(hours=11, minutes=30)),
           (13, day + timedelta(hours=12, minutes=30))]
        + _hourly(day + timedelta(hours=22), 14, 7)
    )

    # The same shape of block a camera would be reported for.
    assert len(check_shifts(_numbered(entries))) == 3
    phone = _numbered(entries, make="Apple", model="iPhone 11", tz=-8 * HOUR)
    assert check_shifts(phone) == []


def test_more_than_half_with_offsets_means_a_self_setting_clock():
    group = _canon_run(count=4, tz=None)
    assert not sets_its_own_clock(group)

    group[0].tz_offset = -8 * HOUR
    assert not sets_its_own_clock(group)  # one of four
    group[1].tz_offset = -8 * HOUR
    assert not sets_its_own_clock(group)  # exactly half is not more than half
    group[2].tz_offset = -8 * HOUR
    assert sets_its_own_clock(group)  # three of four
    assert sets_its_own_clock(_canon_run(count=1, tz=-8 * HOUR))
    assert not sets_its_own_clock([])


# --------------------------------------------------------------------------
# method D: embedded dates that all disagree by the same span
# --------------------------------------------------------------------------

_D5000_GAP = 39003 * HOUR + 57 * 60  # one real library's constant error


def _embedded(count=6, gap=_D5000_GAP, start=datetime(2009, 1, 2, 8, 27, 35),
              first=0, tz=None, make="Nikon", model="D5000"):
    """``count`` hourly photos whose shown date is ``gap`` off their own EXIF.

    Stands in for a camera whose clock was wrong (or whose dates were adjusted
    in bulk): every file agrees with the next, and all of them disagree with
    what Photos shows.
    """

    assets = []
    for index in range(first, first + count):
        date = start + timedelta(hours=index - first)
        name = f"pic-{index:02d}.JPG"
        exif = date + timedelta(seconds=gap)
        assets.append(
            Asset(
                asset_id=name,
                path=f"/pics/{name}",
                filename=name,
                make=make,
                model=model,
                date=date.isoformat(timespec="seconds"),
                exif_date=exif.isoformat(timespec="seconds"),
                date_source="photos",
                tz_offset=tz,
            )
        )
    return assets


def test_embedded_run_of_six_is_one_group():
    assets = _embedded(count=6, tz=-8 * HOUR)
    findings = check_shifts(assets)

    assert len(findings) == 6
    assert {f.issue for f in findings} == {"date_shifted"}
    assert len({f.group for f in findings}) == 1
    assert {f.confidence for f in findings} == {0.7}
    assert findings[0].group == group_id("Nikon D5000", "pic-00.JPG", _D5000_GAP)

    by_asset = {f.asset_id: f for f in findings}
    for asset in assets:
        assert by_asset[asset.asset_id].proposed == {
            "date": f"{asset.exif_date}-08:00"
        }

    assert findings[0].evidence == (
        "6 photos from Nikon D5000 show a date 39003h 57m earlier than the "
        "date embedded in each file; the embedded dates are consistent with "
        "each other"
    )


def test_a_run_of_five_is_enough():
    assert len(check_shifts(_embedded(count=5))) == 5


def test_four_photos_are_rule_fours_business_not_an_embedded_run():
    assets = _embedded(count=4)
    assert check_shifts(assets) == []

    date_findings = check_dates(assets, now=datetime(2026, 12, 1))
    assert len(date_findings) == 4
    assert {f.issue for f in date_findings} == {"date_mismatch"}


def test_only_the_repeated_gap_becomes_an_embedded_run():
    many = _embedded(count=5)
    few = _embedded(count=3, first=5, gap=-_D5000_GAP,
                    start=datetime(2015, 5, 1, 9, 0, 0))
    # A minute of jitter and a plain timezone: neither says anything about
    # this camera's clock.
    noise = _embedded(count=1, first=8, gap=30) + _embedded(
        count=1, first=9, gap=7 * HOUR, start=datetime(2015, 5, 1, 9, 0, 0)
    )

    findings = check_shifts(many + few + noise)
    assert sorted(f.asset_id for f in findings) == [
        "pic-00.JPG",
        "pic-01.JPG",
        "pic-02.JPG",
        "pic-03.JPG",
        "pic-04.JPG",
    ]
    assert len({f.group for f in findings}) == 1


def test_embedded_runs_are_per_camera():
    nikon = _embedded(count=5)
    canon = _embedded(count=4, first=20, make="Canon", model="PowerShot S95")
    findings = check_shifts(nikon + canon)
    assert sorted(f.asset_id for f in findings) == [
        "pic-00.JPG",
        "pic-01.JPG",
        "pic-02.JPG",
        "pic-03.JPG",
        "pic-04.JPG",
    ]


# --------------------------------------------------------------------------
# priority across the date detectors (detect.run_all)
# --------------------------------------------------------------------------


def test_a_shift_beats_the_per_photo_mismatch_it_explains():
    assets = _canon_run(count=4, gps_lag=[9 * HOUR] * 4)
    assert {f.issue for f in check_dates(assets)} == {"date_mismatch"}

    findings = run_all(assets)
    assert len(findings) == 4
    assert {f.issue for f in findings} == {"date_shifted"}
    assert [f.id for f in findings] == sorted(f.id for f in findings)


def test_an_implausible_date_beats_the_shift_around_it():
    # An iPhone 4S dated 2009: the date cannot be right, whatever the run says.
    assets = _canon_run(
        count=4, start_hour=10, gps_lag=[9 * HOUR] * 4,
        make="Apple", model="iPhone 4S",
    )
    for index, asset in enumerate(assets):
        asset.date = f"2009-05-01T{10 + index:02d}:00:00"
        gps = datetime.fromisoformat(asset.date) - timedelta(seconds=9 * HOUR)
        asset.gps_utc = (gps - timedelta(seconds=-7 * HOUR)).isoformat(
            timespec="seconds"
        )

    assert {f.issue for f in check_dates(assets)} == {"date_implausible"}
    assert len(check_shifts(assets)) == 4

    findings = run_all(assets)
    assert len(findings) == 4
    assert {f.issue for f in findings} == {"date_implausible"}


def test_an_embedded_run_beats_the_per_photo_mismatch_it_explains():
    assets = _embedded(count=6)
    assert {f.issue for f in check_dates(assets, now=datetime(2026, 12, 1))} == {
        "date_mismatch"
    }

    findings = run_all(assets)
    assert len(findings) == 6
    assert {f.issue for f in findings} == {"date_shifted"}
    assert len({f.group for f in findings}) == 1


def test_run_all_reports_each_asset_once():
    assets = _numbered(_hourly(datetime(2011, 7, 4, 10), 1, 5)) + [
        _asset(asset_id="none.jpg", path="/pics/none.jpg", filename="IMG_8888.JPG",
               date=None, date_source="none"),
    ]
    findings = run_all(assets)
    assert len(findings) == 1
    assert (findings[0].asset_id, findings[0].issue) == ("none.jpg", "date_missing")
