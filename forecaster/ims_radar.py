"""The Israel Meteorological Service's own radar (Bet Dagan), with their permission.

Files: https://data.israel-meteo-service.org/ims/IMS_RADAR_RAW/ (NTLM login, secrets
IMS_DATA_USER / IMS_DATA_PASS). Every 5 minutes an ODIM HDF5 "PPI" product: rain rate
in mm/h (Marshall-Palmer from the 0.3-degree base scan) on a 940 x 940 grid of ~595 m,
azimuthal equidistant around the radar. No colour decoding, no RainViewer delay.

We take the last 2 hours at 10-minute spacing, so the rest of the radar code (motion,
nowcast, points) works exactly as with RainViewer (radar.process).
"""
import copy
import math
import os
import re
import time
from datetime import datetime, timezone

import numpy as np
import requests

from . import config, radar

BASE = "https://data.israel-meteo-service.org"
LIST = BASE + "/ims/IMS_RADAR_RAW/"
NAME = re.compile(r'(?i)href="(/ims/IMS_RADAR_RAW/iltlv\.(\d{14})\.PPI\.\d+\.h5)"')
R_EARTH = 6371008.8
_session = None
_cache = {}          # file path -> 2D float32 mm/h
_grid = None


def enabled():
    return bool(os.environ.get("IMS_DATA_USER") and os.environ.get("IMS_DATA_PASS"))


# 12/12: the server sends only its own certificate, without the intermediate (RapidSSL TLS RSA CA G1),
# so Python cannot build the chain (browsers fetch it themselves). We add that intermediate, from
# DigiCert, to the trusted bundle. Verification stays on: it must still chain to a DigiCert root.
INTERMEDIATE = "http://cacerts.rapidssl.com/RapidSSLTLSRSACAG1.crt"


def _bundle():
    import certifi, ssl, tempfile
    path = os.path.join(tempfile.gettempdir(), "ims_ca_bundle.pem")
    if not os.path.exists(path):
        der = requests.get(INTERMEDIATE, timeout=30).content
        pem = ssl.DER_cert_to_PEM_cert(der) if not der.startswith(b"-----") else der.decode()
        with open(certifi.where()) as f, open(path, "w") as g:
            g.write(f.read() + "\n" + pem)
    return path


def _new_session():
    from requests_ntlm import HttpNtlmAuth
    s = requests.Session()
    s.auth = HttpNtlmAuth(os.environ["IMS_DATA_USER"], os.environ["IMS_DATA_PASS"])
    try:
        s.verify = _bundle()
    except Exception as ex:
        print("IMS CA bundle failed:", type(ex).__name__)
    return s


def _s():
    global _session
    if _session is None:
        _session = _new_session()
    return _session


class ImsGrid:
    """same interface as radar.Grid (px, km_per_px, w, h) for the radar's own grid."""
    def __init__(self, where):
        self.lat0 = float(re.search(r"lat_0=([-\d.]+)", where["projdef"]).group(1))
        self.lon0 = float(re.search(r"lon_0=([-\d.]+)", where["projdef"]).group(1))
        self.xscale, self.yscale = float(where["xscale"]), float(where["yscale"])
        self.w, self.h = int(where["xsize"]), int(where["ysize"])
        self.km_per_px = self.xscale / 1000
        self.z = None            # not web mercator (the live map overlay comes from RainViewer)
        # close to the radar the clutter filter leaves zero-holes inside rain (seen over
        # Tel Aviv, 9 km from Bet Dagan): read points over ~1.2 km, not one pixel
        self.point_km = 1.2

    def xy(self, lat, lon):
        """azimuthal equidistant (spherical) metres from the radar."""
        p0, p, dl = math.radians(self.lat0), math.radians(lat), math.radians(lon - self.lon0)
        cc = math.sin(p0) * math.sin(p) + math.cos(p0) * math.cos(p) * math.cos(dl)
        c = math.acos(max(-1.0, min(1.0, cc)))
        k = 1.0 if c < 1e-9 else c / math.sin(c)
        x = R_EARTH * k * math.cos(p) * math.sin(dl)
        y = R_EARTH * k * (math.cos(p0) * math.sin(p) - math.sin(p0) * math.cos(p) * math.cos(dl))
        return x, y

    def px(self, lat, lon):
        x, y = self.xy(lat, lon)
        return int(round(self.h / 2 - y / self.yscale)), int(round(self.w / 2 + x / self.xscale))


# Azimuths (degrees from Bet Dagan) where the 0.3-degree beam is blocked, found by adding up
# 120 rainy PPI scans (tools/strip_diag.py, 20/12): these rays are 10-50% as wet as their
# neighbours at every range. 336-345 = towards Hiriya, over central Tel Aviv (core 340-342
# ~10%); 357-1 = over Givatayim/Ramat Gan. IMS (20/12) fills blocked rays the same way:
# max(original, azimuthal interpolation). Re-check once a year: new buildings add blockages.
BLOCKED = [(336, 345), (357, 361), (310, 315), (288, 290), (160, 165), (174, 178), (223, 226), (131, 133)]
FILL_FROM_KM = 3.0
_fill = None


def _fill_index(grid, shape):
    """-> (blocked pixel index, left/right edge pixel index, right weight), built once per grid."""
    h, w = shape
    yy, xx = np.mgrid[0:h, 0:w]
    x = (xx - w / 2) * grid.xscale
    y = (h / 2 - yy) * grid.yscale
    rng = np.hypot(x, y)
    az = (np.degrees(np.arctan2(x, y)) + 360) % 360
    tgt, left, right, wr = [], [], [], []
    for a1, a2 in BLOCKED:
        m = (rng >= FILL_FROM_KM * 1000) & (((az >= a1) & (az <= a2)) | ((az + 360 >= a1) & (az + 360 <= a2)))
        r = rng[m]
        # sample just outside the sector: 1.5 degrees, or 1.5 pixels of arc close to the radar
        off = np.maximum(1.5, np.degrees(1.5 * grid.xscale / r))
        lo, hi = a1 - off, a2 + off
        a = np.where(az[m] < a1, az[m] + 360, az[m])
        def pix(deg):
            t = np.radians(deg)
            px = np.clip(np.round(w / 2 + r * np.sin(t) / grid.xscale).astype(int), 0, w - 1)
            py = np.clip(np.round(h / 2 - r * np.cos(t) / grid.yscale).astype(int), 0, h - 1)
            return py * w + px
        tgt.append(np.flatnonzero(m))
        left.append(pix(lo))
        right.append(pix(hi))
        wr.append((a - lo) / (hi - lo))
    return np.concatenate(tgt), np.concatenate(left), np.concatenate(right), np.concatenate(wr).astype(np.float32)


def fill_blocked(d, grid):
    """blocked rays: max(original, linear interpolation between the clear rays on both sides)."""
    global _fill
    if _fill is None or _fill[0] != d.shape:
        _fill = (d.shape, _fill_index(grid, d.shape))
    t, l, r, wr = _fill[1]
    flat = d.reshape(-1)
    interp = flat[l] * (1 - wr) + flat[r] * wr
    flat[t] = np.maximum(flat[t], interp)
    return d


def _read(path):
    import h5py, io
    global _grid
    raw = _s().get(BASE + path, timeout=60)
    raw.raise_for_status()
    with h5py.File(io.BytesIO(raw.content), "r") as h:
        if _grid is None:
            _grid = ImsGrid({k: (v.decode() if isinstance(v, bytes) else v) for k, v in h["where"].attrs.items()})
        what = h["dataset1/what"].attrs
        d = h["dataset1/data1/data"][()].astype(np.float32)
        nodata, undetect = float(what.get("nodata", 65535)), float(what.get("undetect", 0))
        bad = (d == nodata) | (d == undetect)
        d = d * float(what.get("gain", 1.0)) + float(what.get("offset", 0.0))
        d[bad | ~np.isfinite(d)] = 0.0
        d[d < 0] = 0.0
    d = fill_blocked(d, _grid)
    # ground clutter / noise: drop wet pixels with fewer than 3 wet neighbours (of 8)
    from scipy.ndimage import uniform_filter
    wet = (d >= 0.1).astype(np.float32)
    neigh = uniform_filter(wet, size=3, mode="constant") * 9 - wet
    d[(wet > 0) & (neigh < 3)] = 0.0
    return d


def fetch(frames=13, step=600, tol=200):
    """-> (grid, times, rates): the newest file and then one every ~10 minutes back."""
    page = _s().get(LIST, timeout=60)
    page.raise_for_status()
    files = sorted((datetime.strptime(ts, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc).timestamp(), p)
                   for p, ts in NAME.findall(page.text))
    if not files:
        raise RuntimeError("IMS radar: no PPI files listed")
    newest = files[-1][0]
    if time.time() - newest > 40 * 60:
        raise RuntimeError(f"IMS radar: newest file is {int((time.time() - newest) / 60)} min old")
    picked = []
    for k in range(frames):
        target = newest - k * step
        best = min(files, key=lambda f: abs(f[0] - target))
        if abs(best[0] - target) <= tol and best not in picked:
            picked.append(best)
    picked.sort()
    times, rates = [], []
    for t, p in picked:
        if p not in _cache:
            _cache[p] = _read(p)
        times.append(int(t))
        rates.append(_cache[p])
    for p in [p for p in _cache if p not in {q for _, q in picked}]:
        del _cache[p]                      # keep memory to the frames in use
    if len(rates) < 4:
        raise RuntimeError(f"IMS radar: only {len(rates)} frames")
    return _grid, times, rates


def add_upper(times, rates):
    """20/12: max with the 1.5-degree scan (ims_pvol, background thread) where we have it.
    -> (rates, ok): ok = the 4 newest frames (the ones the motion uses) all have it."""
    from . import ims_pvol
    if _grid is not None:
        ims_pvol.start(_new_session, lambda: (_grid, rates[-1].shape))
    out, have = [], []
    for t, r in zip(times, rates):
        u = ims_pvol.field_for(t)
        have.append(u is not None)
        out.append(np.maximum(r, u) if u is not None else r)   # a copy: the cached PPI stays raw
    return out, all(have[-4:])


CARRY_STEPS = 4         # how many 10-minute steps an older high scan may stand in for a missing one
_base = None            # the last run that had the high scan: raw Jerusalem values + its forecast fields


def carry_upper(r):
    """29/12: about one run in four has no fresh 1.5-degree scan (a ~12 MB file, published late).
    Jerusalem then fell back to RainViewer, which shows nothing there any more: 2 of 33 wet gauge
    readings seen, against 67 of 70 with the scan, and the page flipped wet/dry every few minutes.
    Now such a run continues, for the Jerusalem places only, with what the last run that had the
    scan forecast for these same moments (back-test 28-29/12: 32 of 33), up to 40 minutes old."""
    global _base
    jlm = [k for k in r["locations"] if k in config.LOCATIONS and config.LOCATIONS[k][3] == "jlm"]
    if r.get("upper"):
        _base = {"t": r["time"], "loc": {k: copy.deepcopy(r["locations"][k]) for k in jlm},
                 "rates": r["_rates"][-1], "fcx": r["_fcx"]}
        return
    age = r["time"] - _base["t"] if _base else None
    if age is None or not 0 <= age <= CARRY_STEPS * 600:
        return
    for k in jlm:
        old = _base["loc"].get(k)
        if not old:                              # a new home, added after that run
            continue
        steps = old["past"] + old["future"] + old["ext"]
        loc = r["locations"][k]
        for f in loc["past"] + loc["future"]:
            o = min(steps, key=lambda x: abs(x["t"] - f["t"]))
            if abs(o["t"] - f["t"]) <= 420:
                f["rate"] = max(f["rate"] or 0, o["rate"] or 0)
                f["near"] = max(f["near"] or 0, o["near"] or 0)
        loc["max15"] = max(loc.get("max15") or 0, old.get("max15") or 0)
        loc["nearest_km"], loc["approach"] = old["nearest_km"], old["approach"]
        loc["upper"] = True                      # run.merge_radars: IMS counts here
    r["carried_min"] = round(age / 60)
    # the picture that goes with these numbers (/makam in Jerusalem)
    n = round(age / 600)
    fcx = _base["fcx"]
    r["_jlm"] = {"base": _base["rates"] if n == 0 else fcx[n - 1], "fc": fcx[n:]}


def jlm_picture(r):
    """radar dict for a map around a Jerusalem home, with the carried high scan laid over it."""
    c = r.get("_jlm")
    if not c:
        return r
    return dict(r, _rates=[np.maximum(r["_rates"][-1], c["base"])],
                _fc=[np.maximum(a, b) for a, b in zip(r["_fc"], c["fc"])])


def run(session=None, extra=None):
    grid, times, rates = fetch()
    rates, upper = add_upper(times, rates)
    r = radar.process(grid, times, rates, extra, src="ims", tail=CARRY_STEPS)
    r["upper"] = upper          # Jerusalem can use the IMS radar only when this is True ...
    carry_upper(r)              # ... or when the last high scan still covers these moments
    return r
