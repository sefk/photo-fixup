"""Hidden judging fixture: synthetic photos with planted metadata errors."""
import json, os, random, subprocess, sys, time
from datetime import datetime, timedelta
from pathlib import Path

random.seed(20261208)
root = Path(sys.argv[1]); root.mkdir(parents=True, exist_ok=True)
args, truth, mtimes = [], [], {}
n = 0

def img(rel, fmt="jpg"):
    p = root / rel; p.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["magick", "-size", "160x120", f"plasma:fractal", "-seed", str(random.randint(0, 10**6)), str(p)], check=True)
    return p

def photo(rel, dt=None, off=None, make=None, model=None, gps=None, gps_utc=None, mtime=None):
    p = img(rel)
    a = ["-overwrite_original"]
    if dt:
        s = dt.strftime("%Y:%m:%d %H:%M:%S")
        a += [f"-DateTimeOriginal={s}", f"-CreateDate={s}", f"-ModifyDate={s}"]
        if off: a += [f"-OffsetTimeOriginal={off}", f"-OffsetTime={off}", f"-OffsetTimeDigitized={off}"]
    if make: a += [f"-Make={make}", f"-Model={model}"]
    if gps:
        lat, lon = gps
        a += [f"-GPSLatitude={abs(lat)}", f"-GPSLatitudeRef={'N' if lat>=0 else 'S'}",
              f"-GPSLongitude={abs(lon)}", f"-GPSLongitudeRef={'E' if lon>=0 else 'W'}"]
    if gps_utc:
        a += [f"-GPSDateStamp={gps_utc.strftime('%Y:%m:%d')}", f"-GPSTimeStamp={gps_utc.strftime('%H:%M:%S')}"]
    if len(a) > 1: args.extend(a + [str(p), "-execute"])
    mtimes[str(p)] = (mtime or dt or datetime(2024, 3, 3, 12)).timestamp()

def T(rel, category, issues, proposed=None, optional=False, note=""):
    truth.append(dict(asset_id=rel, category=category, issues=issues, proposed=proposed, optional=optional, note=note))

def iso(dt, off=None): return dt.strftime("%Y-%m-%dT%H:%M:%S") + (off or "")
def jit(c, km=0.3): return (c[0] + random.uniform(-km, km) / 111, c[1] + random.uniform(-km, km) / 111)
IP6, IP8, CAN, OLD = ("Apple", "iPhone 6"), ("Apple", "iPhone 8"), ("Canon", "Canon EOS 6D Mark II"), ("Canon", "Canon PowerShot A520")

# A: Paris 2015, iPhone with GPS. Planted: 3 missing location, 1 null island, 1 outlier.
paris = (48.8584, 2.2945); t = datetime(2015, 6, 20, 10, 0, 5)
for i in range(30):
    t += timedelta(seconds=random.randint(120, 480)); rel = f"2015-paris/IMG_{2100+i}.JPG"
    utc = t - timedelta(hours=2); g = jit(paris)
    if i in (7, 15, 22):
        photo(rel, t, "+02:00", *IP6); T(rel, "location", ["location_missing"], dict(lat=paris[0], lon=paris[1]))
    elif i == 11:
        photo(rel, t, "+02:00", *IP6, gps=(0.0, 0.0), gps_utc=utc); T(rel, "location", ["location_invalid", "location_outlier"], dict(lat=paris[0], lon=paris[1]))
    elif i == 19:
        photo(rel, t, "+02:00", *IP6, gps=(-33.8568, 151.2153), gps_utc=utc); T(rel, "location", ["location_outlier"], dict(lat=paris[0], lon=paris[1]))
    else:
        photo(rel, t, "+02:00", *IP6, gps=g, gps_utc=utc)

# B: Yosemite 2018. iPhone 8 good. Canon (GPS-capable) clock is 9h ahead: GPS UTC time shows it.
yos = (37.7456, -119.5936); t = datetime(2018, 8, 10, 9, 0, 0)
for i in range(20):
    t += timedelta(seconds=random.randint(300, 900)); rel = f"2018-yosemite/IMG_{4000+i}.JPG"
    photo(rel, t, "-07:00", *IP8, gps=jit(yos, 1), gps_utc=t + timedelta(hours=7))
t = datetime(2018, 8, 10, 9, 10, 0)
for i in range(15):
    t += timedelta(seconds=random.randint(400, 1100)); rel = f"2018-yosemite/_MG_{7300+i}.JPG"
    wrong = t + timedelta(hours=9)
    photo(rel, wrong, None, *CAN, gps=jit(yos, 1), gps_utc=t + timedelta(hours=7))
    T(rel, "date", ["date_shifted", "date_mismatch"], dict(date=iso(t, "-07:00")), note="clock +9h vs GPS UTC")

# C: 2006 compact camera, no GPS anywhere. Trap: no findings expected.
t = datetime(2006, 12, 24, 16, 0, 0)
for i in range(25):
    t += timedelta(seconds=random.randint(60, 2000)); photo(f"2006-xmas/IMG_{310+i:04d}.JPG", t, None, *OLD)

# D: travel trap. SFO then Tokyo 14h later, proper offsets. No findings expected.
sfo, tok = (37.6213, -122.3790), (35.6595, 139.7005); t = datetime(2019, 4, 2, 9, 0, 0)
for i in range(6):
    t += timedelta(minutes=7); photo(f"2019-japan/IMG_{5000+i}.JPG", t, "-07:00", *IP8, gps=jit(sfo), gps_utc=t + timedelta(hours=7))
t = datetime(2019, 4, 3, 16, 30, 0)  # JST; = 07:30 UTC Apr 3, 14h+ after SFO
for i in range(14):
    t += timedelta(minutes=11); photo(f"2019-japan/IMG_{5006+i}.JPG", t, "+09:00", *IP8, gps=jit(tok, 2), gps_utc=t - timedelta(hours=9))

# E: no capture date at all.
for i in range(6):
    rel = f"misc/scan_{i:03d}.jpg"; photo(rel, None, mtime=datetime(2024, 3, 3, 12, i))
    T(rel, "date", ["date_missing"], None)

# F: implausible dates.
for i, (dt, mk) in enumerate([(datetime(1970, 1, 1, 0, 0, 0), OLD), (datetime(1970, 1, 1, 0, 0, 7), OLD),
        (datetime(2000, 1, 1, 0, 0, 12), OLD), (datetime(1980, 1, 1, 0, 0, 3), OLD),
        (datetime(2031, 5, 5, 12, 0, 0), IP8), (datetime(2033, 1, 9, 8, 30, 0), IP8),
        (datetime(1995, 7, 1, 13, 0, 0), IP6), (datetime(1999, 3, 14, 9, 26, 0), IP6)]):
    rel = f"misc/DSC_{9000+i}.JPG"; photo(rel, dt, None, *mk, mtime=datetime(2016, 5, 1, 10, i))
    T(rel, "date", ["date_implausible"], None, note=str(dt))

# G: filename date disagrees with EXIF (5), and agrees (5, trap).
for i in range(5):
    real = datetime(2017, 7, 4, 15, 30, 12) + timedelta(minutes=13 * i)
    rel = f"android/IMG_{real.strftime('%Y%m%d_%H%M%S')}.jpg"
    photo(rel, datetime(2012, 1, 1, 0, 0, 30 + i), None, "samsung", "SM-G950U", mtime=real)
    T(rel, "date", ["date_mismatch", "date_implausible"], dict(date=iso(real)))
for i in range(5):
    real = datetime(2017, 9, 16, 11, 5, 40) + timedelta(minutes=9 * i)
    photo(f"android/IMG_{real.strftime('%Y%m%d_%H%M%S')}.jpg", real, None, "samsung", "SM-G950U")

# H: screenshots, no EXIF, date in name. Either a date finding or none is acceptable.
for i in range(3):
    rel = f"misc/Screenshot 2020-03-0{i+5} at 10.11.12.png"
    p = root / rel; subprocess.run(["magick", "-size", "160x120", "plasma:fractal", str(p)], check=True)
    mtimes[str(p)] = datetime(2020, 3, 5 + i, 10, 11, 12).timestamp()
    T(rel, "date", ["date_missing", "date_mismatch"], dict(date=f"2020-03-0{i+5}T10:11:12"), optional=True)

(root.parent / "args.txt").write_text("\n".join(args) + "\n")
subprocess.run(["exiftool", "-q", "-@", str(root.parent / "args.txt")], check=True)
for p, m in mtimes.items(): os.utime(p, (m, m))
(root.parent / "truth.json").write_text(json.dumps(truth, indent=1))
print(sum(1 for _ in root.rglob("*") if _.is_file()), "files;", len(truth), "truth rows")
