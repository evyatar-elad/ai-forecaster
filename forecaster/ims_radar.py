"""The Israel Meteorological Service's own radar (Bet Dagan), with their permission.

Files: https://data.israel-meteo-service.org/ims/IMS_RADAR_RAW/ (NTLM login, secrets
IMS_DATA_USER / IMS_DATA_PASS). Every 5 minutes an ODIM HDF5 "PPI" product: rain rate
in mm/h (Marshall-Palmer from the 0.3-degree base scan) on a 940 x 940 grid of ~595 m,
azimuthal equidistant around the radar. No colour decoding, no RainViewer delay.

We take the last 2 hours at 10-minute spacing, so the rest of the radar code (motion,
nowcast, points) works exactly as with RainViewer (radar.process).
"""
import math
import os
import re
import time
from datetime import datetime, timezone

import numpy as np
import requests

from . import radar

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


def _s():
    global _session
    if _session is None:
        from requests_ntlm import HttpNtlmAuth
        _session = requests.Session()
        _session.auth = HttpNtlmAuth(os.environ["IMS_DATA_USER"], os.environ["IMS_DATA_PASS"])
        try:
            _session.verify = _bundle()
        except Exception as ex:
            print("IMS CA bundle failed:", type(ex).__name__)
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


def run(session=None, extra=None):
    grid, times, rates = fetch()
    return radar.process(grid, times, rates, extra, src="ims")
