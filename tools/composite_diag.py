"""Does the IMS COMPOSITE_RADAR (several radars + rain gauges) see rain above central Tel Aviv
where the Bet Dagan PPI has its blind strip? Prints only times and mm/h (public logs):
never coordinates, credentials or addresses."""
import io, math, os, re, sys, time
from datetime import datetime, timezone, timedelta
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from forecaster import config, ims_radar, radar

BASE = ims_radar.BASE
s = ims_radar._s()
lat, lon = config.LOCATIONS["home"][1], config.LOCATIONS["home"][2]
IL = timezone(timedelta(hours=2))

page = s.get(BASE + "/ims/COMPOSITE_RADAR/", timeout=60).text
names = re.findall(r'(?i)href="(/ims/COMPOSITE_RADAR/[^"?#]+)"', page)
print("composite files:", len(names), "examples:", [n.split("/")[-1] for n in names[-4:]])
h5 = [n for n in names if n.lower().endswith((".h5", ".hdf", ".hdf5"))]
if not h5:
    print("no HDF5 files; extensions:", sorted({n.rsplit(".", 1)[-1] for n in names}))
    sys.exit(0)

def ts(n):
    m = re.search(r"(20\d{12})", n)
    return datetime.strptime(m.group(1), "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc) if m else None

files = sorted([(ts(n), n) for n in h5 if ts(n)], key=lambda x: x[0])
files = [f for f in files if f[0] > datetime.now(timezone.utc) - timedelta(minutes=150)]
import h5py
from pyproj import Proj

def walk(h):
    out = []
    h.visititems(lambda k, v: out.append(k) if isinstance(v, h5py.Dataset) else None)
    return out

def grid_value(d, row, col, km, rad_km):
    r = max(1, int(round(rad_km / km)))
    win = d[max(0, row - r):row + r + 1, max(0, col - r):col + r + 1]
    return win

described = False
rows = []
for t, n in files:
    raw = s.get(BASE + n, timeout=90).content
    with h5py.File(io.BytesIO(raw), "r") as h:
        where = {k: (v.decode() if isinstance(v, bytes) else v) for k, v in h["where"].attrs.items()}
        ds = [k for k in walk(h) if k.endswith("/data")]
        if not described:
            print("datasets:", ds[:6])
            print("where keys:", sorted(where))
            print("projdef:", where.get("projdef"))
            for k in ds[:3]:
                what = h[k.rsplit("/", 1)[0] + "/what"].attrs if (k.rsplit("/", 1)[0] + "/what") in h else {}
                print(k, "quantity:", what.get("quantity"), "gain", what.get("gain"), "offset", what.get("offset"),
                      "nodata", what.get("nodata"), "undetect", what.get("undetect"), "shape", h[k].shape)
            described = True
        k = ds[0]
        what = dict(h[k.rsplit("/", 1)[0] + "/what"].attrs)
        q = what.get("quantity"); q = q.decode() if isinstance(q, bytes) else q
        d = h[k][()].astype(np.float64)
        bad = (d == float(what.get("nodata", 65535))) | (d == float(what.get("undetect", -1e9)))
        d = d * float(what.get("gain", 1)) + float(what.get("offset", 0))
        d[bad] = 0
        if q in ("DBZH", "TH", "DBZ"):
            d = np.where(d > 5, (10 ** (d / 10) / 200) ** (1 / 1.6), 0)
        elif q == "ACRR":                  # accumulation over the product interval -> mm/h
            d = d * 6
    p = Proj(where["projdef"])
    x0, y1 = p(where["UL_lon"], where["UL_lat"]) if "UL_lon" in where else p(where["LL_lon"], where["UR_lat"])
    x, y = p(lon, lat)
    xs, ys = float(where["xscale"]), float(where["yscale"])
    col, row = int((x - x0) / xs), int((y1 - y) / ys)
    km = xs / 1000
    pt = float(d[row, col]) if 0 <= row < d.shape[0] and 0 <= col < d.shape[1] else None
    near = float(grid_value(d, row, col, km, 3).max())
    rows.append((t, q, pt, near))

# the Bet Dagan PPI at the same times (what the bot uses), same point rules
print("\n time(IL) | composite: point / max 3km | PPI: point(75% in 1.2km) / max 3km")
page = s.get(ims_radar.LIST, timeout=60).text
ppi = sorted((datetime.strptime(m2, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc), p) for p, m2 in ims_radar.NAME.findall(page))
for t, q, pt, near in rows:
    best = min(ppi, key=lambda f: abs((f[0] - t).total_seconds()))
    d = ims_radar._read(best[1])
    g = ims_radar._grid
    (pp, pn), = radar.point_series(g, [d], lat, lon)
    print(f" {t.astimezone(IL):%H:%M} | {q} {pt if pt is None else round(pt, 1)} / {round(near, 1)} | "
          f"{round(pp, 1)} / {round(pn, 1)} (PPI {best[0].astimezone(IL):%H:%M})")
