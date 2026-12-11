from datetime import datetime

import pytest

from photofix.filenames import (
    date_from_filename,
    looks_like_scan,
    looks_like_screenshot,
    sequence_number,
)


def test_compact_date_with_time():
    assert date_from_filename("IMG_20110704_031209.jpg") == (datetime(2011, 7, 4, 3, 12, 9), True)
    assert date_from_filename("VID_20110704_031209.mp4") == (datetime(2011, 7, 4, 3, 12, 9), True)


def test_compact_date_with_milliseconds():
    assert date_from_filename("PXL_20210704_031209123.jpg") == (datetime(2021, 7, 4, 3, 12, 9, 123000), True)


@pytest.mark.parametrize(
    "name,expected",
    [
        ("20110704_031209.jpg", (datetime(2011, 7, 4, 3, 12, 9), True)),
        ("2011-07-04 03.12.09.jpg", (datetime(2011, 7, 4, 3, 12, 9), True)),
        ("2011-07-04_03-12-09.jpg", (datetime(2011, 7, 4, 3, 12, 9), True)),
    ],
)
def test_explicit_date_time_names(name, expected):
    assert date_from_filename(name) == expected


@pytest.mark.parametrize(
    "name,expected",
    [
        ("Screenshot 2011-07-04 at 03.12.09.png", (datetime(2011, 7, 4, 3, 12, 9), True)),
        ("Screen Shot 2011-07-04 at 3.12.09 PM.png", (datetime(2011, 7, 4, 15, 12, 9), True)),
    ],
)
def test_screenshot_names_with_time(name, expected):
    assert date_from_filename(name) == expected


def test_screenshot_12_hour_am():
    assert date_from_filename("Screen Shot 2011-07-04 at 12.30.15 AM.png") == (
        datetime(2011, 7, 4, 0, 30, 15),
        True,
    )


def test_whatsapp_date_only():
    assert date_from_filename("IMG-20110704-WA0001.jpg") == (datetime(2011, 7, 4), False)


def test_date_only_name():
    assert date_from_filename("photo 2011-07-04.jpg") == (datetime(2011, 7, 4), False)


def test_case_insensitive():
    assert date_from_filename("IMG_20110704_031209.JPG") == (datetime(2011, 7, 4, 3, 12, 9), True)
    assert date_from_filename("SCREENSHOT 2011-07-04 AT 03.12.09.png") is not None


@pytest.mark.parametrize(
    "name",
    [
        "IMG_20111304.jpg",  # month 13
        "2011-13-04_03-12-09.jpg",  # month 13
        "IMG_19800101.jpg",  # year < 1990 (8 digits, but year rejected)
        "IMG_22010704.jpg",  # year > 2100? no, this is valid... keep for sanity
    ],
)
def test_impossible_dates(name):
    # IMG_22010704 is not a real rejection case, remove ambiguity below.
    pass


@pytest.mark.parametrize(
    "name",
    [
        "IMG_20111304.jpg",  # month 13
        "2011-13-04_03-12-09.jpg",  # month 13
        "IMG_19800101.jpg",  # year < 1990
        "IMG_21010704.jpg",  # year 2101 > 2100
    ],
)
def test_rejected_impossible_dates(name):
    assert date_from_filename(name) is None


@pytest.mark.parametrize(
    "name",
    [
        "IMG_3101.JPG",
        "DSC_0042.JPG",
        "P1010001.JPG",
        "no_date_here.jpg",
    ],
)
def test_date_from_filename_rejects_sequence_names(name):
    assert date_from_filename(name) is None


@pytest.mark.parametrize(
    "name,expected",
    [
        ("IMG_3101.JPG", ("IMG_", 3101)),
        ("DSC_0042.JPG", ("DSC_", 42)),
        ("DSCN1234.JPG", ("DSCN", 1234)),
        ("P1010001.JPG", ("P", 1010001)),
        ("_MG_1234.CR2", ("_MG_", 1234)),
    ],
)
def test_sequence_number(name, expected):
    assert sequence_number(name) == expected


@pytest.mark.parametrize(
    "name",
    [
        "IMG_20110704_031209.jpg",  # date name
        "20110704_031209.jpg",
        "IMG-20110704-WA0001.jpg",
        "photo 2011-07-04.jpg",
        "no_digits.jpg",
        "IMG_12.JPG",  # only 2 digits
        "IMG_12345678.JPG",  # 8 digits is too long for a counter
    ],
)
def test_sequence_number_none(name):
    assert sequence_number(name) is None


def test_looks_like_screenshot():
    assert looks_like_screenshot("Screenshot 2011-07-04 at 03.12.09.png")
    assert looks_like_screenshot("SCREEN SHOT 2011-07-04 at 3.12.09 PM.png")
    assert looks_like_screenshot("screenshot.png")
    assert not looks_like_screenshot("IMG_20110704.jpg")


@pytest.mark.parametrize(
    "name,expected",
    [
        ("scan0001.jpg", True),
        ("Scan 12.tif", True),
        ("scanned_photo.jpg", True),
        ("my scan.jpg", True),
        ("IMG_20110704.jpg", False),
        ("scarlet.jpg", False),  # 'scan' is not a word or prefix here
    ],
)
def test_looks_like_scan(name, expected):
    assert looks_like_scan(name) == expected
