"""Runs of photos from one camera whose clock is off by a constant amount.

``date_mismatch`` says *this* photo disagrees with evidence about *this*
photo. ``date_shifted`` says the opposite: a whole run from one camera agrees
with itself and disagrees with the world by the same offset, which is what a
wrong clock or a forgotten timezone looks like. Every asset in such a run gets
a finding, all sharing one ``group``, so the owner can approve the run at once.

Method A compares the run's dates against GPS time. Method B (below) finds a
run that lines up with another device's photos once it is moved by a constant.
Method C uses file name sequence numbers. Method D compares the date embedded
in each file with the date Photos shows, for a whole camera whose files all
disagree by the same span. Standard library only; assets in, findings out.
"""

from __future__ import annotations

import hashlib
import os
import re
from bisect import bisect_left, bisect_right
from datetime import datetime, timedelta
from statistics import median

from .asset import Asset
from .detect_dates import (
    EMBEDDED_TOLERANCE,
    FIRST_DIGITAL_CAMERA_YEAR,
    NO_DATE_SOURCES,
    _camera_name,
    _human_delta,
    _is_timezone_shape,
    proposed_date,
)
from .findings import Finding, make_finding
from .timeutil import filename_date, fmt_dt, parse_dt

# Two photos from the same camera more than this apart are different outings.
RUN_GAP = 3 * 3600  # seconds

# Method A: GPS agreement.
GPS_MIN_DELTA = 300  # smaller differences are clock jitter, not a shift
GPS_CLUSTER = 120  # how tightly the deltas must agree
GPS_MIN_ASSETS = 3
GPS_HIGH_CONFIDENCE = 10

QUARTER_HOUR = 900  # timezones come in multiples of this
MAX_UTC_OFFSET = 14 * 3600

# Method C: file name sequence numbers.
BLOCK_MIN_ASSETS = 2  # one photo on its own is not a run
SEQ_CHAIN_GAP = 20  # consecutive numbers further apart than this split a chain
BLOCK_GAP = 3 * 3600  # dates further apart than this start a new block
SEQ_SLACK = 600  # tolerance either side of the neighbours' window
NETWORK_TIME_SHARE = 0.5  # known offsets above this share == self-setting clock
NEIGHBOUR_WINDOW = 2 * 86400  # the neighbours must be within two days
MAX_HOUR_SHIFT = 14 * 3600
MAX_DAY_SHIFT = 366 * 86400

# Method B: interleaving with another device's photos.
ILV_MIN_RUN = 3  # a run of two proves little on its own
ILV_MIN_REFS = 3  # and so does lining up against two photos
ILV_WINDOW = 15 * 3600  # how far around a run to look for other devices
ILV_TOLERANCE = 15 * 60  # this close is "the same moment"
ILV_STEP = 15 * 60  # clock errors come in quarter hours at worst
ILV_MAX_SHIFT = 14 * 3600
ILV_MIN_SHIFT = 30 * 60  # smaller than this is jitter, not a shifted run
ILV_MIN_SCORE = 0.6  # share of the run that must line up at the shift
ILV_MAX_ZERO_SCORE = 0.3  # share allowed to line up as already dated
ILV_MARGIN = 0.2  # the best shift must beat its nearest rival by this much
ILV_RIVAL_GAP = 3600  # a rival is more than an hour away from the best shift
ILV_MAX_CONFIDENCE = 0.85

# Method D: embedded EXIF dates versus what Photos shows.
EMBEDDED_RUN_MIN_ASSETS = 5  # one clock, or a bulk adjustment, seen many times
EMBEDDED_RUN_ROUND = 60  # gaps this close are the same gap
EMBEDDED_RUN_CONFIDENCE = 0.7


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def device_key(asset: Asset) -> str:
    """One camera == one key: make and model as written, or ``"unknown"``."""

    return f"{asset.make or ''} {asset.model or ''}".strip() or "unknown"


def is_eligible(asset: Asset) -> bool:
    """Can this asset's date say something about its camera's clock?"""

    if not asset.date or parse_dt(asset.date) is None:
        return False
    if asset.date_source in NO_DATE_SOURCES:
        return False
    return not asset.is_screenshot and not asset.is_scan


def runs_for(assets: list[Asset]) -> list[list[Asset]]:
    """This device's eligible assets, in date order, split at gaps > 3 h."""

    dated = [(parse_dt(a.date), a) for a in assets if is_eligible(a)]
    dated.sort(key=lambda item: (item[0], item[1].asset_id))
    runs: list[list[Asset]] = []
    current: list[Asset] = []
    previous = None
    for dt, asset in dated:
        if previous is not None and (dt - previous).total_seconds() > RUN_GAP:
            runs.append(current)
            current = []
        current.append(asset)
        previous = dt
    if current:
        runs.append(current)
    return runs


def group_id(device: str, first_asset_id: str, shift_seconds: int) -> str:
    """Stable id tying together every finding from one shifted run."""

    seed = f"{device}|{first_asset_id}|{shift_seconds}"
    return "shift-" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:8]


def _fmt_offset_amount(seconds: float) -> str:
    """``32400`` -> ``9h00m``, ``-1200`` -> ``20m`` (magnitude only)."""

    total = int(round(abs(seconds)))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    text = f"{hours}h{minutes:02d}m" if hours else f"{minutes}m"
    return f"{text}{secs:02d}s" if secs else text


def _fmt_shift(seconds: float) -> str:
    """A correction as ``-9h00m`` / ``+0h20m``."""

    sign = "-" if seconds < 0 else "+"
    return f"{sign}{_fmt_offset_amount(seconds)}"


def _photos(count: int) -> str:
    """``photo`` or ``photos``, agreeing with ``count``."""

    return "photo" if abs(int(count)) == 1 else "photos"


def devices(assets: list[Asset]) -> dict[str, list[Asset]]:
    """Eligible assets grouped by camera, keys in a stable order."""

    grouped: dict[str, list[Asset]] = {}
    for asset in assets:
        if is_eligible(asset):
            grouped.setdefault(device_key(asset), []).append(asset)
    return {key: grouped[key] for key in sorted(grouped)}


def _gps_delta(asset: Asset) -> float | None:
    """How far the camera's clock runs ahead of GPS time, in seconds."""

    dt = parse_dt(asset.date)
    gps = parse_dt(asset.gps_utc)
    if dt is None or gps is None:
        return None
    if asset.tz_offset is not None:
        offset = timedelta(seconds=asset.tz_offset)
        return (dt - (gps + offset)).total_seconds()

    raw = (dt - gps).total_seconds()
    steps = round(raw / QUARTER_HOUR)
    guess = max(-MAX_UTC_OFFSET, min(MAX_UTC_OFFSET, steps * QUARTER_HOUR))
    return raw - guess


# --------------------------------------------------------------------------
# method A: GPS time
# --------------------------------------------------------------------------


def _disagreeing_gps_deltas(run: list[Asset]) -> list[float]:
    """Deltas for the run's photos whose clock and GPS time disagree."""

    deltas = []
    for asset in run:
        if asset.kind == "video" or not asset.gps_utc:
            continue
        delta = _gps_delta(asset)
        if delta is not None and abs(delta) > GPS_MIN_DELTA:
            deltas.append(delta)
    return deltas


def _shift_from_gps(run: list[Asset]) -> int | None:
    """The constant offset this run's GPS times imply, or None."""

    deltas = _disagreeing_gps_deltas(run)
    if len(deltas) < GPS_MIN_ASSETS:
        return None
    centre = median(deltas)
    if any(abs(d - centre) > GPS_CLUSTER for d in deltas):
        return None
    shift = int(round(centre))
    return shift or None


def check_gps_shifts(assets: list[Asset]) -> list[Finding]:
    """Method A over every device's runs."""

    findings: list[Finding] = []
    for device, group in devices(assets).items():
        for run in runs_for(group):
            shift = _shift_from_gps(run)
            if shift is None:
                continue
            count = len(_disagreeing_gps_deltas(run))
            confidence = 0.9 if count >= GPS_HIGH_CONFIDENCE else 0.85
            side = "behind" if shift > 0 else "ahead of"
            evidence = (
                f"{count} of {len(run)} photos from {_camera_name(run[0])} in this "
                f"run have GPS time {_fmt_offset_amount(shift)} {side} the clock; "
                f"shifted by {_fmt_shift(-shift)}"
            )
            gid = group_id(device, run[0].asset_id, shift)
            for asset in run:
                dt = parse_dt(asset.date)
                findings.append(
                    make_finding(
                        asset,
                        "date",
                        "date_shifted",
                        proposed_date(asset, dt - timedelta(seconds=shift)),
                        confidence,
                        evidence,
                        gid,
                    )
                )
    return findings


# --------------------------------------------------------------------------
# method C: file sequence numbers
# --------------------------------------------------------------------------

_TRAILING_DIGITS = re.compile(r"(\d{3,})$")


def seq_number(filename: str | None) -> int | None:
    """The counter at the end of a camera's own file name, if it has one.

    ``IMG_1234.JPG`` -> 1234, ``DSC01234.JPG`` -> 1234 (leading zeros count),
    ``P1010001.JPG`` -> 1010001. Names that hold a date instead of a counter
    give ``None``, and so do names with no trailing run of three or more
    digits.
    """

    if not filename:
        return None
    if filename_date(filename) is not None:
        return None
    stem = os.path.splitext(os.path.basename(filename.replace("\\", "/")))[0]
    match = _TRAILING_DIGITS.search(stem)
    return int(match.group(1)) if match else None


def _name(asset: Asset) -> str:
    return asset.filename or os.path.basename(asset.path)


def comparable_date(asset: Asset) -> datetime | None:
    """The moment to compare this asset at: UTC, or local without an offset.

    A phone's ``date`` is wall clock where it was shot, so a trip to +13:00
    makes perfectly ordered photos look out of order. Subtracting the known
    offset compares instants instead of wall clocks; assets with no offset
    have nothing better than their local time.
    """

    dt = parse_dt(asset.date)
    if dt is None:
        return None
    if asset.tz_offset is not None:
        return dt - timedelta(seconds=asset.tz_offset)
    return dt


def sets_its_own_clock(group: list[Asset]) -> bool:
    """Does most of this device's output arrive with a known UTC offset?

    Phones take their time from the network -- that is where the offsets come
    from -- so their sequence numbers say nothing GPS time does not already
    say, and travelling makes them actively misleading. Such devices are left
    to method A.
    """

    if not group:
        return False
    known = sum(1 for asset in group if asset.tz_offset is not None)
    return known > len(group) * NETWORK_TIME_SHARE


def chains_for(assets: list[Asset]) -> list[list[Asset]]:
    """Numbered assets in number order, split where the numbers jump.

    Two things make a chain worthless and it is dropped whole:

    * a sequence number that appears twice. Real libraries reuse numbers --
      several cameras of one model, or a counter that wrapped at 9999 -- so
      two ``IMG_0176.JPG`` files are unrelated photos, not one run;
    * every asset dated before digital cameras existed, whose date is judged
      by ``date_implausible`` rather than by its neighbours.
    """

    numbered = []
    for asset in assets:
        number = seq_number(asset.filename or "")
        dt = parse_dt(asset.date)
        if number is None or dt is None or dt.year < FIRST_DIGITAL_CAMERA_YEAR:
            continue
        numbered.append((number, asset))
    numbered.sort(key=lambda item: (item[0], item[1].asset_id))

    chains: list[list[tuple[int, Asset]]] = []
    current: list[tuple[int, Asset]] = []
    previous: int | None = None
    for number, asset in numbered:
        if previous is not None and number - previous > SEQ_CHAIN_GAP:
            chains.append(current)
            current = []
        current.append((number, asset))
        previous = number
    if current:
        chains.append(current)

    return [
        [asset for _, asset in chain]
        for chain in chains
        if len({number for number, _ in chain}) == len(chain)
    ]


def blocks_for(chain: list[Asset]) -> list[list[Asset]]:
    """A chain split into stretches whose dates are within 3 h of each other.

    The gaps are measured in UTC whenever the offset is known, so a flight
    across the Pacific does not look like a break in the outing.
    """

    blocks: list[list[Asset]] = []
    current: list[Asset] = []
    previous: datetime | None = None
    for asset in chain:
        dt = comparable_date(asset)
        if previous is not None and abs((dt - previous).total_seconds()) > BLOCK_GAP:
            blocks.append(current)
            current = []
        current.append(asset)
        previous = dt
    if current:
        blocks.append(current)
    return blocks


def _block_shift(
    block: list[Asset], before: datetime, after: datetime
) -> int | None:
    """Smallest offset that moves every date in ``block`` into the window.

    The window is the neighbours' dates widened by ``SEQ_SLACK`` either side,
    the same tolerance that decided the block was out of place: a shifted
    photo landing a few seconds outside them is still between them.

    The offset is a whole number of hours within +/-14 h (a timezone or a
    day-boundary slip) or a whole number of days within +/-366 d. ``None``
    when no such offset fits.
    """

    dates = [comparable_date(a) for a in block]
    slack = timedelta(seconds=SEQ_SLACK)
    low = int(round((max(dates) - after - slack).total_seconds()))  # shift >= low
    high = int(round((min(dates) - before + slack).total_seconds()))  # shift <= high
    if low > high:
        return None

    hours = range(-MAX_HOUR_SHIFT // 3600, MAX_HOUR_SHIFT // 3600 + 1)
    days = range(-MAX_DAY_SHIFT // 86400, MAX_DAY_SHIFT // 86400 + 1)
    candidates = {n * 3600 for n in hours} | {n * 86400 for n in days}
    for shift in sorted(candidates - {0}, key=lambda s: (abs(s), s)):
        if low <= shift <= high:
            return shift
    return None


def check_sequence_shifts(assets: list[Asset]) -> list[Finding]:
    """Method C: a block numbered between two others but dated outside them.

    Only blocks of two or more photos are judged, and only when an offset
    exists that would put the whole block between its neighbours (within
    ``SEQ_SLACK``); without such an offset there is nothing to propose, so
    nothing is reported.

    Comparisons happen in UTC where the offset is known, and devices that set
    their own clocks (``sets_its_own_clock``) are skipped entirely.
    """

    findings: list[Finding] = []
    for device, group in devices(assets).items():
        if sets_its_own_clock(group):
            continue
        for chain in chains_for(group):
            blocks = blocks_for(chain)
            for index in range(1, len(blocks) - 1):
                finding = _block_finding(
                    device, blocks[index - 1], blocks[index], blocks[index + 1]
                )
                findings.extend(finding)
    return findings


def _block_finding(
    device: str,
    before: list[Asset],
    block: list[Asset],
    after: list[Asset],
) -> list[Finding]:
    if len(block) < BLOCK_MIN_ASSETS:
        return []

    first, last = before[-1], after[0]
    before_date = comparable_date(first)
    after_date = comparable_date(last)

    # The neighbours have to describe one stretch of time themselves.
    gap = (after_date - before_date).total_seconds()
    if gap < 0 or gap > NEIGHBOUR_WINDOW:
        return []

    block_dates = [comparable_date(a) for a in block]
    outside = (
        block_dates[0] < before_date - timedelta(seconds=SEQ_SLACK)
        or block_dates[-1] > after_date + timedelta(seconds=SEQ_SLACK)
    )
    # A block that clearly outnumbers its neighbours -- more than twice as
    # many photos as they have between them -- is the majority here, and its
    # dates are the likelier story. A block of comparable size stands or falls
    # on whether an offset fits at all.
    if not outside or len(block) > 2 * (len(before) + len(after)):
        return []

    shift = _block_shift(block, before_date, after_date)
    if shift is None:
        return []

    dates = f"{fmt_dt(min(block_dates))}-{fmt_dt(max(block_dates))}"
    evidence = (
        f"photos {_name(block[0])}-{_name(block[-1])} are numbered between "
        f"{_name(first)} ({fmt_dt(before_date)}) and {_name(last)} "
        f"({fmt_dt(after_date)}) but dated {dates}"
    )
    gid = group_id(device, block[0].asset_id, shift)

    findings: list[Finding] = []
    for asset in block:
        dt = parse_dt(asset.date)
        findings.append(
            make_finding(
                asset,
                "date",
                "date_shifted",
                proposed_date(asset, dt - timedelta(seconds=shift)),
                0.75,
                evidence,
                gid,
            )
        )
    return findings


# --------------------------------------------------------------------------
# method B: another device's photos, interleaved
# --------------------------------------------------------------------------


def _epoch(dt: datetime) -> int:
    """A naive datetime as whole seconds on a fixed, DST-free scale.

    Only differences matter here, and ``datetime.timestamp()`` would let the
    machine's daylight saving rules bend them by an hour.
    """

    return dt.toordinal() * 86400 + dt.hour * 3600 + dt.minute * 60 + dt.second


def is_reference(asset: Asset) -> bool:
    """Can this asset stand in for the truth about when something happened?

    A reference device states its own moment: GPS time, or a date that came
    with a UTC offset and so was set from a network clock. A camera whose
    clock is a mystery cannot be evidence against another one.
    """

    return is_eligible(asset) and (
        bool(asset.gps_utc) or asset.tz_offset is not None
    )


def _reference_index(
    assets: list[Asset],
) -> tuple[list[int], list[str], dict[str, str]]:
    """Every reference asset as (epoch seconds, device key), in date order.

    One sorted list for all devices, so a run can find its neighbours with two
    bisects instead of walking the library. The third value maps each device
    key to the camera name to call it in the evidence.
    """

    names: dict[str, str] = {}
    rows: list[tuple[float, str]] = []
    for asset in assets:
        if not is_reference(asset):
            continue
        key = device_key(asset)
        names.setdefault(key, _camera_name(asset))
        rows.append((_epoch(parse_dt(asset.date)), key))

    rows.sort()
    return [r[0] for r in rows], [r[1] for r in rows], names


def _sets_its_own_time(run: list[Asset]) -> bool:
    """Does most of this run already carry its own answer to "when"?

    Such a run is method A's business (GPS time) or needs no help at all; the
    interleaving test only makes sense for a camera that guesses.
    """

    timed = sum(
        1 for asset in run if asset.tz_offset is not None or asset.gps_utc
    )
    return timed > len(run) * NETWORK_TIME_SHARE


def _matches(dates: list[int], refs: list[int], shift: int) -> int:
    """How many of ``dates - shift`` land within 15 minutes of a reference."""

    hits = 0
    tolerance = ILV_TOLERANCE
    for value in dates:
        target = value - shift
        index = bisect_left(refs, target - tolerance)
        if index < len(refs) and refs[index] <= target + tolerance:
            hits += 1
    return hits


def _best_shift(
    counts: list[int], candidates: list[int]
) -> tuple[int, int, int]:
    """``(best shift, best count, best count among distant rivals)``.

    Ties go to the smallest shift in absolute value; a rival is any candidate
    more than an hour away from the winner.
    """

    order = sorted(
        range(len(candidates)), key=lambda i: (abs(candidates[i]), candidates[i])
    )
    best_index = order[0]
    for index in order:
        if counts[index] > counts[best_index]:
            best_index = index

    winner = candidates[best_index]
    rival = max(
        (
            counts[index]
            for index, candidate in enumerate(candidates)
            if abs(candidate - winner) > ILV_RIVAL_GAP
        ),
        default=0,
    )
    return winner, counts[best_index], rival


def _interleaved_run(
    run: list[Asset], epochs: list[int], owners: list[str],
    names: dict[str, str], device: str,
) -> tuple[int, int, int, str, int] | None:
    """The shift that interleaves ``run`` with other devices, if there is one.

    Returns ``(shift seconds, matches at the shift, matches as dated, name of
    the reference device that matched most, how many photos that device has in
    the window)``, or ``None`` when the run says nothing: too few photos either
    side, a shift that is really no shift, a rival shift just as good, or
    photos that already line up.
    """

    dates = sorted(_epoch(parse_dt(a.date)) for a in run)
    low = bisect_left(epochs, dates[0] - ILV_WINDOW)
    high = bisect_right(epochs, dates[-1] + ILV_WINDOW)
    window = [
        (epochs[i], owners[i]) for i in range(low, high) if owners[i] != device
    ]
    if len(window) < ILV_MIN_REFS:
        return None

    refs = [moment for moment, _ in window]
    candidates = list(range(-ILV_MAX_SHIFT, ILV_MAX_SHIFT + 1, ILV_STEP))
    counts = [_matches(dates, refs, shift) for shift in candidates]

    total = len(dates)
    zero = counts[candidates.index(0)]
    shift, best, rival = _best_shift(counts, candidates)
    if (
        abs(shift) < ILV_MIN_SHIFT
        or best < total * ILV_MIN_SCORE
        or zero > total * ILV_MAX_ZERO_SCORE
        or best - rival < total * ILV_MARGIN
    ):
        return None

    tallies: dict[str, int] = {}
    for value in dates:
        target = value - shift
        index = bisect_left(refs, target - ILV_TOLERANCE)
        if index < len(refs) and refs[index] <= target + ILV_TOLERANCE:
            owner = window[index][1]
            tallies[owner] = tallies.get(owner, 0) + 1
    top = min(tallies, key=lambda owner: (-tallies[owner], owner))
    seen = sum(1 for _, owner in window if owner == top)
    return shift, best, zero, names[top], seen


def check_interleaved_shifts(assets: list[Asset]) -> list[Finding]:
    """Method B: a run that only interleaves with the rest once it is moved.

    Each device's runs are judged against the other devices' dated photos --
    those carrying GPS time or a UTC offset. The shift that makes most of the
    run land within 15 minutes of such a photo wins, provided it moves the run
    by at least half an hour, clearly beats every rival shift, and does not
    merely confirm photos that already agreed.

    Devices that set their own clocks (``sets_its_own_clock``, as in method C)
    are never put on trial: their dates come from the network, so a run of
    theirs disagreeing with a camera says about the camera, not them -- and
    blaming the one device that keeps good time is exactly how this test would
    invent a second, opposite shift for the same event.
    """

    epochs, owners, names = _reference_index(assets)
    if not epochs:
        return []

    findings: list[Finding] = []
    for device, group in devices(assets).items():
        if sets_its_own_clock(group):
            continue
        for run in runs_for(group):
            if len(run) < ILV_MIN_RUN or _sets_its_own_time(run):
                continue
            verdict = _interleaved_run(run, epochs, owners, names, device)
            if verdict is None:
                continue
            shift, matched, as_dated, ref_name, ref_total = verdict
            confidence = min(
                ILV_MAX_CONFIDENCE,
                0.5 + 0.4 * (matched - as_dated) / len(run),
            )
            evidence = (
                f"{matched} of {len(run)} {_photos(len(run))} from "
                f"{_camera_name(run[0])} line up with {ref_total} "
                f"{_photos(ref_total)} from {ref_name} when moved "
                f"{_fmt_shift(-shift)}; {as_dated} line up as dated"
            )
            gid = group_id(device, run[0].asset_id, shift)
            for asset in run:
                dt = parse_dt(asset.date)
                findings.append(
                    make_finding(
                        asset,
                        "date",
                        "date_shifted",
                        proposed_date(asset, dt - timedelta(seconds=shift)),
                        round(confidence, 2),
                        evidence,
                        gid,
                    )
                )
    return findings


# --------------------------------------------------------------------------
# method D: embedded dates that all disagree by the same span
# --------------------------------------------------------------------------


def _embedded_gap(asset: Asset) -> float | None:
    """How far the date Photos shows sits behind this file's own EXIF date.

    ``None`` when the asset cannot say anything about its camera's clock, when
    the two dates agree to within a minute, or when they differ only by a
    timezone -- there neither source claims the moment is wrong.
    """

    if asset.date_source != "photos" or asset.kind != "photo":
        return None
    dt = parse_dt(asset.date)
    exif = parse_dt(asset.exif_date)
    if dt is None or exif is None:
        return None
    gap = (exif - dt).total_seconds()
    if abs(gap) <= EMBEDDED_TOLERANCE or _is_timezone_shape(gap):
        return None
    return gap


def embedded_runs_for(assets: list[Asset]) -> list[tuple[int, list[Asset]]]:
    """This device's photos, bucketed by a shared EXIF-versus-shown gap.

    Each bucket holds ``(gap in whole minutes, assets in date order)`` and the
    buckets come back in gap order. A camera whose clock was wrong, or whose
    dates were adjusted in bulk, lands entirely in one bucket; photos whose
    disagreements are their own business land in small ones.
    """

    buckets: dict[int, list[tuple[datetime, str, Asset]]] = {}
    for asset in assets:
        gap = _embedded_gap(asset)
        if gap is None:
            continue
        key = int(round(gap / EMBEDDED_RUN_ROUND)) * EMBEDDED_RUN_ROUND
        buckets.setdefault(key, []).append(
            (parse_dt(asset.date), asset.asset_id, asset)
        )

    return [
        (
            key,
            [a for _, _, a in sorted(rows, key=lambda row: (row[0], row[1]))],
        )
        for key, rows in sorted(buckets.items())
    ]


def check_embedded_runs(assets: list[Asset]) -> list[Finding]:
    """Method D: one device whose files all disagree with Photos alike.

    Only runs of five or more photos are reported; a lone disagreement is
    rule 4's business (``date_mismatch``), not evidence about a camera.
    """

    findings: list[Finding] = []
    for device, group in devices(assets).items():
        for gap, run in embedded_runs_for(group):
            if len(run) < EMBEDDED_RUN_MIN_ASSETS:
                continue
            side = "earlier" if gap > 0 else "later"
            evidence = (
                f"{len(run)} photos from {_camera_name(run[0])} show a date "
                f"{_human_delta(gap)} {side} than the date embedded in each "
                "file; the embedded dates are consistent with each other"
            )
            gid = group_id(device, run[0].asset_id, gap)
            for asset in run:
                findings.append(
                    make_finding(
                        asset,
                        "date",
                        "date_shifted",
                        proposed_date(asset, parse_dt(asset.exif_date)),
                        EMBEDDED_RUN_CONFIDENCE,
                        evidence,
                        gid,
                    )
                )
    return findings


# --------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------


def check_shifts(assets: list[Asset]) -> list[Finding]:
    """``date_shifted`` findings; at most one per asset, GPS time first."""

    findings = check_gps_shifts(assets)
    claimed = {f.asset_id for f in findings}
    rest = [a for a in assets if a.asset_id not in claimed]
    findings.extend(check_sequence_shifts(rest))
    # Method B judges what A and C left, and against those same leftovers: a
    # photo already explained is no evidence about another camera. Method D
    # goes last so the methods with independent evidence keep their claim.
    claimed |= {f.asset_id for f in findings}
    rest = [a for a in assets if a.asset_id not in claimed]
    findings.extend(check_interleaved_shifts(rest))
    claimed |= {f.asset_id for f in findings}
    rest = [a for a in assets if a.asset_id not in claimed]
    findings.extend(check_embedded_runs(rest))
    return findings
