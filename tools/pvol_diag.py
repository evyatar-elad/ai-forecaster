"""Experiment (13/12 mid-check): does a higher elevation of the IMS Bet Dagan volume scan (PVOL,
16 elevations) see the rain the 0.3-degree PPI misses - over Jerusalem (blocked by the Judean
hills) and over central Tel Aviv (the blind strip)?

For the wet 10-minute spells the IMS gauges measured (our log, 6/12 on), take the nearest PVOL
file and read every elevation above Givat Ram (22), Tel Aviv coast (178) and the home point.
Prints only times, elevations and mm/h (public logs): no coordinates, credentials or addresses.
"""
import io, json, math, os, re, sys
from collections import defaultdict
from datetime import datetime, timezone, timedelta

import numpy as np
import h5py

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from forecaster import config, ims_radar

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
IL = timezone(timedelta(hours=2))
WET = 0.2            # mm in 10 minutes = the gauge says rain
MAX_FILES = 24       # PVOL files are big and slow to fetch: keep the run short


def dbz_to_rate(z):
    return np.where(z > 5, (10 ** (z / 10) / 200) ** (1 / 1.6), 0.0)


def az_range(lat0, lon0, lat, lon):
    r = 6371008.8
    p0, p1, dl = math.radians(lat0), math.radians(lat), math.radians(lon - lon0)
    c = math.acos(max(-1, min(1, math.sin(p0) * math.sin(p1) + math.cos(p0) * math.cos(p1) * math.cos(dl))))
    az = math.degrees(math.atan2(math.sin(dl) * math.cos(p1),
                                 math.cos(p0) * math.sin(p1) - math.sin(p0) * math.cos(p1) * math.cos(dl)))
    return (az + 360) % 360, r * c


def read_points(raw, pts):
    """-> {point: [(elev deg, beam height km, rate at point, max rate within ~1.5 km)]}"""
    out = defaultdict(list)
    with h5py.File(io.BytesIO(raw), "r") as h:
        w = h["where"].attrs
        lat0, lon0, h0 = float(w["lat"]), float(w["lon"]), float(w.get("height", 0))
        for ds in sorted(k for k in h if k.startswith("dataset")):
            g = h[ds]
            gw = g["where"].attrs
            el = float(gw["elangle"])
            rscale, rstart = float(gw["rscale"]), float(gw.get("rstart", 0)) * 1000
            nrays, nbins = int(gw["nrays"]), int(gw["nbins"])
            a1 = int(gw.get("a1gate", 0))
            arr = None
            for dk in sorted(k for k in g if k.startswith("data")):
                q = g[dk]["what"].attrs.get("quantity", b"")
                q = q.decode() if isinstance(q, bytes) else q
                if q in ("DBZH", "TH", "DBZ"):
                    wa = g[dk]["what"].attrs
                    d = g[dk]["data"][()].astype(np.float64)
                    bad = (d == float(wa.get("nodata", 255))) | (d == float(wa.get("undetect", 0)))
                    d = d * float(wa.get("gain", 1)) + float(wa.get("offset", 0))
                    d[bad] = -99
                    arr = dbz_to_rate(d)
                    if q == "DBZH":
                        break
            if arr is None:
                continue
            for name, (lat, lon) in pts.items():
                az, rng = az_range(lat0, lon0, lat, lon)
                ray = int(az / 360 * nrays) % nrays
                b = int((rng - rstart) / rscale)
                if not 0 <= b < nbins:
                    continue
                # beam centre height above the radar (4/3 earth)
                hkm = (math.sqrt(rng ** 2 + (8494e3) ** 2 + 2 * rng * 8494e3 * math.sin(math.radians(el))) - 8494e3 + h0) / 1000
                db = max(1, int(1500 / rscale))
                dr = max(1, int(math.degrees(1500 / max(rng, 1)) / (360 / nrays)) + 1)
                rays = [(ray + k) % nrays for k in range(-dr, dr + 1)]
                win = arr[np.ix_(rays, range(max(0, b - db), min(nbins, b + db + 1)))]
                out[name].append((round(el, 1), round(hkm, 2), round(float(arr[ray, b]), 2), round(float(win.max()), 2)))
    return out


def main():
    st = json.load(open(os.path.join(DATA, "state.json")))
    smap = (st.get("ims") or {}).get("map") or {}
    by_id = {str(v["id"]): (v["lat"], v["lon"]) for v in smap.values() if v.get("lat") is not None}
    pts = {"givat_ram": by_id.get("22"), "ta_coast": by_id.get("178"),
           "home": (config.LOCATIONS["home"][1], config.LOCATIONS["home"][2])}
    pts = {k: v for k, v in pts.items() if v}
    gauge_key = {"givat_ram": "givat_shaul", "ta_coast": "home", "home": "home"}
    # wet 10-minute spells from our gauge log
    wet = defaultdict(dict)              # point -> {utc ts: mm/10min}
    for fn in sorted(f for f in os.listdir(os.path.join(DATA, "log")) if f.startswith("ims-")):
        for line in open(os.path.join(DATA, "log", fn)):
            r = json.loads(line)
            for p, k in gauge_key.items():
                v = r.get(k)
                if v and v[1] is not None and v[1] >= WET:
                    t = int(datetime.fromisoformat(v[0]).timestamp())
                    if t >= datetime(2026, 12, 6, tzinfo=IL).timestamp():
                        wet[p][t] = v[1]
    s = ims_radar._s()
    page = s.get(ims_radar.BASE + "/ims/IMS_RADAR_RAW/", timeout=90).text
    # names like iltlv.20261111T001258Z.PVOL.h5
    files = sorted((datetime.strptime(ts, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp(), p)
                   for p, ts in re.findall(r'(?i)href="(/ims/IMS_RADAR_RAW/iltlv\.(\d{8}T\d{6}Z)\.PVOL\.h5)"', page))
    print("PVOL files listed:", len(files), "wet spells:", {k: len(v) for k, v in wet.items()})
    if not files:
        names = re.findall(r'(?i)href="([^"?#]+)"', page)
        kinds = sorted({re.sub(r"\d{8,}", "#", n.split("/")[-1]) for n in names})
        print("names:", len(names), "kinds:", kinds[:30])
        print("examples with VOL:", [n.split("/")[-1] for n in names if "VOL" in n.upper()][:5])
        return
    # the strongest spells first, a spread over points, one PVOL file per spell (scan ~5 min before the gauge's end)
    want = []
    for p in ("givat_ram", "ta_coast"):
        want += [(t, p) for t, _ in sorted(wet[p].items(), key=lambda x: -x[1])[:MAX_FILES // 2]]
    res = defaultdict(lambda: defaultdict(list))   # point -> elevation -> [(gauge mm/h, point, near)]
    done = {}
    for t, p in sorted(want):
        f = min(files, key=lambda x: abs(x[0] - (t - 300)))
        if abs(f[0] - (t - 300)) > 600:
            continue
        if f[1] not in done:
            try:
                import time as _t
                t0 = _t.time()
                raw = s.get(ims_radar.BASE + f[1], timeout=300).content
                done[f[1]] = read_points(raw, pts)
                print(f"file {len(done)}: {len(raw) // 1e6:.0f} MB, {_t.time() - t0:.0f}s", flush=True)
            except Exception as ex:
                print("read failed:", type(ex).__name__, flush=True)
                continue
        for q in ([p, "home"] if p == "ta_coast" else [p]):
            print(f"  {datetime.fromtimestamp(t, IL):%d/%m %H:%M} {q} gauge {wet[gauge_key[q]].get(t, 0) * 6:.1f} mm/h | "
                  + " ".join(f"{el}°:{v}/{n}" for el, _h, v, n in done[f[1]].get(q, [])), flush=True)
            g = wet[gauge_key[q]][t] * 6 if gauge_key[q] in wet else wet[p][t] * 6
            for el, hkm, v, near in done[f[1]].get(q, []):
                res[q][el].append((hkm, g, v, near))
    print("files read:", len(done))
    for q in res:
        print(f"\n== {q}: elevation | beam height km | spells | radar saw rain at the point (>=0.3) | within 1.5 km | median radar/gauge")
        for el in sorted(res[q]):
            rows = res[q][el]
            hit = sum(1 for _, g, v, _n in rows if v >= 0.3)
            hitn = sum(1 for _, g, v, n in rows if n >= 0.3)
            ratios = [v / g for _, g, v, _n in rows if g > 0]
            print(f" {el:5.1f}° | {np.median([r[0] for r in rows]):.2f} | {len(rows)} | {hit} | {hitn} | "
                  f"{np.median(ratios):.2f}")


if __name__ == "__main__":
    main()
