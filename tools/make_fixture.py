#!/usr/bin/env python3
"""Build a synthetic family library with planted metadata errors.

    uv run python tools/make_fixture.py DEST [--seed 1]

Writes ~250 small JPEG/PNG photos under DEST that look like a handful of
events from 2011-2012 shot on an iPhone 4, a Canon PowerShot S95, a scanner
and a phone's screenshots. A known number of errors are planted into that
background and listed in ``DEST/../<DEST-name>-truth.json`` (outside DEST so
the analyzer never sees it). Deterministic for a given seed.

Standard library only; the pixels come from tests/fixturegen.py (magick + one
exiftool call per file).
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import random
import sys
from datetime import datetime, timedelta

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "tests"))

from fixturegen import make_photo  # noqa: E402

DATE_FORMAT = "%Y-%m-%dT%H:%M:%S"

# name -> (lat, lon, UTC offset written into OffsetTimeOriginal)
PLACES = {
    "San Francisco": (37.770, -122.420, "-07:00"),
    "Lake Tahoe": (39.090, -120.030, "-07:00"),
    "Paris": (48.857, 2.352, "+02:00"),
    "New York": (40.710, -74.000, "-04:00"),
}

# The day the library was copied onto this disk: files with no capture date
# get a modification time around here, which is what Photos would show.
IMPORT_DAY = datetime(2012, 11, 3, 20, 15, 0)

IPHONE = ("Apple", "iPhone 4")
CANON = ("Canon", "Canon PowerShot S95")
SCANNER = ("EPSON", "Perfection V600")

# Jitter around a place, in degrees: about 200 m. Small enough that any two
# photos of one event sit well inside the scorer's 1 km tolerance.
PLACE_JITTER = 0.002


@dataclasses.dataclass
class Shot:
    """One file: its true facts, plus how the fixture corrupts them."""

    rel: str
    device: str  # iphone | canon | scan | screenshot | android
    event: int = -1
    place: str | None = None
    date: datetime | None = None  # true capture time, local and naive
    offset: str | None = None  # OffsetTimeOriginal, e.g. "-07:00"
    gps: tuple[float, float] | None = None  # true position
    make: str | None = None
    model: str | None = None
    mtime: datetime | None = None

    # planted corruption
    no_date: bool = False  # write no date tags at all
    date_override: datetime | None = None  # write this date instead
    shift: timedelta = timedelta(0)  # clock error, added to the written date
    strip_gps: bool = False  # write no GPS tags at all
    gps_override: tuple[float, float] | None = None  # junk coordinates
    gps_utc_error: timedelta | None = None  # corrupt the GPS timestamp

    # --- derived values actually written into the file -------------------

    def written_date(self) -> datetime | None:
        if self.no_date:
            return None
        if self.date_override is not None:
            return self.date_override
        if self.date is None:
            return None
        return self.date + self.shift

    def offset_seconds(self) -> int | None:
        """Seconds east of UTC from the written OffsetTimeOriginal."""

        text = self.offset
        if not text or self.no_date:
            return None
        sign = -1 if text.startswith("-") else 1
        hours, _, minutes = text.lstrip("+-").partition(":")
        return sign * (int(hours) * 3600 + int(minutes) * 60)

    def written_gps(self) -> tuple[float, float] | None:
        if self.strip_gps or self.no_date:
            return None
        return self.gps_override if self.gps_override is not None else self.gps

    def written_gps_utc(self) -> datetime | None:
        """GPS timestamp to write: the UTC of the date actually stored."""

        if self.device != "iphone":
            return None
        stamp = self.written_date()
        offset = self.offset_seconds()
        if stamp is None or offset is None or self.no_date:
            return None
        utc = stamp - timedelta(seconds=offset)
        if self.gps_utc_error is not None:
            utc = utc + self.gps_utc_error
        return utc

    def written_mtime(self) -> datetime | None:
        if self.mtime is not None:
            return self.mtime
        return self.date


def _iso(dt: datetime | None) -> str | None:
    return dt.strftime(DATE_FORMAT) if dt else None


def _jitter(rng: random.Random, value: float) -> float:
    return round(value + rng.uniform(-PLACE_JITTER, PLACE_JITTER), 6)


class Fixture:
    """Builds the background library: correct photos, event by event."""

    def __init__(self, seed: int) -> None:
        self.rng = random.Random(seed)
        self.shots: list[Shot] = []
        self.iphone_no = 1
        self.canon_no = 1001
        self.event = 0

    # --- naming ----------------------------------------------------------

    def iphone_name(self) -> str:
        name = f"IMG_{self.iphone_no:04d}.JPG"
        self.iphone_no += 1
        return name

    def canon_name(self) -> str:
        name = f"IMG_{self.canon_no:04d}.JPG"
        self.canon_no += 1
        return name

    # --- one event -------------------------------------------------------

    def add_event(
        self,
        place: str,
        start: datetime,
        clusters: int,
        iphone_per_cluster: tuple[int, int],
        canon_per_cluster: tuple[int, int],
    ) -> int:
        """A shooting event: a few tight clusters of photos minutes apart."""

        rng = self.rng
        event = self.event
        self.event += 1
        lat, lon, offset = PLACES[place]
        clock = start

        for _ in range(clusters):
            n_iphone = rng.randint(*iphone_per_cluster)
            n_canon = rng.randint(*canon_per_cluster)
            times: list[tuple[str, datetime]] = []
            for _ in range(n_iphone):
                times.append(("iphone", clock))
                clock += timedelta(minutes=rng.uniform(1.0, 4.5))
            # Canon shots interleave within minutes of the iPhone ones.
            for i in range(n_canon):
                anchor = times[(i * len(times)) // max(1, n_iphone)][1]
                times.append(("canon", anchor + timedelta(minutes=rng.uniform(0.3, 3.5))))
            for device, when in times:
                self.add_shot(device, event, place, when, offset)
            clock += timedelta(minutes=rng.randint(12, 40))

        return event

    def add_canon_only(self, place: str, start: datetime, count: int) -> int:
        """A Canon outing with no iPhone anywhere near it (not an error)."""

        rng = self.rng
        event = self.event
        self.event += 1
        _, _, offset = PLACES[place]
        clock = start
        for _ in range(count):
            self.add_shot("canon", event, place, clock, offset)
            clock += timedelta(minutes=rng.uniform(2.0, 8.0))
        return event

    def add_shot(
        self,
        device: str,
        event: int,
        place: str,
        when: datetime,
        offset: str | None,
    ) -> Shot:
        rng = self.rng
        lat, lon, _ = PLACES[place]
        # A 2010 compact Canon writes no timezone offset at all.
        offset = offset if device == "iphone" else None
        if device == "iphone":
            rel = f"photos/{self.iphone_name()}"
            make, model = IPHONE
            gps: tuple[float, float] | None = (
                _jitter(rng, lat),
                _jitter(rng, lon),
            )
        else:
            rel = f"canon/{self.canon_name()}"
            make, model = CANON
            gps = None
        shot = Shot(
            rel=rel,
            device=device,
            event=event,
            place=place,
            date=when.replace(microsecond=0),
            offset=offset,
            gps=gps,
            make=make,
            model=model,
        )
        self.shots.append(shot)
        return shot

    # --- files that are never errors on their own ------------------------

    def add_scans(self, count: int = 6) -> None:
        rng = self.rng
        for i in range(count):
            year = rng.randint(1972, 1988)
            when = datetime(year, rng.randint(1, 12), rng.randint(1, 28),
                            rng.randint(9, 18), rng.randint(0, 59))
            self.shots.append(
                Shot(
                    rel=f"scans/scan_{i + 1:04d}.jpg",
                    device="scan",
                    date=when,
                    make=SCANNER[0],
                    model=SCANNER[1],
                    mtime=datetime(2012, 10, rng.randint(1, 28), 19, 30),
                )
            )

    def add_screenshots(self, count: int = 6) -> None:
        rng = self.rng
        for i in range(count):
            when = datetime(2012, rng.randint(1, 9), rng.randint(1, 28),
                            rng.randint(7, 22), rng.randint(0, 59),
                            rng.randint(0, 59))
            name = f"Screenshot {when:%Y-%m-%d} at {when:%H.%M.%S}.png"
            self.shots.append(
                Shot(
                    rel=f"screenshots/{name}",
                    device="screenshot",
                    date=when,
                )
            )

    def add_android(self, times: list[datetime]) -> None:
        """Android-style names whose file name and EXIF date agree."""

        for when in times:
            self.shots.append(
                Shot(
                    rel=f"android/IMG_{when:%Y%m%d_%H%M%S}.jpg",
                    device="android",
                    date=when,
                )
            )


# --------------------------------------------------------------------------
# planting errors
# --------------------------------------------------------------------------


class Planter:
    """Corrupts chosen background shots and records what the truth was."""

    def __init__(self, fixture: Fixture) -> None:
        self.fx = fixture
        self.rng = random.Random(9781)  # fixed: the error layout is part of the fixture
        self.errors: list[dict] = []
        self.used: set[str] = set()

    def record(self, shot: Shot, issue: str, truth: dict | None) -> None:
        self.errors.append({"asset_id": shot.rel, "issue": issue, "true": truth})
        self.used.add(shot.rel)

    # --- candidate selection --------------------------------------------

    def _written_ts(self, shot: Shot) -> datetime | None:
        return shot.written_date()

    def located_neighbour_gaps(self, shot: Shot) -> tuple[float, float] | None:
        """Seconds to the nearest written-location photo before and after."""

        here = self._written_ts(shot)
        if here is None or shot.written_gps() is None:
            return None
        before = after = None
        for other in self.fx.shots:
            if other is shot or other.written_gps() is None:
                continue
            when = self._written_ts(other)
            if when is None:
                continue
            delta = (when - here).total_seconds()
            if delta <= 0:
                before = delta if before is None else max(before, delta)
            else:
                after = delta if after is None else min(after, delta)
        if before is None or after is None:
            return None
        return -before, after

    def neighbours(self, shot: Shot) -> tuple[Shot | None, Shot | None]:
        """The written-location photos just before and after ``shot``."""

        here = self._written_ts(shot)
        before = after = None
        best_before = best_after = None
        for other in self.fx.shots:
            if other is shot or other.written_gps() is None or here is None:
                continue
            when = self._written_ts(other)
            if when is None:
                continue
            delta = (when - here).total_seconds()
            if delta <= 0 and (best_before is None or delta > best_before):
                before, best_before = other, delta
            if delta >= 0 and (best_after is None or delta < best_after):
                after, best_after = other, delta
        return before, after

    def neighbour_location(self, shot: Shot) -> dict | None:
        before, after = self.neighbours(shot)
        chosen = before if before is not None else after
        if chosen is None or chosen.written_gps() is None:
            return None
        lat, lon = chosen.written_gps()
        return {"lat": round(lat, 6), "lon": round(lon, 6)}

    def iphone_candidates(self, max_gap: float) -> list[Shot]:
        """iPhone photos with located iPhone neighbours on both sides."""

        out = []
        for shot in self.fx.shots:
            if shot.device != "iphone" or shot.rel in self.used:
                continue
            gaps = self.located_neighbour_gaps(shot)
            if gaps and max(gaps[0], gaps[1]) <= max_gap:
                out.append(shot)
        return out

    def pick(self, candidates: list[Shot], count: int) -> list[Shot]:
        """Spread the picks over the library instead of clustering them."""

        if len(candidates) < count:
            raise SystemExit(
                f"fixture too small: wanted {count} of {len(candidates)} candidates"
            )
        step = max(1, len(candidates) // count)
        chosen = [candidates[i * step] for i in range(count)]
        if len(chosen) < count:  # pragma: no cover - defensive
            chosen += candidates[: count - len(chosen)]
        return chosen

    def free_shots(self, device: str) -> list[Shot]:
        """Unused photos from one camera."""

        return [s for s in self.fx.shots
                if s.device == device and s.rel not in self.used]


def _quiet_times(shots: list[Shot], count: int, rng: random.Random) -> list[datetime]:
    """Times at least four hours from every existing photo."""

    def busy(when: datetime, taken: list[datetime]) -> bool:
        stamps = [s.written_date() for s in shots] + taken
        return any(
            d is not None and abs((d - when).total_seconds()) < 4 * 3600 for d in stamps
        )

    found: list[datetime] = []
    tries = 0
    while len(found) < count and tries < 5000:
        tries += 1
        when = datetime(2011, 3, 1) + timedelta(
            days=rng.randint(0, 540), hours=rng.randint(7, 21),
            minutes=rng.randint(0, 59),
        )
        if not busy(when, found):
            found.append(when.replace(microsecond=0))
    return found


def plant_missing_dates(p: Planter) -> None:
    """Six photos with no date tags at all; two name their date instead."""

    plain = [s for s in p.fx.shots if s.device in ("iphone", "canon")
             and s.rel not in p.used]
    for shot in p.pick(plain, 4):
        shot.no_date = True
        shot.mtime = IMPORT_DAY
        p.record(shot, "date_missing", None)

    # Android-style names: the file name still says when it was taken.
    rng = random.Random(p.rng.random())
    for when in _quiet_times(p.fx.shots, 2, rng):
        shot = Shot(
            rel=f"android/IMG_{when:%Y%m%d_%H%M%S}.jpg",
            device="android",
            date=when,
            no_date=True,
            mtime=IMPORT_DAY,
        )
        p.fx.shots.append(shot)
        p.record(shot, "date_missing", {"date": _iso(when)})


def plant_implausible_dates(p: Planter) -> None:
    """Clock-reset defaults, a future date and one pre-digital-camera photo."""

    junk = [
        datetime(1970, 1, 1, 0, 0, 0),
        datetime(1970, 1, 1, 0, 0, 0),
        datetime(2000, 1, 1, 0, 0, 5),
    ]
    for shot, stamp in zip(p.pick(p.free_shots("canon"), 3), junk):
        shot.date_override = stamp
        p.record(shot, "date_implausible", {"date": _iso(shot.date)})

    future = datetime(2031, 6, 11, 21, 14, 52)
    later = p.pick(p.free_shots("canon"), 1)[0]
    later.date_override = future
    p.record(later, "date_implausible", {"date": _iso(later.date)})

    # An iPhone 4 photo dated before the iPhone 4 existed (2010).
    old = datetime(2005, 8, 14, 16, 5, 0)
    phone = p.pick(p.free_shots("iphone"), 1)[0]
    phone.date_override = old
    p.record(phone, "date_implausible", {"date": _iso(phone.date)})


def plant_name_mismatches(p: Planter, rng: random.Random) -> None:
    """Three Android-named files whose EXIF date is days from the name."""

    for when in _quiet_times(p.fx.shots, 3, rng):
        wrong = when + timedelta(days=rng.choice([-6, -3, 4]),
                                 hours=rng.randint(-2, 2),
                                 minutes=rng.randint(1, 50))
        shot = Shot(
            rel=f"android/IMG_{when:%Y%m%d_%H%M%S}.jpg",
            device="android",
            date=wrong.replace(microsecond=0),
        )
        p.fx.shots.append(shot)
        p.record(shot, "date_mismatch", {"date": _iso(when)})


def plant_gps_time_mismatches(p: Planter) -> None:
    """Two iPhone photos whose GPS stamp is hours from the local time."""

    errors = [timedelta(hours=3, minutes=21), -timedelta(hours=4, minutes=9)]
    for shot, delta in zip(p.pick(p.iphone_candidates(600), 2), errors):
        shot.gps_utc_error = delta
        p.record(shot, "date_mismatch", {"date": _iso(shot.date)})


def plant_shifted_runs(p: Planter) -> None:
    """A Paris event nine hours ahead, and a Canon block one day behind."""

    fx, rng = p.fx, random.Random(p.rng.random())

    # One Paris afternoon: 12 Canon photos 9 h ahead of 10 correct iPhone ones.
    place, start = "Paris", datetime(2012, 6, 14, 10, 5, 0)
    event = fx.event
    fx.event += 1
    offset = PLACES[place][2]
    phones: list[Shot] = []
    clock = start
    for _ in range(10):
        phones.append(fx.add_shot("iphone", event, place, clock, offset))
        clock += timedelta(minutes=rng.uniform(2.5, 6.0))
    canons: list[Shot] = []
    for j in range(12):
        anchor = phones[(j * 10) // 12].date
        when = anchor + timedelta(minutes=rng.uniform(0.4, 3.5))
        canons.append(fx.add_shot("canon", event, place, when, offset))
    for shot in canons:
        shot.shift = timedelta(hours=9)
        p.record(shot, "date_shifted", {"date": _iso(shot.date)})

    # A block of consecutive Canon numbers in the middle of a run, one day late.
    block = None
    for event_no in sorted({s.event for s in fx.shots if s.device == "canon"}):
        run = [s for s in fx.shots
               if s.device == "canon" and s.event == event_no and s.rel not in p.used]
        if len(run) >= 5:
            block = run[1:1 + max(3, min(5, len(run) - 2))]
            break
    if block is None or len(block) < 3:
        raise SystemExit("no Canon run long enough for the one-day shift")
    for shot in block:
        shot.shift = timedelta(days=-1)
        p.record(shot, "date_shifted", {"date": _iso(shot.date)})


def plant_location_errors(p: Planter) -> None:
    """Stripped GPS, junk coordinates and two photos that cannot be in Sydney."""

    for shot in p.pick(p.iphone_candidates(300), 4):
        shot.strip_gps = True
        p.record(shot, "location_missing", p.neighbour_location(shot))

    # Null island: the neighbours say where it really was.
    for shot in p.pick(p.iphone_candidates(600), 2):
        lat, lon = PLACES[shot.place][0], PLACES[shot.place][1]
        shot.gps_override = (0.0, 0.0)
        truth = p.neighbour_location(shot)
        if truth is None:  # pragma: no cover - defensive
            truth = {"lat": lat, "lon": lon}
        p.record(shot, "location_invalid", truth)

    # An out-of-range latitude; exiftool writes 95 degrees without complaint.
    stray = p.pick(p.iphone_candidates(600), 1)[0]
    shot_lat, shot_lon = stray.gps or PLACES[stray.place][:2]
    stray.gps_override = (95.0, shot_lon)
    truth = p.neighbour_location(stray)
    if truth is None:  # pragma: no cover - defensive
        truth = {"lat": shot_lat, "lon": shot_lon}
    p.record(stray, "location_invalid", truth)

    # Two San Francisco photos parked in Sydney, mid-sequence.
    sydney = (-33.87, 151.21)
    sf = [s for s in p.iphone_candidates(900) if s.place == "San Francisco"]
    for shot in p.pick(sf, 2):
        shot.gps_override = sydney
        lat, lon = shot.gps
        p.record(shot, "location_outlier", {"lat": round(lat, 6), "lon": round(lon, 6)})


# --------------------------------------------------------------------------
# building and writing
# --------------------------------------------------------------------------


def build(seed: int) -> Fixture:
    """The background library: correct photos, plus the never-error files."""

    fx = Fixture(seed)
    rng = random.Random(seed ^ 0x5EED)
    places = list(PLACES)

    clock = datetime(2011, 3, 5, 9, 40, 0)
    for i in range(12):
        place = places[i % len(places)]
        fx.add_event(
            place,
            clock.replace(microsecond=0),
            clusters=rng.randint(3, 4),
            iphone_per_cluster=(2, 4),
            canon_per_cluster=(1, 2),
        )
        clock += timedelta(days=rng.randint(5, 13), hours=rng.randint(-4, 6),
                           minutes=rng.randint(0, 50))

    # Canon outings with no iPhone anywhere near: no location is normal here.
    for when in _quiet_times(fx.shots, 4, rng):
        fx.add_canon_only(rng.choice(places), when.replace(microsecond=0),
                          rng.randint(4, 7))

    fx.add_scans(6)
    fx.add_screenshots(6)
    fx.add_android(_quiet_times(fx.shots, 10, rng))
    return fx


def plant(fx: Fixture) -> list[dict]:
    """Corrupt the background and return the truth entries."""

    p = Planter(fx)
    rng = random.Random(4242)
    plant_missing_dates(p)
    plant_implausible_dates(p)
    plant_name_mismatches(p, rng)
    plant_gps_time_mismatches(p)
    plant_shifted_runs(p)
    plant_location_errors(p)
    return p.errors



_PNG_DROP = (b"tIME", b"tEXt")


def _strip_png_timestamps(path: str) -> None:
    """Drop ImageMagick's creation-time chunks so PNGs are byte-reproducible.

    magick writes a tIME chunk and a ``date:create`` tEXt keyword holding the
    wall clock; neither is capture metadata, and leaving them in would make two
    runs of one seed differ. Chunks are self-contained (each carries its own
    CRC), so copying the ones we keep needs no recomputation.
    """

    with open(path, "rb") as handle:
        data = handle.read()
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return

    out = bytearray(data[:8])
    pos = 8
    while pos + 8 <= len(data):
        length = int.from_bytes(data[pos:pos + 4], "big")
        kind = data[pos + 4:pos + 8]
        end = pos + 12 + length
        chunk = data[pos:end]
        keep = kind not in _PNG_DROP
        if kind == b"tEXt":
            keep = not data[pos + 8:pos + 8 + length].startswith(b"date:")
        if keep:
            out += chunk
        pos = end
    with open(path, "wb") as handle:
        handle.write(bytes(out))


def write_shot(dest: str, shot: Shot) -> None:
    gps = shot.written_gps()
    make_photo(
        os.path.join(dest, shot.rel),
        date=_iso(shot.written_date()),
        offset=None if shot.no_date else shot.offset,
        gps=gps,
        gps_utc=_iso(shot.written_gps_utc()),
        make=shot.make,
        model=shot.model,
        file_mtime=_iso(shot.written_mtime()),
    )
    if shot.rel.lower().endswith(".png"):
        _strip_png_timestamps(os.path.join(dest, shot.rel))


def truth_path(dest: str) -> str:
    dest = os.path.abspath(dest)
    return os.path.join(os.path.dirname(dest), os.path.basename(dest) + "-truth.json")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dest", help="folder to fill with synthetic photos")
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args(argv)

    dest = os.path.abspath(args.dest)
    os.makedirs(dest, exist_ok=True)

    fx = build(args.seed)
    errors = plant(fx)
    for i, shot in enumerate(fx.shots, 1):
        write_shot(dest, shot)
        if i % 25 == 0 or i == len(fx.shots):
            print(f"wrote {i}/{len(fx.shots)} files", file=sys.stderr)

    target = truth_path(dest)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "w", encoding="utf-8") as handle:
        json.dump({"errors": sorted(errors, key=lambda e: (e["asset_id"], e["issue"]))},
                  handle, indent=2)
        handle.write("\n")

    counts: dict[str, int] = {}
    for entry in errors:
        counts[entry["issue"]] = counts.get(entry["issue"], 0) + 1
    print(f"{len(fx.shots)} files under {dest}")
    print(f"{len(errors)} planted errors -> {target}")
    for issue in sorted(counts):
        print(f"  {counts[issue]:3d} {issue}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
