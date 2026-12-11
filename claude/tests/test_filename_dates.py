from datetime import datetime

import pytest

from photofix.cameras import release_year
from photofix.filename_dates import parse


@pytest.mark.parametrize("name,expected", [
    ("IMG_20170704_101500.jpg", (datetime(2017, 7, 4, 10, 15, 0), "second")),
    ("VID_20170704_101500.mp4", (datetime(2017, 7, 4, 10, 15, 0), "second")),
    ("PXL_20190812_154501123.jpg", (datetime(2019, 8, 12, 15, 45, 1), "second")),
    ("20170704_101500.jpg", (datetime(2017, 7, 4, 10, 15, 0), "second")),
    ("20170704_101500_HDR.jpg", (datetime(2017, 7, 4, 10, 15, 0), "second")),
    ("2017-07-04 10.15.00.jpg", (datetime(2017, 7, 4, 10, 15, 0), "second")),
    ("2017-07-04_10-15-00.jpg", (datetime(2017, 7, 4, 10, 15, 0), "second")),
    ("Screenshot 2019-03-02 at 10.11.12.png", (datetime(2019, 3, 2, 10, 11, 12), "second")),
    ("Screen Shot 2019-03-02 at 10.11.12 AM.png", (datetime(2019, 3, 2, 10, 11, 12), "second")),
    ("Screen Shot 2019-03-02 at 10.11.12 PM.png", (datetime(2019, 3, 2, 22, 11, 12), "second")),
    ("Screenshot 2024-02-08 at 3.32.56 PM.heic", (datetime(2024, 2, 8, 15, 32, 56), "second")),
    ("Screen Shot 2019-03-02 at 12.05.00 AM.png", (datetime(2019, 3, 2, 0, 5, 0), "second")),
    ("Screen Shot 2019-03-02 at 12.05.00 PM.png", (datetime(2019, 3, 2, 12, 5, 0), "second")),
    ("Screen Shot 2019-03-02 at 10.11.12 PM.png", (datetime(2019, 3, 2, 22, 11, 12), "second")),
    ("signal-2020-01-02-10-15-00-123.jpg", (datetime(2020, 1, 2, 10, 15, 0), "second")),
    ("signal-2020-01-02-101500.jpg", (datetime(2020, 1, 2, 10, 15, 0), "second")),
    ("IMG-20170704-WA0001.jpg", (datetime(2017, 7, 4), "day")),
    ("signal-2020-01-02.jpg", (datetime(2020, 1, 2), "day")),
    ("Photo 2017-07-04.jpg", (datetime(2017, 7, 4), "day")),
    ("20170704.jpg", (datetime(2017, 7, 4), "day")),
])
def test_parses(name, expected):
    assert parse(name) == expected


@pytest.mark.parametrize("name", [
    "IMG_1234.JPG",
    "IMG_E1234.JPG",
    "DSC00123.jpg",
    "",
    "photo.jpg",
    "2F6C1E0A-1234-5678-9ABC-DEF012345678.jpg",
    "20170704-1234-5678-9ABC-DEF012345678.jpg",   # UUID that starts with digits
    "IMG_20171340_101500.jpg",                    # month 13
    "IMG_20170732_101500.jpg",                    # July 32
    "IMG_20170230.jpg",                           # Feb 30
    "IMG_20170704_256100.jpg",                    # hour 25
    "IMG_20170704_106100.jpg",                    # minute 61
    "IMG_18950704_101500.jpg",                    # year before 1990
    "IMG_21010704_101500.jpg",                    # year after 2100
    "1499160900000.jpg",                          # epoch milliseconds
    "1499160900.jpg",                             # epoch seconds
    "2017-13-04 10.15.00.jpg",
    "Screen Shot 2019-03-02 at 13.11.12 AM.png",  # 13 o'clock AM
])
def test_rejects(name):
    assert parse(name) is None


def test_year_bounds_inclusive():
    assert parse("IMG_19900101_000000.jpg") == (datetime(1990, 1, 1), "second")
    assert parse("IMG_21001231_235959.jpg") == (datetime(2100, 12, 31, 23, 59, 59), "second")
    assert parse("IMG_19891231_235959.jpg") is None


def test_leap_day():
    assert parse("IMG_20200229_101500.jpg") == (datetime(2020, 2, 29, 10, 15), "second")
    assert parse("IMG_20190229_101500.jpg") is None


# ---- cameras ----

@pytest.mark.parametrize("make,model,year", [
    ("Apple", "iPhone", 2007),
    ("Apple", "iPhone 3G", 2008),
    ("Apple", "iPhone 3GS", 2009),
    ("Apple", "iPhone 4", 2010),
    ("Apple", "iPhone 4S", 2011),
    ("Apple", "iPhone 5", 2012),
    ("Apple", "iPhone 5s", 2013),
    ("Apple", "iPhone 5c", 2013),
    ("Apple", "iPhone 6", 2014),
    ("Apple", "iPhone 6 Plus", 2014),
    ("Apple", "iPhone 6s", 2015),
    ("Apple", "iPhone 6s Plus", 2015),
    ("Apple", "iPhone 7", 2016),
    ("Apple", "iPhone 7 Plus", 2016),
    ("Apple", "iPhone 8", 2017),
    ("Apple", "iPhone X", 2017),
    ("Apple", "iPhone XS", 2018),
    ("Apple", "iPhone XS Max", 2018),
    ("Apple", "iPhone XR", 2018),
    ("Apple", "iPhone 11", 2019),
    ("Apple", "iPhone 11 Pro Max", 2019),
    ("Apple", "iPhone 12 mini", 2020),
    ("Apple", "iPhone 13 Pro", 2021),
    ("Apple", "iPhone 14 Plus", 2022),
    ("Apple", "iPhone 15 Pro Max", 2023),
    ("Apple", "iPhone 16", 2024),
    ("Apple", "iPhone 17 Pro", 2025),
    (None, "iPhone 6s", 2015),
    ("Canon", "Canon PowerShot SD200", 2004),
    ("Canon", "Canon PowerShot SD450", 2005),
    ("Canon", "Canon PowerShot SD750", 2007),
    ("Canon", "Canon PowerShot SD870 IS", 2007),
    ("Canon", "Canon PowerShot S95", 2010),
    ("Canon", "Canon PowerShot S100", 2000),   # also sold as the 2000 Digital ELPH
    ("Canon", "Canon PowerShot S110", 2001),
    ("Canon", "PowerShot s95", 2010),
    ("NIKON CORPORATION", "NIKON D5000", 2009),
    ("NIKON", "COOLPIX S8000", 2010),
    ("NIKON", "COOLPIX S51", 2007),
    ("NIKON", "COOLPIX L28", 2013),
    ("Google", "Pixel", 2016),
    ("Google", "Pixel 3a", 2019),
    ("Google", "Pixel 6 Pro", 2021),
    ("Google", "Pixel 9 Pro Fold", 2024),
])
def test_release_year(make, model, year):
    assert release_year(make, model) == year


@pytest.mark.parametrize("make,model", [
    (None, None), ("", ""), ("Apple", "iPhone 99"), ("Google", "Pixel Tablet"),
    ("FUJIFILM", "X100"), ("Motorola", "Motorola 1.3 Megapixel"), ("Samsung", "Pixel 3"), ("Canon", "Canon PowerShot ZZ999"), ("Apple", "iPad"),
])
def test_release_year_unknown(make, model):
    assert release_year(make, model) is None
