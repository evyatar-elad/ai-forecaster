"""Trial of a second radar nowcast (Rainbow.ai) next to our RainViewer nowcast.

Owner-only experiment: nothing users see changes. Every 10 minutes we ask Rainbow
for the two rain gauges we verify against (IMS Tel Aviv coast = 178, Jerusalem
Givat Ram = 22) and log its rain rate for now, +30 and +60 minutes. verify.radar_compare
then scores both nowcasts against what the gauges measured.

Since 4/12 evening also the owner's home (key "home"), every 15 minutes:
3 points x 4 an hour = ~8,700 calls a month, inside the free plan (10,000).
Secret: RAINBOW_API_KEY (header Ocp-Apim-Subscription-Key).
"""
import os
import time

import requests

URLS = ["https://api.rainbow.ai/nowcast/v1/precip-global/{lon}/{lat}",
        "https://api.rainbow.ai/nowcast/v1/precip/{lon}/{lat}"]
STATIONS = ("178", "22", "home")
EVERY_S = 15 * 60


def key():
    return os.environ.get("RAINBOW_API_KEY", "").strip()


def _window(fc, t0, t1):
    """mean rain rate (mm/h) of the 1-minute steps inside [t0, t1)."""
    v = [float(f.get("precipRate") or 0) for f in fc
         if t0 <= f.get("timestampBegin", 0) < t1]
    return round(sum(v) / len(v), 2) if v else None


def point(session, lat, lon, url_i=0):
    r = session.get(URLS[url_i].format(lat=lat, lon=lon),
                    headers={"Ocp-Apim-Subscription-Key": key()}, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"{r.status_code} {r.text[:150]}")
    return r.json().get("forecast") or []


def run(session, stations, state):
    """stations: {id: (lat, lon)}. -> log record {t, pts: {id: [now, +30, +60]}} or None.
    state: dict kept in the bot state (status, errors, which URL works)."""
    if not key():
        state.update(ok=False, error="אין מפתח (RAINBOW_API_KEY)")
        return None
    if time.time() - state.get("t", 0) < EVERY_S - 30 or time.time() < state.get("pause", 0):
        return None
    state["t"] = int(time.time())
    state.setdefault("start", int(time.time()))
    now = int(time.time())
    pts, errs = {}, []
    for sid in STATIONS:
        if sid not in stations:
            continue
        lat, lon = stations[sid]
        try:
            try:
                fc = point(session, lat, lon, state.get("url", 0))
            except RuntimeError as ex:
                if str(ex).startswith("404") and state.get("url", 0) == 0:
                    fc = point(session, lat, lon, 1)
                    state["url"] = 1
                else:
                    raise
        except Exception as ex:
            msg = str(ex)
            errs.append(f"{sid}: {msg}"[:200])
            if msg.startswith("429"):
                state["pause"] = now + 6 * 3600        # quota: stop for a while
            continue
        if not fc:
            errs.append(f"{sid}: empty")
            continue
        pts[sid] = [_window(fc, now + a * 60, now + (a + 10) * 60) for a in (0, 30, 60)]
    state.update(ok=bool(pts), error="; ".join(errs) or None, calls=state.get("calls", 0) + len(STATIONS))
    if pts:
        state["last"] = {"t": now, "pts": pts}
    return {"t": now, "pts": pts} if pts else None
