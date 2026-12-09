import random
import time
from datetime import datetime, timedelta, timezone

from photofix.detect import shifted
from photofix.model import Asset

NOW = datetime(2026, 6, 1)
PDT = -7 * 3600


def mk(i, cam, when, *, filename=None, tz=None, gps=None, lat=None, lon=None):
    make, model = cam
    return Asset(
        asset_id=f"{make}-{model}-{i}", path=f"/x/{make}-{model}-{i}.jpg",
        filename=filename or f"IMG_{i:04d}.JPG", make=make, model=model,
        date=when, tz_offset=tz, date_from_metadata=True, exif_date=when,
        gps_datetime=gps, lat=lat, lon=lon)


IPHONE = ("Apple", "iPhone 6")
CANON = ("Canon", "Canon PowerShot S95")
NIKON = ("NIKON CORPORATION", "NIKON D90")


def schedule(start, n=15):
    """Irregular true shot times (seconds-level gaps of 5 to 13 minutes)."""
    rnd = random.Random(11)
    t = start + timedelta(minutes=3)
    out = []
    for _ in range(n):
        out.append(t)
        t += timedelta(seconds=rnd.randint(300, 780))
    return out


def canon_session(start_true, offset, n=15, first=0):
    """n Canon photos at the true times, camera clock off by +offset.
    Returns [(true_time, asset)]."""
    return [(true, mk(first + k, CANON, true + offset,
                      filename=f"DSCN{first + k:04d}.JPG"))
            for k, true in enumerate(schedule(start_true, n))]


def phone_day(start, n=20, tz=PDT, lat=37.77, lon=-122.42, canon_n=15,
              matched=12):
    """iPhone photos interleaved with the Canon shots: `matched` of them have
    a phone shot 10-50 s away; the rest are extras elsewhere."""
    rnd = random.Random(3)
    times = schedule(start, canon_n)
    out = []
    for k in range(matched):
        true = times[k] + timedelta(seconds=rnd.choice([-50, -35, -10, 15, 35, 50]))
        out.append(mk(k, IPHONE, true, tz=tz, lat=lat, lon=lon))
    for k in range(n - matched):
        true = times[-1] + timedelta(minutes=20 + 11 * k)
        out.append(mk(100 + k, IPHONE, true, tz=tz, lat=lat, lon=lon))
    return out


def by_id(findings):
    return {f.asset_id: f for f in findings}


def test_planted_9h_session_is_flagged_with_truth():
    start = datetime(2016, 9, 10, 10, 0)
    phones = phone_day(start, 20)
    truth_assets = canon_session(start, timedelta(hours=9))
    canon = [a for _, a in truth_assets]
    found = shifted.detect(phones + canon, NOW)
    got = by_id(found)
    assert len(found) == 15
    assert all(a.asset_id in got for a in canon)
    assert not any(p.asset_id in got for p in phones)
    for true, a in truth_assets:
        f = got[a.asset_id]
        assert f.issue == "date_shifted"
        assert datetime.fromisoformat(f.proposed["date"]) == true
        assert f.confidence >= 0.8      # 0.55 + 0.15 (whole hour) + 0.1 (>=80%)
        assert f.group == "shift-Canon Canon PowerShot S95-2016-09-10"
    assert "9h00m ahead of" in got[canon[0].asset_id].evidence
    assert "iPhone 6" in got[canon[0].asset_id].evidence


def test_behind_session_with_tz_keeps_offset():
    start = datetime(2016, 9, 10, 10, 0)
    phones = phone_day(start, 20)
    truth = canon_session(start, timedelta(hours=-3))
    canon = []
    for _, a in truth:
        a.tz_offset = PDT
        canon.append(a)
    got = by_id(shifted.detect(phones + canon, NOW))
    assert len(got) == 15
    f = got[canon[0].asset_id]
    assert f.proposed["date"] == (truth[0][0].replace(
        tzinfo=timezone(timedelta(seconds=PDT))).isoformat())
    assert "3h00m behind" in f.evidence


def test_odd_offset_in_one_session_is_not_enough():
    """Rule (a) needs a whole/half hour; rule (b) needs a second session."""
    start = datetime(2016, 9, 10, 10, 0)
    phones = phone_day(start, 13)
    truth = canon_session(start, timedelta(minutes=47))
    assert shifted.detect(phones + [a for _, a in truth], NOW) == []


def test_odd_offset_corroborated_by_second_session_is_found():
    day1 = datetime(2016, 9, 10, 10, 0)
    day2 = datetime(2016, 10, 2, 10, 0)
    off = timedelta(minutes=47)
    p1, p2 = phone_day(day1, 13), phone_day(day2, 13)
    for p in p2:
        p.asset_id += "-d2"
    t1 = canon_session(day1, off)
    t2 = canon_session(day2, off, first=100)
    got = by_id(shifted.detect(p1 + p2 + [a for _, a in t1 + t2], NOW))
    assert len(got) == 30
    for true, a in t1 + t2:
        f = got[a.asset_id]
        d = datetime.fromisoformat(f.proposed["date"])
        assert abs((d - true).total_seconds()) <= 60
        assert f.confidence == 0.8       # 0.55 + 0.15 (b) + 0.1 (>=80%)
        assert "other session" in f.evidence


def test_different_offsets_in_different_sessions_flag_nothing():
    day1 = datetime(2016, 9, 10, 10, 0)
    day2 = datetime(2016, 10, 2, 10, 0)
    p1, p2 = phone_day(day1, 13), phone_day(day2, 13)
    for p in p2:
        p.asset_id += "-d2"
    t1 = canon_session(day1, timedelta(minutes=47))
    t2 = canon_session(day2, timedelta(minutes=113), first=100)
    assert shifted.detect(p1 + p2 + [a for _, a in t1 + t2], NOW) == []


def test_dense_reference_stream_and_unrelated_camera_flag_nothing():
    rnd = random.Random(5)
    day = datetime(2020, 3, 14, 8, 0)
    phones = [mk(i, IPHONE, day + timedelta(minutes=i), tz=PDT)
              for i in range(600)]            # one photo a minute for 10 h
    canon = [mk(i, CANON, day + timedelta(seconds=rnd.randrange(10 * 3600)),
                filename=f"DSCN{i:04d}.JPG") for i in range(30)]
    assert shifted.detect(phones + canon, NOW) == []


def test_method_c_never_for_phones_even_with_out_of_order_numbers():
    t0 = datetime(2018, 7, 1, 9, 0)
    assets = []
    for n in range(100, 130):
        when = t0 + timedelta(minutes=30 * (n - 100))
        if 110 <= n < 118:       # saved/received images: dated far away
            when += timedelta(days=40)
        assets.append(mk(n, IPHONE, when, filename=f"IMG_{n:04d}.JPG"))
    assert shifted.detect(assets, NOW) == []


def test_method_c_requires_contiguous_numbers_in_the_run():
    t0 = datetime(2015, 7, 1, 9, 0)
    assets = []
    for n in list(range(100, 112)) + [150, 151, 152, 190] + list(range(200, 212)):
        when = t0 + timedelta(minutes=30 * (n - 100))
        if n in (150, 151, 152, 190):
            when += timedelta(days=40)       # run numbers 150..190 have gaps
        assets.append(mk(n, NIKON, when, filename=f"DSC_{n:04d}.JPG"))
    assert shifted.detect(assets, NOW) == []


def test_correct_interleaved_camera_flags_nothing():
    start = datetime(2016, 9, 10, 10, 0)
    phones = phone_day(start, 20)
    canon = [a for _, a in canon_session(start, timedelta(0))]
    assert shifted.detect(phones + canon, NOW) == []


def test_two_correct_phones_flag_nothing():
    start = datetime(2016, 9, 10, 10, 0)
    a = phone_day(start, 20)
    b = [mk(i, ("samsung", "SM-G950F"), start + timedelta(minutes=2 + 9 * i))
         for i in range(15)]
    assert shifted.detect(a + b, NOW) == []


def test_camera_session_alone_flags_nothing():
    start = datetime(2016, 9, 10, 10, 0)
    canon = [a for _, a in canon_session(start, timedelta(hours=9))]
    assert shifted.detect(canon, NOW) == []
    # a phone from a different week does not count as overlapping
    phones = phone_day(datetime(2016, 10, 20, 10, 0), 20)
    assert shifted.detect(phones + canon, NOW) == []


def test_distant_reference_photos_are_not_used():
    start = datetime(2016, 9, 10, 10, 0)
    phones = phone_day(start, 20)
    for i, p in enumerate(phones):
        p.lat, p.lon = (37.77, -122.42) if i % 2 else (48.85, 2.35)
    canon = [a for _, a in canon_session(start, timedelta(hours=9))]
    assert shifted.detect(phones + canon, NOW) == []


def test_small_session_is_ignored():
    start = datetime(2016, 9, 10, 10, 0)
    phones = phone_day(start, 20)
    canon = [a for _, a in canon_session(start, timedelta(hours=9), n=3)]
    assert shifted.detect(phones + canon, NOW) == []


def test_method_b_gps_time_constant_clock_error():
    base = datetime(2019, 5, 4, 12, 0)
    assets = []
    for k in range(6):
        true_local = base + timedelta(minutes=10 * k)
        gps = (true_local - timedelta(seconds=PDT)).replace(tzinfo=timezone.utc)
        # clock is 7 min fast; tz known
        assets.append(mk(k, NIKON, true_local + timedelta(minutes=7), tz=PDT,
                         gps=gps))
    assets.append(mk(6, NIKON, base + timedelta(minutes=67)))  # no GPS
    got = by_id(shifted.detect(assets, NOW))
    assert len(got) == 7
    for k in range(6):
        f = got[assets[k].asset_id]
        want = (base + timedelta(minutes=10 * k)).replace(
            tzinfo=timezone(timedelta(seconds=PDT))).isoformat()
        assert f.proposed["date"] == want
        assert f.confidence == 0.8
    # photo without GPS is shifted by the same constant
    assert got[assets[6].asset_id].proposed["date"].startswith("2019-05-04T13:00:00")
    assert "own GPS time" in got[assets[0].asset_id].evidence


def test_method_b_unknown_tz_uses_nearest_15_min_multiple():
    base = datetime(2019, 5, 4, 12, 0)
    assets = []
    for k in range(4):
        true_local = base + timedelta(minutes=10 * k)
        gps = (true_local + timedelta(hours=7)).replace(tzinfo=timezone.utc)
        assets.append(mk(k, NIKON, true_local + timedelta(minutes=-6), gps=gps))
    got = by_id(shifted.detect(assets, NOW))
    assert len(got) == 4
    f = got[assets[0].asset_id]
    assert datetime.fromisoformat(f.proposed["date"]) == base
    assert f.confidence == 0.8


def test_method_b_timezone_only_is_not_a_clock_error():
    base = datetime(2019, 5, 4, 12, 0)
    assets = []
    for k in range(5):
        true_local = base + timedelta(minutes=10 * k)
        gps = (true_local + timedelta(hours=7)).replace(tzinfo=timezone.utc)
        assets.append(mk(k, NIKON, true_local, gps=gps))   # tz unknown
    assert shifted.detect(assets, NOW) == []


def test_method_b_good_clock_flags_nothing():
    base = datetime(2019, 5, 4, 12, 0)
    assets = []
    for k in range(5):
        true_local = base + timedelta(minutes=10 * k)
        gps = (true_local - timedelta(seconds=PDT)).replace(tzinfo=timezone.utc)
        assets.append(mk(k, NIKON, true_local + timedelta(seconds=30), tz=PDT,
                         gps=gps))
    assert shifted.detect(assets, NOW) == []


def test_method_c_sequence_run_with_jumped_dates():
    assets = []
    t0 = datetime(2015, 7, 1, 9, 0)
    for n in range(100, 130):
        when = t0 + timedelta(minutes=30 * (n - 100))
        if 110 <= n < 118:       # run dated 40 days late
            when += timedelta(days=40)
        assets.append(mk(n, NIKON, when, filename=f"DSC_{n:04d}.JPG"))
    got = by_id(shifted.detect(assets, NOW))
    run = [a for a in assets if 110 <= int(a.filename[4:8]) < 118]
    assert len(got) == 8
    prev = assets[9]    # DSC_0109
    for k, a in enumerate(run):
        f = got[a.asset_id]
        want = prev.date + timedelta(minutes=1) + (a.date - run[0].date)
        assert datetime.fromisoformat(f.proposed["date"]) == want
        assert f.confidence == 0.5
        assert f.group.startswith("shift-NIKON CORPORATION NIKON D90-seq-")
    assert "DSC_0109.JPG" in got[run[0].asset_id].evidence


def test_method_c_consistent_sequence_flags_nothing():
    t0 = datetime(2015, 7, 1, 9, 0)
    assets = [mk(n, NIKON, t0 + timedelta(minutes=30 * (n - 100)),
                 filename=f"DSC_{n:04d}.JPG") for n in range(100, 130)]
    assert shifted.detect(assets, NOW) == []


def test_method_c_skips_implausible_dates():
    t0 = datetime(2015, 7, 1, 9, 0)
    assets = []
    for n in range(100, 130):
        when = t0 + timedelta(minutes=30 * (n - 100))
        if 110 <= n < 118:
            when = datetime(2000, 1, 1, 0, n - 110, 0)   # firmware default: B3's job
        assets.append(mk(n, NIKON, when, filename=f"DSC_{n:04d}.JPG"))
    assert shifted.detect(assets, NOW) == []


def test_method_c_two_trips_back_to_back_flags_nothing():
    assets = []
    for n in range(100, 130):
        when = datetime(2015, 7, 1, 9, 0) + timedelta(minutes=30 * (n - 100))
        if n >= 115:
            when += timedelta(days=200)
        assets.append(mk(n, NIKON, when, filename=f"DSC_{n:04d}.JPG"))
    assert shifted.detect(assets, NOW) == []


def test_one_finding_per_asset():
    start = datetime(2016, 9, 10, 10, 0)
    phones = phone_day(start, 20)
    canon = [a for _, a in canon_session(start, timedelta(hours=9))]
    found = shifted.detect(phones + canon, NOW)
    ids = [f.id for f in found]
    assert len(ids) == len(set(ids))


def test_perf_50k_assets_20_cameras():
    rnd = random.Random(7)
    assets: list[Asset] = []
    t_start = datetime(2012, 1, 1)
    event_days = [t_start + timedelta(days=rnd.randrange(365 * 4))
                  for _ in range(300)]   # phones and cameras share these days
    # 3 phones carry most of the library
    for cam in [("Apple", "iPhone 6"), ("Apple", "iPhone 12"),
                ("Google", "Pixel 7")]:
        for i in range(9000):
            when = rnd.choice(event_days) + timedelta(
                hours=8, minutes=rnd.random() * 600)
            assets.append(mk(i, cam, when, tz=PDT, filename=f"IMG_{i:04d}.JPG"))
    # 17 cameras in sessions of ~20 photos, some with shifted clocks
    per_cam = 23000 // 17
    for c in range(17):
        cam = (f"Maker{c}", f"Model{c}")
        shift = timedelta(hours=rnd.choice([0, 0, 3, 9, -8]))
        n = 0
        while n < per_cam:
            day = rnd.choice(event_days) + timedelta(hours=8 + rnd.random() * 9)
            for k in range(rnd.randint(8, 30)):
                assets.append(mk(n, cam, day + timedelta(
                    minutes=6 * k + rnd.random() * 4) + shift,
                    filename=f"DSC_{n:05d}.JPG"))
                n += 1
    assert len(assets) >= 50000
    t0 = time.perf_counter()
    found = shifted.detect(assets, NOW)
    dt = time.perf_counter() - t0
    assert dt < 10, f"took {dt:.1f}s"
    ids = [f.id for f in found]
    assert len(ids) == len(set(ids))


def test_method_c_duplicate_copies_of_one_file_are_not_a_run():
    t0 = datetime(2015, 7, 1, 9, 0)
    assets = [mk(n, NIKON, t0 + timedelta(minutes=30 * (n - 100)),
                 filename=f"DSC_{n:04d}.JPG") for n in range(100, 130)]
    for k in range(4):       # four copies of DSC_0115, dated far away
        assets.append(mk(500 + k, NIKON, t0 + timedelta(days=90, minutes=k),
                         filename="DSC_0115.JPG"))
    assert shifted.detect(assets, NOW) == []


def test_fixture_party_day_periodic_slots_prefer_whole_hour_offset():
    """Mirrors make_fixture.plan_party: an iPhone shot every 18 min (20 of
    them, GPS-consistent), and a Canon S95 running 9 h fast that shoots 40 s
    after every iPhone shot except each 4th. Offsets one 18-minute slot apart
    match equally, so the whole-hour offset must win the tie."""
    start = datetime(2016, 9, 10, 14, 0, 0)
    phones = []
    for i in range(20):
        t = start + timedelta(minutes=18 * i)
        gps = (t - timedelta(seconds=PDT)).replace(tzinfo=timezone.utc)
        phones.append(mk(201 + i, IPHONE, t, tz=PDT, gps=gps,
                         lat=37.87 + 0.001 * i, lon=-122.27,
                         filename=f"IMG_{201 + i:04d}.jpg"))
    canon, truth = [], {}
    n = 2001
    for i in range(20):
        if i % 4 == 3:
            continue
        true_t = start + timedelta(minutes=18 * i, seconds=40)
        a = mk(n, CANON, true_t + timedelta(hours=9),
               filename=f"IMG_{n:04d}.jpg")
        canon.append(a)
        truth[a.asset_id] = true_t
        n += 1
    assert len(canon) == 15
    got = by_id(shifted.detect(phones + canon, NOW))
    assert set(got) == set(truth)
    for aid, true_t in truth.items():
        d = datetime.fromisoformat(got[aid].proposed["date"])
        assert abs((d - true_t).total_seconds()) <= 2


def test_method_c_distant_neighbour_numbers_flag_nothing():
    """A run whose preceding neighbour is 446 file numbers away is more likely
    a counter reset or a second body than a clock error."""
    t0 = datetime(2014, 11, 10, 9, 0)
    assets = [mk(25, NIKON, t0, filename="DSC_0025.JPG")]
    for n in range(471, 480):                      # run, dated years early
        assets.append(mk(n, NIKON, t0 - timedelta(days=1268, minutes=-n),
                         filename=f"DSC_{n:04d}.JPG"))
    for n in range(480, 485):
        assets.append(mk(n, NIKON, t0 + timedelta(minutes=n),
                         filename=f"DSC_{n:04d}.JPG"))
    assert shifted.detect(assets, NOW) == []
    # same run with the neighbour 5 numbers before it is flagged
    assets[0] = mk(466, NIKON, t0, filename="DSC_0466.JPG")
    assert len(shifted.detect(assets, NOW)) == 9
