"""Radar: fetch the last 2 hours of composite radar (RainViewer tiles), turn
colours back into dBZ -> rain rate, estimate motion (pysteps, Lucas-Kanade)
and extrapolate 2 hours ahead. Output: per location, rain rate now, in the
past 2 hours and every 10 minutes for the next 2 hours.

This is our own nowcast from raw radar echoes, not anyone's forecast.
"""
import csv
import io
import math
import os
import time

import numpy as np
import requests
from PIL import Image

from . import config

API = "https://api.rainviewer.com/public/weather-maps.json"
COLOR_SCHEME = 2  # "Universal Blue"; the free API serves only this scheme
TILE = 512          # 512 px tiles at zoom 7 = ~0.5 km per pixel (real detail, not upscaled)
UA = {"User-Agent": "ai-forecaster/1.0 (personal weather bot)"}


# ---------- colour -> dBZ ----------
def _load_palette():
    path = os.path.join(os.path.dirname(__file__), "radar_colors.csv")
    with open(path, encoding="utf-8") as f:
        rows = list(csv.reader(f))
    col = rows[0].index("Universal Blue")
    cols, dbz = [], []
    for r in rows[1:]:
        h = r[col].lstrip("#")
        rgba = tuple(int(h[i:i + 2], 16) for i in (0, 2, 4, 6))
        if rgba[3] == 0:
            continue
        cols.append(rgba)
        dbz.append(float(r[0]))
    return np.array(cols, dtype=np.float32), np.array(dbz, dtype=np.float32)


_PAL, _PAL_DBZ = _load_palette()


def rgba_to_dbz(img: np.ndarray) -> np.ndarray:
    """img: HxWx4 uint8 -> dBZ (nan where no echo)."""
    h, w, _ = img.shape
    flat = img.reshape(-1, 4).astype(np.float32)
    out = np.full(h * w, np.nan, dtype=np.float32)
    mask = flat[:, 3] > 0
    if mask.any():
        px = flat[mask]
        uniq, inv = np.unique(px, axis=0, return_inverse=True)
        # nearest palette colour (RGB + alpha), per unique colour only
        d = ((uniq[:, None, :] - _PAL[None, :, :]) ** 2).sum(-1)
        out[mask] = _PAL_DBZ[d.argmin(1)][inv.ravel()]
    return out.reshape(h, w)


def dbz_to_rate(dbz):
    """Marshall-Palmer, mm/h. Below 10 dBZ = 0 (noise, clutter)."""
    z = np.power(10.0, np.nan_to_num(dbz, nan=-99) / 10.0)
    r = np.power(z / 200.0, 1 / 1.6)
    return np.where(np.nan_to_num(dbz, nan=-99) >= 10, r, 0.0).astype(np.float32)


# ---------- tile geometry (web mercator) ----------
def _lonlat_to_px(lon, lat, z):
    n = TILE * 2 ** z
    x = (lon + 180) / 360 * n
    y = (1 - math.log(math.tan(math.radians(lat)) + 1 / math.cos(math.radians(lat))) / math.pi) / 2 * n
    return x, y


class Grid:
    def __init__(self, box=config.RADAR_BOX, z=config.RADAR_ZOOM):
        self.z = z
        x0, y0 = _lonlat_to_px(box["lon_min"], box["lat_max"], z)
        x1, y1 = _lonlat_to_px(box["lon_max"], box["lat_min"], z)
        self.tx0, self.ty0 = int(x0 // TILE), int(y0 // TILE)
        self.tx1, self.ty1 = int(x1 // TILE), int(y1 // TILE)
        self.ox, self.oy = self.tx0 * TILE, self.ty0 * TILE
        self.w = (self.tx1 - self.tx0 + 1) * TILE
        self.h = (self.ty1 - self.ty0 + 1) * TILE
        lat_c = (box["lat_min"] + box["lat_max"]) / 2
        self.km_per_px = 40075.0 * math.cos(math.radians(lat_c)) / (TILE * 2 ** z)

    def px(self, lat, lon):
        x, y = _lonlat_to_px(lon, lat, self.z)
        return int(round(y - self.oy)), int(round(x - self.ox))


def fetch_frames(grid: Grid, session=None):
    """-> list of (unix time, dBZ array), oldest first."""
    s = session or requests.Session()
    meta = s.get(API, headers=UA, timeout=30).json()
    host = meta["host"]
    frames = []
    for fr in meta["radar"]["past"]:
        mosaic = np.zeros((grid.h, grid.w, 4), dtype=np.uint8)
        for ty in range(grid.ty0, grid.ty1 + 1):
            for tx in range(grid.tx0, grid.tx1 + 1):
                url = f"{host}{fr['path']}/{TILE}/{grid.z}/{tx}/{ty}/{COLOR_SCHEME}/0_0.png"
                for attempt in range(3):
                    try:
                        r = s.get(url, headers=UA, timeout=30)
                        r.raise_for_status()
                        break
                    except requests.RequestException:
                        if attempt == 2:
                            raise
                        time.sleep(2)
                im = np.asarray(Image.open(io.BytesIO(r.content)).convert("RGBA"))
                y, x = (ty - grid.ty0) * TILE, (tx - grid.tx0) * TILE
                mosaic[y:y + TILE, x:x + TILE] = im
        frames.append((fr["time"], rgba_to_dbz(mosaic)))
    return frames


# ---------- nowcast ----------
MAX_KMH = 130          # faster than any rain here: a motion vector above it is an artefact


RAINY_KM, RAINY_KM2 = 40, 100


def rain_around(rates, box, blob, km_per_px):
    """28/12: is it really raining around this blob? Ground echoes were only ever a problem on quiet
    nights; on a day of showers, cells that follow each other over the same spot looked "standing",
    and the forecast froze them there for two hours. Real rain = RAINY_KM2 of other wet area within
    RAINY_KM in at least 3 of the last 4 frames (one broken frame proves nothing)."""
    from scipy import ndimage
    pad = int(round(RAINY_KM / km_per_px))
    win = tuple(slice(max(0, x.start - pad), x.stop + pad) for x in box)
    other = ~ndimage.binary_dilation(blob[win], iterations=max(1, int(round(3 / km_per_px))))
    n = sum(((r[win] > 0.2) & other).sum() * km_per_px ** 2 >= RAINY_KM2 for r in rates[-4:])
    return n >= 3


def split_standing(rates, km_per_px):
    """22/12: which small blobs of the newest frame did not move? Compare a blob (under STATIC_KM2)
    with the rain within 4 km of it in each of the 3 frames before. Standing = present in at least 2
    of them, and in the OLDEST one it still covers half of the smaller of the two (so an echo that
    grows or shrinks in place counts, and a slow real shower, which slides off its old place,
    does not). -> mask of its pixels. It stays on the map where it is, but it is never carried
    anywhere, and it does not take part in the motion estimate."""
    from scipy import ndimage
    last = rates[-1] > 0.2
    mask = np.zeros(last.shape, bool)
    if len(rates) < 4 or not last.any():
        return mask
    lab, n = ndimage.label(ndimage.binary_dilation(last, iterations=1))
    lab[~last] = 0
    size = np.bincount(lab.ravel(), minlength=n + 1)
    pad = int(round(4 / km_per_px))
    for i, sl in enumerate(ndimage.find_objects(lab), 1):
        if sl is None or size[i] * km_per_px ** 2 >= STATIC_KM2:
            continue
        win = tuple(slice(max(0, x.start - pad), x.stop + pad) for x in sl)
        me = lab[win] == i
        cover = []                                  # oldest first
        for r in rates[-4:-1]:
            prev = r[win] > 0.2
            if prev.sum() >= 3:
                both = (ndimage.binary_dilation(prev, iterations=1) & me).sum()
                cover.append(both / min(me.sum(), prev.sum()))
        if len(cover) >= 2 and cover[0] >= 0.5 and not rain_around(rates, sl, lab == i, km_per_px):
            mask[win] |= me
    return mask


def nowcast(rates: list, steps=config.NOWCAST_STEPS, km_per_px=0.5):
    """rates: list of 2D mm/h arrays (10-min apart, oldest first).
    -> (motion field 2xHxW px/step, forecast array steps x H x W, the standing blobs' mask)."""
    from scipy import ndimage
    still = split_standing(rates, km_per_px)
    stay = np.where(still, rates[-1], 0.0)
    if still.any():
        hole = ndimage.binary_dilation(still, iterations=3)
        rates = [np.where(hole, 0.0, r) for r in rates[-4:]]
    uv, fc = _advect(rates, steps, MAX_KMH / 6 / km_per_px)
    return uv, np.maximum(fc, stay), still


def _advect(rates, steps, max_px):
    from pysteps import motion
    from pysteps.extrapolation import semilagrangian
    from pysteps.utils import transformation

    stack = np.stack(rates[-4:]).astype(np.float64)
    if np.count_nonzero(stack[-1] > 0.2) < 20:   # nothing to move
        return np.zeros((2,) + stack.shape[1:]), np.zeros((steps,) + stack.shape[1:])
    db, _ = transformation.dB_transform(stack, threshold=0.1, zerovalue=-15.0)
    db[~np.isfinite(db)] = -15.0
    uv = motion.get_method("LK")(db)
    sp = np.hypot(uv[0], uv[1])
    uv = uv * np.minimum(1.0, max_px / np.maximum(sp, 1e-6))
    fc = semilagrangian.extrapolate(stack[-1], uv, steps)
    fc = np.nan_to_num(fc, nan=0.0)
    fc[fc < 0] = 0
    return uv, fc


def _disk(field, r, c, rad_px):
    h, w = field.shape
    r0, r1 = max(0, r - rad_px), min(h, r + rad_px + 1)
    c0, c1 = max(0, c - rad_px), min(w, c + rad_px + 1)
    yy, xx = np.ogrid[r0:r1, c0:c1]
    m = (yy - r) ** 2 + (xx - c) ** 2 <= rad_px ** 2
    return field[r0:r1, c0:c1][m]


def point_series(grid: Grid, field_list, lat, lon, rad_km=config.NOWCAST_RADIUS_KM):
    """For each field: (rate at the point, max within the radius)."""
    r, c = grid.px(lat, lon)
    rad = max(1, int(round(rad_km / grid.km_per_px)))
    out = []
    for f in field_list:
        if not (0 <= r < f.shape[0] and 0 <= c < f.shape[1]):
            out.append((None, None))
            continue
        d = _disk(f, r, c, rad)
        pk = getattr(grid, "point_km", 0)
        if pk:
            # radar with clutter holes (IMS close to the radar): a single pixel can be a hole
            # inside rain, so the point = 75th percentile of the pixels within pk km
            v = float(np.percentile(_disk(f, r, c, max(1, int(round(pk / grid.km_per_px)))), 75))
        else:
            v = float(f[r, c])
        out.append((round(v, 2), round(float(d.max()), 2)))
    return out


def nearest_rain_km(grid: Grid, field, lat, lon, thr=0.5):
    r, c = grid.px(lat, lon)
    ys, xs = np.nonzero(field >= thr)
    if len(ys) == 0:
        return None
    d = np.hypot(ys - r, xs - c).min() * grid.km_per_px
    return round(float(d), 1)


def approach(grid: Grid, field, lat, lon, u, v, t0, thr=0.5, lane_km=5):
    """rain upwind of the point, moving towards it: when could it arrive?
    Straight-line motion (u, v px per 10 min). A wet pixel 'hits' if the point lies
    downstream of it within lane_km of its track. -> {"a", "b"} unix times (a range:
    cells speed up, slow down and turn) or None."""
    sp = math.hypot(u, v)
    if sp < 0.05:
        return None
    r, c = grid.px(lat, lon)
    ys, xs = np.nonzero(field >= thr)
    if len(ys) == 0:
        return None
    mx, my = u / sp, v / sp
    px, py = xs - c, ys - r                       # point -> pixel
    along = -(px * mx + py * my)                  # > 0: pixel is upwind
    cross = np.abs(px * my - py * mx) * grid.km_per_px
    ok = (along > 0) & (cross <= lane_km)
    if not ok.any():
        return None
    steps = float(along[ok].min()) / sp           # 10-minute steps until the first wet pixel arrives
    if steps > 18:                                # more than 3 hours away: not "on the way"
        return None
    eta = steps * 600
    return {"a": int(t0 + eta * 0.7), "b": int(t0 + eta * 1.4 + 600)}


def run(session=None, extra=None):
    """Full RainViewer radar step. -> dict ready for JSON."""
    grid = Grid()
    frames = fetch_frames(grid, session)
    times = [t for t, _ in frames]
    rates = [dbz_to_rate(d) for _, d in frames]
    return process(grid, times, rates, extra, src="rv")


STATIC_KM2 = 80        # a blob smaller than this that has not moved for an hour = ground echo (21/12: grew to ~47)


def drop_static(grid, rates, frames=6, min_wet=5):
    """21/12: on a clear night a small echo appeared west of Jerusalem at dusk and sat on the
    same pixels for 1.5 hours (beam bending to the hills under the night inversion). The
    motion field then sent it "towards" Jerusalem: "rain on the way, 21:30-23:50" on a dry
    night. Small blobs wet at the same pixels in min_wet of the last `frames` frames are
    removed from every frame (copies). A real shower moves; widespread rain is bigger."""
    if len(rates) < frames:
        return rates
    from scipy import ndimage
    wet = sum((r > 0.2).astype(np.int16) for r in rates[-frames:]) >= min_wet
    if not wet.any():
        return rates
    lab, n = ndimage.label(wet)
    if not n:
        return rates
    size_km2 = ndimage.sum(np.ones_like(lab), lab, index=np.arange(1, n + 1)) * grid.km_per_px ** 2
    small = np.flatnonzero(size_km2 < STATIC_KM2) + 1
    box = ndimage.find_objects(lab)
    small = [i for i in small if not rain_around(rates, box[i - 1], lab == i, grid.km_per_px)]
    if not len(small):
        return rates
    mask = ndimage.binary_dilation(np.isin(lab, small), iterations=2)
    out = []
    for r in rates:
        r = r.copy()
        r[mask] = 0.0
        out.append(r)
    return out


GLITCH_KM = 25         # rain does not cross more than this in 10 minutes (150 km/h)


def drop_glitches(grid, rates):
    """22/12: RainViewer published two broken frames (thousands of wet pixels out of nowhere, gone
    in the next frame); the motion field made of them sent a ground echo from the Jerusalem hills to
    Tel Aviv: "light rain starts at 20:05" on a dry evening. Rain in a frame with no rain within
    GLITCH_KM in BOTH neighbouring frames is removed. The newest frame has only one neighbour, so
    it is never touched: new rain is never hidden."""
    from scipy import ndimage
    wet = [r > 0.2 for r in rates]
    out = list(rates)
    for i in range(1, len(rates) - 1):
        if not wet[i].any():
            continue
        around = wet[i - 1] | wet[i + 1]
        if not around.any():
            out[i] = np.zeros_like(rates[i])
            continue
        lab, n = ndimage.label(wet[i])
        far = ndimage.distance_transform_edt(~around) * grid.km_per_px
        near = ndimage.minimum(far, lab, np.arange(1, n + 1))
        bad = np.flatnonzero(near > GLITCH_KM) + 1
        if len(bad):
            out[i] = np.where(np.isin(lab, bad), 0.0, rates[i]).astype(rates[i].dtype)
    return out


def process(grid, times, rates, extra=None, src="rv", tail=0):
    """tail = nowcast steps beyond the normal 2 hours, kept apart ("ext", "_fcx": ims_radar.carry_upper).
    shared by RainViewer and the IMS radar: frames (10 min apart, mm/h) -> motion,
    nowcast and what each place / rain gauge sees."""
    rates = drop_static(grid, drop_glitches(grid, rates))
    uv, fcx, still = nowcast(rates, config.NOWCAST_STEPS + tail, km_per_px=grid.km_per_px)
    fcx = fcx.astype(np.float32)
    fc = fcx[:config.NOWCAST_STEPS]
    step_s = 600
    # motion: px per 10 min -> km/h, direction it comes FROM (meteorological)
    moving = np.where(still, 0.0, rates[-1])       # standing echoes are not "on the way" anywhere
    active = moving > 0.2
    if active.sum() > 20:
        u = float(np.median(uv[0][active]))
        v = float(np.median(uv[1][active]))
    else:
        u = v = 0.0
    speed = math.hypot(u, v) * grid.km_per_px * 6
    # image y grows southwards: moving east = +u, moving north = -v
    to_deg = (math.degrees(math.atan2(u, -v)) + 360) % 360
    from_deg = (to_deg + 180) % 360

    locs = {}
    for key, (name, lat, lon, region, _) in config.LOCATIONS.items():
        past = point_series(grid, rates, lat, lon)
        fut = point_series(grid, list(fcx), lat, lon)
        steps = [{"t": times[-1] + (i + 1) * step_s, "rate": p[0], "near": p[1]} for i, p in enumerate(fut)]
        locs[key] = {
            "past": [{"t": t, "rate": p[0], "near": p[1]} for t, p in zip(times, past)],
            "future": steps[:config.NOWCAST_STEPS],
            **({"ext": steps[config.NOWCAST_STEPS:]} if tail else {}),
            "nearest_km": nearest_rain_km(grid, rates[-1], lat, lon),
            "approach": approach(grid, moving, lat, lon, u, v, times[-1]),
            # strongest rain within 15 km now: convective cells can grow, so be humble
            "max15": point_series(grid, [rates[-1]], lat, lon, rad_km=15)[0][1],
        }
    # radar right above the rain gauges, to learn how much the radar under/over-estimates
    gauges, gauges_fc = {}, {}
    for name, (glat, glon) in (extra or {}).items():
        pt = point_series(grid, [rates[-1]], glat, glon, rad_km=1)[0]
        gauges[name] = pt[0]
        # our own extrapolation above the gauge, +30 and +60 min (to compare nowcasts)
        f = point_series(grid, [fc[2], fc[5]], glat, glon, rad_km=1)
        gauges_fc[name] = [f[0][0], f[1][0]]
    wet = rates[-1] > 0.2
    return {"src": src, "gauges": gauges, "gauges_fc": gauges_fc,
        "time": times[-1],
        "frames": len(rates),
        "motion": {"speed_kmh": round(speed), "from_deg": round(from_deg)},
        "area_wet_km2": round(float(wet.sum() * grid.km_per_px ** 2)),
        "max_rate": round(float(rates[-1].max()), 1),
        "locations": locs,
        "_rates": rates, "_fc": fc, "_fcx": fcx, "_grid": grid,   # in-memory only (not saved)
    }
