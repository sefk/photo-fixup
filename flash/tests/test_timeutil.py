from datetime import datetime

import pytest

from photofix.timeutil import camera_release_year, filename_date, fmt_dt, parse_dt


# --------------------------------------------------------------------------
# parse_dt / fmt_dt
# --------------------------------------------------------------------------


def test_parse_dt_reads_the_canonical_format():
    assert parse_dt("2011-07-04T03:12:09") == datetime(2011, 7, 4, 3, 12, 9)


@pytest.mark.parametrize("bad", [None, "", "   ", "not a date", "IMG_1234",
                                 "2011-13-45T99:99:99", "2011-07-04T03:12:09x"])
def test_parse_dt_returns_none_for_garbage(bad):
    assert parse_dt(bad) is None


def test_parse_dt_is_naive_and_tolerant():
    assert parse_dt("2011-07-04 03:12:09") == datetime(2011, 7, 4, 3, 12, 9)
    parsed = parse_dt("2011-07-04T03:12:09-07:00")
    assert parsed is not None and parsed.tzinfo is None


def test_fmt_dt_round_trips():
    assert fmt_dt(datetime(2011, 7, 4, 3, 12, 9)) == "2011-07-04T03:12:09"
    assert fmt_dt(datetime(1970, 1, 1)) == "1970-01-01T00:00:00"
    assert parse_dt(fmt_dt(datetime(2026, 12, 1, 23, 59, 58))) == datetime(
        2026, 12, 1, 23, 59, 58
    )


# --------------------------------------------------------------------------
# filename_date
# --------------------------------------------------------------------------

MORNING = datetime(2011, 7, 4, 3, 12, 9)
MIDDAY = datetime(2011, 7, 4)


@pytest.mark.parametrize(
    "name",
    [
        "IMG_20110704_031209.jpg",
        "VID_20110704_031209.mp4",
        "PXL_20110704_031209123.jpg",
        "20110704_031209.jpg",
        "20110704-031209.jpg",
        "2011-07-04 03.12.09.jpg",
        "2011-07-04_03-12-09.jpg",
        "2011-07-04 03:12:09.jpg",
        "Screenshot 2011-07-04 at 03.12.09.png",
        "Photo 2011-07-04 03 12 09.jpg",
    ],
)
def test_filename_date_with_time(name):
    assert filename_date(name) == (MORNING, True)


@pytest.mark.parametrize(
    "name", ["IMG-20110704-WA0001.jpg", "2011-07-04.jpg", "20110704.jpg"]
)
def test_filename_date_without_time(name):
    assert filename_date(name) == (MIDDAY, False)


@pytest.mark.parametrize(
    "name",
    [
        "IMG_1234.JPG",
        "DSC01234.JPG",
        "P1010001.JPG",
        "2F6C1E0A-1B2C-4D5E-8F90-123456789ABC.heic",
        "IMG_1234567.jpg",
        "photo.jpg",
        "",
        None,
    ],
)
def test_filename_date_finds_nothing(name):
    assert filename_date(name) is None


def test_filename_date_only_reads_the_base_name():
    assert filename_date("/pics/2011-07-04/IMG_20110704_031209.jpg") == (MORNING, True)


def test_filename_date_rejects_impossible_dates_and_years():
    assert filename_date("20110230_031209.jpg") is None      # 30 February
    assert filename_date("1989-07-04 03.12.09.jpg") is None  # before 1990
    assert filename_date("2040-07-04 03.12.09.jpg") is None  # after 2039
    assert filename_date("2011-13-04_031209.jpg") is None    # month 13


@pytest.mark.parametrize(
    "junk", ["***", "///", "...", "2011-07-0", "_".join(["x"] * 200), "9" * 40,
             "2011-07-04 03.12.09", 12345]
)
def test_filename_date_never_raises(junk):
    result = filename_date(junk)
    assert result is None or (isinstance(result[0], datetime) and isinstance(result[1], bool))


# --------------------------------------------------------------------------
# camera_release_year
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "make, model, year",
    [
        ("Apple", "iPhone", 2007),
        ("Apple", "iPhone 3G", 2008),
        ("Apple", "iPhone 3GS", 2009),
        ("Apple", "iPhone 4", 2010),
        ("Apple", "iPhone 4S", 2011),
        ("Apple", "iPhone 5", 2012),
        ("Apple", "iPhone 5c", 2013),
        ("Apple", "iPhone 5s", 2013),
        ("Apple", "iPhone 6 Plus", 2014),
        ("Apple", "iPhone 6s", 2015),
        (None, "iPhone SE", 2016),
        ("Apple", "iPhone 7", 2016),
        ("Apple", "iPhone 8", 2017),
        ("Apple", "iPhone X", 2017),
        ("Apple", "iPhone XS Max", 2018),
        (None, "iPhone XR", 2018),
        ("Apple", "iPhone 11 Pro", 2019),
        ("Apple", "iPhone 12 mini", 2020),
        ("apple", "iphone 13", 2021),
        ("APPLE", "IPHONE 14 PRO MAX", 2022),
        (None, "iPhone 15", 2023),
        (None, "iPhone 16", 2024),
        (None, "iPhone 17 Pro", 2025),
    ],
)
def test_iphones(make, model, year):
    assert camera_release_year(make, model) == year


@pytest.mark.parametrize(
    "model, year", [("Pixel", 2016), ("Pixel 1", 2016), ("pixel 8", 2023)]
)
def test_pixels(model, year):
    assert camera_release_year("Google", model) == year


@pytest.mark.parametrize(
    "make, model, year",
    [
        ("Canon", "PowerShot S95", 2010),
        (None, "Canon PowerShot S95", 2010),
        ("Canon", "EOS 5D Mark II", 2008),
        (None, "Canon EOS 5D Mark II", 2008),
        ("NIKON", "D90", 2008),
        (None, "NIKON D90", 2008),
        ("SONY", "DSC-RX100", 2012),
        (None, "DSC-RX100", 2012),
    ],
)
def test_other_cameras(make, model, year):
    assert camera_release_year(make, model) == year


@pytest.mark.parametrize(
    "make, model",
    [("Canon", "EOS R5"), ("NIKON", "Z6"), ("Epson", "Perfection V600"),
     ("Apple", None), (None, ""), (None, None)],
)
def test_unknown_cameras(make, model):
    assert camera_release_year(make, model) is None
