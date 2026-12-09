"""Release years for common cameras, used to spot dates before a camera existed.

`release_year(make, model)` returns the year the camera first went on sale, or
None when unknown. Where a name is ambiguous (iPhone SE, Pixel) the earliest
year is used so the check errs toward silence.
"""
from __future__ import annotations

import re
from functools import lru_cache

_IPHONE = {
    "": 2007, "2g": 2007, "3g": 2008, "3gs": 2009, "4": 2010, "4s": 2011,
    "5": 2012, "5s": 2013, "5c": 2013, "se": 2016, "6": 2014, "6s": 2015,
    "7": 2016, "8": 2017, "x": 2017, "xs": 2018, "xr": 2018, "11": 2019,
    "12": 2020, "13": 2021, "14": 2022, "15": 2023, "16": 2024, "16e": 2025,
    "17": 2025, "air": 2025,
}
_IPHONE_RE = re.compile(r"iphone\s*([0-9]+[a-z]{0,2}|x[sr]?|se|air)?(?![a-z0-9])")

_PIXEL = {
    "": 2016, "xl": 2016, "2": 2017, "3": 2018, "3a": 2019, "4": 2019,
    "4a": 2020, "5": 2020, "5a": 2021, "6": 2021, "6a": 2022, "7": 2022,
    "7a": 2023, "8": 2023, "8a": 2024, "9": 2024, "9a": 2025, "10": 2025,
    "fold": 2023,
}
_PIXEL_RE = re.compile(r"(?<![a-z])pixel\s*(\d+a?|xl|fold)?(?![a-z0-9])")

# Keys are the model with brand words removed, lowercased, letters and digits only.
_CANON = {
    "sd200": 2004, "sd400": 2005, "sd450": 2005, "sd500": 2004, "sd600": 2005,
    "sd630": 2006, "sd750": 2007, "sd800is": 2006, "sd850is": 2007,
    "sd870is": 2007, "sd1000": 2007, "sd1100is": 2008, "ixus70": 2007,
    "s90": 2009, "s95": 2010,
    # S100 and S110 were first the 2000/2001 Digital ELPH cameras: use the earlier year
    "s100": 2000, "s110": 2001, "s120": 2013,
    "g7x": 2014, "g9": 2007, "g10": 2008, "g11": 2009, "g12": 2010, "g1x": 2012,
    "sx10is": 2008, "sx30is": 2010,
    "5d": 2005, "5dmarkii": 2008, "5dmarkiii": 2012, "5dmarkiv": 2016,
    "10d": 2003, "20d": 2004, "30d": 2006, "40d": 2007, "50d": 2008,
    "60d": 2010, "70d": 2013, "80d": 2016, "7d": 2009, "6d": 2012,
    "rebelxt": 2005, "rebelxti": 2006, "rebelxs": 2008, "rebelxsi": 2008,
    "rebelt1i": 2009, "rebelt2i": 2010, "rebelt3i": 2011,
}
_NIKON = {
    "d5000": 2009, "d3000": 2009, "d3100": 2010, "d3200": 2012, "d5100": 2011,
    "d5200": 2012, "d5300": 2013, "d7000": 2010, "d7100": 2013, "d7200": 2015,
    "d40": 2006, "d40x": 2007, "d50": 2005, "d60": 2008, "d70": 2004,
    "d70s": 2005, "d80": 2006, "d90": 2008, "d200": 2005, "d300": 2007,
    "d700": 2008, "d750": 2014, "d810": 2014, "d850": 2017,
    "s8000": 2010, "s51": 2007, "l28": 2013, "s3000": 2010, "s6000": 2009,
    "s9100": 2011, "s3300": 2012, "p500": 2010, "p510": 2012, "l120": 2010,
}
_BRAND_WORDS = {"canon", "powershot", "digital", "eos", "nikon", "corporation", "coolpix"}


def _from_table(text: str, table: dict[str, int]) -> int | None:
    tokens = [t for t in re.findall(r"[a-z0-9]+", text) if t not in _BRAND_WORDS]
    return table.get("".join(tokens))


@lru_cache(maxsize=4096)
def release_year(make: str | None, model: str | None) -> int | None:
    text = f"{make or ''} {model or ''}".lower().strip()
    if not text:
        return None
    if "iphone" in text:
        m = _IPHONE_RE.search(text)
        if not m:
            return None
        if m.group(1) is None and text[m.end():].strip():
            return None
        return _IPHONE.get(m.group(1) or "")
    if re.search(r"(?<![a-z])pixel", text) and (not make or "google" in text):
        m = _PIXEL_RE.search(text)
        if not m:
            return None
        if m.group(1) is None and text[m.end():].strip():
            return None
        return _PIXEL.get(m.group(1) or "")
    if "nikon" in text or "coolpix" in text:
        return _from_table(text, _NIKON)
    if re.search(r"canon|powershot|\beos\b|ixus", text):
        return _from_table(text, _CANON)
    return None
