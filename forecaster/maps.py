"""Synoptic maps (our own, drawn from raw ECMWF fields) and a radar picture.
Both go to the web page and to the AI forecaster as images."""
import json
import os
from datetime import datetime, timedelta

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from . import config  # noqa: E402
from .models import FC, _get  # noqa: E402

LATS = np.arange(25.0, 45.01, 2.0)
LONS = np.arange(14.0, 46.01, 2.0)
_COAST = json.load(open(os.path.join(os.path.dirname(__file__), "coast.json")))


def fetch_grid(session=None):
    la, lo = np.meshgrid(LATS, LONS, indexing="ij")
    data = _get(FC, {
        "latitude": ",".join(f"{x:.1f}" for x in la.ravel()),
        "longitude": ",".join(f"{x:.1f}" for x in lo.ravel()),
        "hourly": "pressure_msl,geopotential_height_500hPa,temperature_850hPa,precipitation",
        "models": "ecmwf_ifs025", "forecast_days": 3, "timezone": "Asia/Jerusalem",
    }, session)
    times = data[0]["hourly"]["time"]
    shape = (len(LATS), len(LONS))
    fields = {}
    for v in ("pressure_msl", "geopotential_height_500hPa", "temperature_850hPa", "precipitation"):
        arr = np.array([[np.nan if x is None else x for x in d["hourly"][v]] for d in data], dtype=float)
        fields[v] = arr.T.reshape((len(times),) + shape)
    return times, fields


def _coast(ax, color="#555", lw=0.7, transform=None):
    for seg in _COAST:
        xy = np.array(seg)
        if transform:
            xy = np.array([transform(lat, lon) for lon, lat in seg])
            ax.plot(xy[:, 1], xy[:, 0], color=color, lw=lw)
        else:
            ax.plot(xy[:, 0], xy[:, 1], color=color, lw=lw)


def synoptic_png(path, session=None, now=None):
    """4 panels: now, +12h, +24h, +36h. MSLP (black), 500 hPa height (blue
    dashed), 850 hPa temperature (colour). Returns a short text description."""
    times, f = fetch_grid(session)
    now = now or datetime.now(config.TZ)
    base = now.replace(minute=0, second=0, microsecond=0, tzinfo=None)
    idx = []
    for h in (0, 12, 24, 36):
        t = (base + timedelta(hours=h)).strftime("%Y-%m-%dT%H:00")
        if t in times:
            idx.append((h, times.index(t)))
    fig, axes = plt.subplots(2, 2, figsize=(12, 9), constrained_layout=True)
    lo, la = np.meshgrid(LONS, LATS)
    for ax, (h, i) in zip(axes.ravel(), idx):
        t850 = f["temperature_850hPa"][i]
        cf = ax.contourf(lo, la, t850, levels=np.arange(-16, 29, 2), cmap="RdYlBu_r", alpha=0.75)
        cs = ax.contour(lo, la, f["pressure_msl"][i], levels=np.arange(980, 1040, 3), colors="k", linewidths=0.9)
        ax.clabel(cs, fmt="%d", fontsize=7)
        cz = ax.contour(lo, la, f["geopotential_height_500hPa"][i] / 10, levels=np.arange(520, 600, 4),
                        colors="#1040c0", linewidths=1.2, linestyles="--")
        ax.clabel(cz, fmt="%d", fontsize=7)
        _coast(ax)
        ax.plot([34.78, 35.2], [32.08, 31.78], "m*", ms=10)
        ax.set_xlim(LONS[0], LONS[-1]); ax.set_ylim(LATS[0], LATS[-1])
        ax.set_title(f"+{h}h  {times[i].replace('T', ' ')} (Israel time)", fontsize=10)
    fig.colorbar(cf, ax=axes, shrink=0.6, label="T850 °C")
    fig.suptitle("ECMWF: MSLP hPa (black), 500 hPa height dam (blue dashed), T850 (colour)")
    fig.savefig(path, dpi=70)
    plt.close(fig)

    # text summary: lowest pressure / trough position within the panels
    lines = []
    for h, i in idx:
        p = f["pressure_msl"][i]
        z = f["geopotential_height_500hPa"][i]
        k = np.nanargmin(p); kz = np.nanargmin(z)
        pi, pj = np.unravel_index(k, p.shape); zi, zj = np.unravel_index(kz, z.shape)
        lines.append(f"+{h}h: min MSLP {p[pi, pj]:.0f} hPa at {LATS[pi]:.0f}N {LONS[pj]:.0f}E; "
                     f"min 500hPa height {z[zi, zj]/10:.0f} dam at {LATS[zi]:.0f}N {LONS[zj]:.0f}E")
    return "\n".join(lines)


def radar_png(path, radar):
    """Radar now and nowcast +30 / +60 / +120 with locations and coast."""
    g = radar["_grid"]
    rates = radar["_rates"]
    fc = radar["_fc"]
    panels = [("now", rates[-1]), ("+30 min", fc[2]), ("+60 min", fc[5]), ("+120 min", fc[11])]
    fig, axes = plt.subplots(2, 2, figsize=(9, 9), constrained_layout=True)
    levels = [0.2, 0.7, 2.5, 8, 25, 200]
    colors = ["#a6dcff", "#3fa0ff", "#0050d0", "#ffb000", "#e00000"]
    for ax, (title, fld) in zip(axes.ravel(), panels):
        ax.contourf(fld, levels=levels, colors=colors)
        _coast(ax, transform=g.px)
        for k, (n, la, lo, _, _) in config.LOCATIONS.items():
            y, x = g.px(la, lo)
            ax.plot(x, y, "k^", ms=5)
        ax.set_xlim(0, g.w); ax.set_ylim(g.h, 0)
        ax.set_xticks([]); ax.set_yticks([])
        ax.set_title(title)
    fig.savefig(path, dpi=70)
    plt.close(fig)


def _px_to_lonlat(x, y, z):
    import math
    from .radar import TILE
    n = TILE * 2 ** z
    lon = x / n * 360 - 180
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
    return lon, lat


NOWCAST_COLORS = [  # (mm/h from, RGBA) - the same colours as the live radar (RainViewer "Universal Blue")
    (0.2, (108, 209, 235, 230)), (0.7, (0, 145, 202, 235)), (2.5, (0, 98, 149, 240)),
    (8.0, (255, 210, 0, 245)), (15.0, (255, 139, 0, 245)), (25.0, (205, 13, 0, 250)), (80.0, (255, 108, 255, 250)),
]


def nowcast_frames(radar_data, outdir):
    """Our 2-hour nowcast as transparent PNG overlays for the live map.
    -> {"bounds": [[s, w], [n, e]], "frames": [{"t", "src"}]}"""
    from PIL import Image
    os.makedirs(outdir, exist_ok=True)
    g = radar_data["_grid"]
    w, n = _px_to_lonlat(g.ox, g.oy, g.z)
    e, s = _px_to_lonlat(g.ox + g.w, g.oy + g.h, g.z)
    frames = []
    for i, fld in enumerate(radar_data["_fc"]):
        rgba = np.zeros(fld.shape + (4,), dtype=np.uint8)
        for thr, col in NOWCAST_COLORS:
            rgba[fld >= thr] = col
        name = f"nc{i:02d}.png"
        Image.fromarray(rgba, "RGBA").save(os.path.join(outdir, name), optimize=True)
        frames.append({"t": int(radar_data["time"] + (i + 1) * 600), "src": f"nowcast/{name}"})
    meta = {"bounds": [[s, w], [n, e]], "frames": frames}
    with open(os.path.join(outdir, "index.json"), "w") as f:
        json.dump(meta, f)
    return meta


def home_radar_png(path, radar_data, lat, lon, km=30):
    """For Telegram /makam: the radar around one home - now, +30 and +60 minutes -
    in the live-map colours, with the coast and a marker on the home."""
    from datetime import datetime as _dt
    g = radar_data["_grid"]
    r0, c0 = g.px(lat, lon)
    half = int(km / g.km_per_px)
    y0, y1 = max(0, int(r0) - half), min(g.h, int(r0) + half)
    x0, x1 = max(0, int(c0) - half), min(g.w, int(c0) + half)
    t0 = radar_data["time"]
    panels = [(t0, radar_data["_rates"][-1]), (t0 + 1800, radar_data["_fc"][2]), (t0 + 3600, radar_data["_fc"][5])]
    fig, axes = plt.subplots(1, 3, figsize=(10.5, 3.9), constrained_layout=True)
    for i, (ax, (t, fld)) in enumerate(zip(axes[::-1], panels)):   # Hebrew reading order: now on the right
        sub = fld[y0:y1, x0:x1]
        rgba = np.zeros(sub.shape + (4,), dtype=float)
        rgba[...] = (0.96, 0.97, 0.99, 1)
        for thr, col in NOWCAST_COLORS:
            rgba[sub >= thr] = [v / 255 for v in col]
        ax.imshow(rgba, extent=(x0, x1, y1, y0), interpolation="nearest")
        _coast(ax, color="#444", lw=0.9, transform=g.px)
        ax.plot(c0, r0, marker="o", ms=11, mfc="none", mec="#e00000", mew=2.5)
        ax.plot(c0, r0, marker="o", ms=3, color="#e00000")
        ax.set_xlim(x0, x1); ax.set_ylim(y1, y0)
        ax.set_xticks([]); ax.set_yticks([])
        hm = _dt.fromtimestamp(t, config.TZ).strftime("%H:%M")
        word = ["מכ\"ם עכשיו", "בעוד חצי שעה", "בעוד שעה"][i]
        ax.set_title(f"{word}  {hm}", fontsize=12)    # this matplotlib lays out Hebrew right to left itself
    fig.savefig(path, dpi=110)
    plt.close(fig)
    return path
