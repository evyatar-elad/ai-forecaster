"""Where exactly is the IMS radar's blind strip over central Tel Aviv? (20/12)

IMS (20/12): probably beam blockage - Hiriya to the north or the Azrieli Holon tower to the
west; their own QPE fills blocked rays by azimuthal interpolation. Here: add up the 0.3-degree
PPI rain over many rainy scans, per azimuth (from Bet Dagan) and range. A blocked ray shows up
as an azimuth much drier than its neighbours at every range behind the obstacle.
Prints only azimuths, ranges and numbers (public logs): no coordinates, credentials or addresses.
"""
import io, json, math, os, re, sys
from datetime import datetime, timezone

import numpy as np
import h5py

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from forecaster import config, ims_radar

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
MAX_FILES = 120
AZ_BIN = 1.0


def read_raw(s, path):
    raw = s.get(ims_radar.BASE + path, timeout=90)
    raw.raise_for_status()
    with h5py.File(io.BytesIO(raw.content), "r") as h:
        where = {k: (v.decode() if isinstance(v, bytes) else v) for k, v in h["where"].attrs.items()}
        what = h["dataset1/what"].attrs
        d = h["dataset1/data1/data"][()].astype(np.float32)
        bad = (d == float(what.get("nodata", 65535))) | (d == float(what.get("undetect", 0)))
        d = d * float(what.get("gain", 1.0)) + float(what.get("offset", 0.0))
        d[bad | ~np.isfinite(d)] = 0.0
        d[d < 0] = 0.0
    return ims_radar.ImsGrid(where), d


def main():
    # rainy times from our gauge log (any of the Gush Dan stations wet)
    wet = set()
    for fn in sorted(f for f in os.listdir(os.path.join(DATA, "log")) if f.startswith("ims-")):
        for line in open(os.path.join(DATA, "log", fn)):
            r = json.loads(line)
            for k in ("home", "or_yehuda"):
                v = r.get(k)
                if v and v[1] is not None and v[1] >= 0.2:
                    wet.add(int(datetime.fromisoformat(v[0]).timestamp()) // 600 * 600)
    s = ims_radar._s()
    page = s.get(ims_radar.LIST, timeout=90).text
    files = sorted((datetime.strptime(ts, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc).timestamp(), p)
                   for p, ts in ims_radar.NAME.findall(page))
    print("PPI files listed:", len(files), "wet 10-min spells:", len(wet))
    pick = []
    for t in sorted(wet):
        f = min(files, key=lambda x: abs(x[0] - (t - 600))) if files else None
        if f and abs(f[0] - (t - 600)) <= 300 and f not in pick:
            pick.append(f)
    step = max(1, len(pick) // MAX_FILES)
    pick = pick[::step][:MAX_FILES]
    print("files to read:", len(pick), flush=True)

    acc, grid, n = None, None, 0
    for _t, p in pick:
        try:
            grid, d = read_raw(s, p)
        except Exception as ex:
            print("read failed:", type(ex).__name__, flush=True)
            continue
        acc = d if acc is None else acc + d
        n += 1
    if acc is None:
        print("nothing read")
        return
    print("files read:", n, flush=True)

    h, w = acc.shape
    yy, xx = np.mgrid[0:h, 0:w]
    x = (xx - w / 2) * grid.xscale
    y = (h / 2 - yy) * grid.yscale
    rng = np.hypot(x, y) / 1000
    az = (np.degrees(np.arctan2(x, y)) + 360) % 360
    nb = int(360 / AZ_BIN)
    azb = (az / AZ_BIN).astype(int) % nb
    bands = [(3, 6), (6, 9), (9, 12), (12, 16), (16, 22), (22, 30)]
    prof = np.zeros((len(bands), nb))
    for i, (a, b) in enumerate(bands):
        m = (rng >= a) & (rng < b)
        tot = np.bincount(azb[m], weights=acc[m], minlength=nb)
        cnt = np.bincount(azb[m], minlength=nb)
        prof[i] = tot / np.maximum(cnt, 1)
    # ratio to the median of the neighbours +-8 degrees (excluding +-2)
    def ratio(row):
        out = np.zeros(nb)
        for k in range(nb):
            nbh = [row[(k + j) % nb] for j in list(range(-8, -2)) + list(range(3, 9))]
            med = np.median(nbh)
            out[k] = row[k] / med if med > 0 else np.nan
        return out
    rat = np.array([ratio(r) for r in prof])

    for name in ("home", "givatayim", "or_yehuda"):
        lat, lon = config.LOCATIONS[name][1], config.LOCATIONS[name][2]
        px, py = grid.xy(lat, lon)
        print(f"{name}: azimuth {(math.degrees(math.atan2(px, py)) + 360) % 360:.0f}°, "
              f"{math.hypot(px, py) / 1000:.1f} km from the radar")
    print("\nazimuths that are dry vs their neighbours (ratio < 0.6) in 2+ range bands:")
    for k in range(nb):
        low = [f"{a}-{b}km:{rat[i, k]:.2f}" for i, (a, b) in enumerate(bands) if rat[i, k] < 0.6]
        if len(low) >= 2:
            print(f"  {k * AZ_BIN:5.0f}°  " + "  ".join(low))
    print("\nprofile 300-40 deg (mean accumulated mm/h per scan-sum; ratio):")
    for k in list(range(300, 360)) + list(range(0, 41)):
        print(f"  {k:3d}° " + " | ".join(f"{prof[i, k] / n:6.2f} ({rat[i, k]:.2f})" for i in range(len(bands))))


if __name__ == "__main__":
    main()
