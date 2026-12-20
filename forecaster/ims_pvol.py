"""The IMS volume scan (PVOL, 16 elevations), 1.5-degree elevation only (20/12).

The 0.3-degree PPI we use is blocked by the Judean hills: 0 of 182 wet 10-minute spells seen
at Givat Ram. The 1.5-degree beam clears them (experiment 15/12: 11 of 12 spells, closest
intensity to the gauge) and also sees the blind strip over central Tel Aviv. A PVOL file is
~12 MB and slow to fetch (~100 s), so a background thread keeps the newest few 1.5-degree
fields, projected onto the PPI grid; ims_radar merges them into each PPI frame
(max of the two, up to MAX_KM from the radar).
"""
import io
import math
import re
import threading
import time
import traceback
from datetime import datetime, timezone

import numpy as np

ELEV = 1.5
MAX_KM = 80.0          # Jerusalem is ~50 km away; farther out the beam rises above the rain layer
KEEP_S = 50 * 60       # the newest scans the PPI frames may need (4 frames x 10 min + slack)
NAME = re.compile(r'(?i)href="(/ims/IMS_RADAR_RAW/iltlv\.(\d{8}T\d{6}Z)\.PVOL\.h5)"')

_fields = {}           # scan time (epoch) -> float32 mm/h on the PPI grid
_lock = threading.Lock()
_thread = None
status = {"started": None, "last_t": None, "age_min": None, "dl_s": None, "error": None, "n": 0}
_map = None            # (geometry key, (pixel index, polar index)) for the projection


def _dbz_to_rate(z):
    """Marshall-Palmer, like RainViewer; dBZ <= 5 = no rain."""
    return np.where(z > 5, (10 ** (z / 10) / 200) ** (1 / 1.6), 0.0).astype(np.float32)


def _project(grid, shape, nrays, nbins, rscale, rstart, a1):
    """cartesian PPI pixel -> (ray, bin) of the polar scan, within MAX_KM."""
    h, w = shape
    yy, xx = np.mgrid[0:h, 0:w]
    x = (xx - w / 2) * grid.xscale
    y = (h / 2 - yy) * grid.yscale
    gr = np.hypot(x, y)
    az = (np.degrees(np.arctan2(x, y)) + 360) % 360
    slant = gr / math.cos(math.radians(ELEV))
    ray = (np.floor(az / 360 * nrays).astype(int)) % nrays
    b = np.floor((slant - rstart) / rscale).astype(int)
    m = (gr <= MAX_KM * 1000) & (b >= 0) & (b < nbins)
    pix = np.flatnonzero(m)
    return pix, ray.reshape(-1)[pix] * nbins + b.reshape(-1)[pix]


def read(raw, grid, shape):
    """PVOL bytes -> 1.5-degree rain field (mm/h) on the PPI grid."""
    import h5py
    global _map
    from scipy.ndimage import uniform_filter
    with h5py.File(io.BytesIO(raw), "r") as hf:
        best = None
        for ds in (k for k in hf if k.startswith("dataset")):
            el = float(hf[ds]["where"].attrs["elangle"])
            if best is None or abs(el - ELEV) < abs(best[1] - ELEV):
                best = (ds, el)
        g = hf[best[0]]
        gw = g["where"].attrs
        nrays, nbins = int(gw["nrays"]), int(gw["nbins"])
        rscale, rstart = float(gw["rscale"]), float(gw.get("rstart", 0)) * 1000
        arr = None
        for dk in sorted(k for k in g if k.startswith("data")):
            q = g[dk]["what"].attrs.get("quantity", b"")
            q = q.decode() if isinstance(q, bytes) else q
            if q in ("DBZH", "TH", "DBZ"):
                wa = g[dk]["what"].attrs
                d = g[dk]["data"][()].astype(np.float32)
                bad = (d == float(wa.get("nodata", 255))) | (d == float(wa.get("undetect", 0)))
                d = d * float(wa.get("gain", 1)) + float(wa.get("offset", 0))
                d[bad] = -99
                arr = _dbz_to_rate(d)
                if q == "DBZH":
                    break
        if arr is None:
            raise RuntimeError("PVOL: no reflectivity at %.1f" % best[1])
    key = (shape, nrays, nbins, rscale, rstart)
    if _map is None or _map[0] != key:
        _map = (key, _project(grid, shape, nrays, nbins, rscale, rstart, 0))
    pix, pol = _map[1]
    out = np.zeros(shape, np.float32).reshape(-1)
    out[pix] = arr.reshape(-1)[pol]
    out = out.reshape(shape)
    # same speckle filter as the PPI
    wet = (out >= 0.1).astype(np.float32)
    neigh = uniform_filter(wet, size=3, mode="constant") * 9 - wet
    out[(wet > 0) & (neigh < 3)] = 0.0
    return out


def _loop(session_maker, grid_getter):
    s = session_maker()
    from . import ims_radar
    while True:
        try:
            grid, shape = grid_getter()
            if grid is None:
                time.sleep(30)
                continue
            page = s.get(ims_radar.BASE + "/ims/IMS_RADAR_RAW/", timeout=90).text
            files = sorted((datetime.strptime(ts, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp(), p)
                           for p, ts in NAME.findall(page))
            now = time.time()
            want = [(t, p) for t, p in files if now - t < KEEP_S]
            for t, p in reversed(want):              # newest first
                with _lock:
                    have = t in _fields
                if have:
                    continue
                t0 = time.time()
                raw = s.get(ims_radar.BASE + p, timeout=300).content
                f = read(raw, grid, shape)
                with _lock:
                    _fields[t] = f
                    for old in [k for k in _fields if now - k > KEEP_S]:
                        del _fields[old]
                status.update(last_t=int(t), age_min=round((time.time() - t) / 60, 1),
                              dl_s=round(time.time() - t0), error=None, n=len(_fields))
                print(f"PVOL {ELEV}: scan {datetime.fromtimestamp(t, timezone.utc):%H:%M}Z, "
                      f"{len(raw) // 1_000_000} MB in {time.time() - t0:.0f}s, age {status['age_min']} min", flush=True)
                break                                 # re-list: newer scans may have arrived
            else:
                time.sleep(45)
        except Exception as ex:
            status["error"] = f"{type(ex).__name__}"
            print("PVOL thread:", type(ex).__name__, str(ex)[:120], flush=True)
            traceback.print_exc(limit=1)
            time.sleep(60)


def start(session_maker, grid_getter):
    global _thread
    if _thread is None or not _thread.is_alive():
        status["started"] = int(time.time())
        _thread = threading.Thread(target=_loop, args=(session_maker, grid_getter), daemon=True)
        _thread.start()


def field_for(t, tol=300):
    """the 1.5-degree field scanned within tol seconds of t, or None."""
    with _lock:
        if not _fields:
            return None
        k = min(_fields, key=lambda x: abs(x - t))
        return _fields[k] if abs(k - t) <= tol else None
