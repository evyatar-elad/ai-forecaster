"""IMS (Israel Meteorological Service) station observations - ground truth.
API: https://api.ims.gov.il/v1/envista/ , header "Authorization: ApiToken <token>".
Rain channel = mm in the last 10 minutes."""
import json
import math
import re
import os
import time

import requests

from . import config

BASE = "https://api.ims.gov.il/v1/envista"
MAX_KM = 15
NAMES_HE = {"TEL AVIV COAST": "תל אביב חוף", "BET DAGAN": "בית דגן", "JERUSALEM GIVAT RAM": "ירושלים גבעת רם",
            "JERUSALEM CENTRE": "ירושלים מרכז", "HAKIRYA": "הקריה", "TEL AVIV": "תל אביב"}


def _token():
    """tolerate common paste mistakes: spaces, quotes, an 'ApiToken ' prefix."""
    t = os.environ.get("IMS_TOKEN", "").strip().strip('"').strip("'").strip()
    m = re.search(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", t)
    if m:                                   # IMS tokens are UUIDs: ignore anything around it
        return m.group(0)
    t = re.sub(r"^(authorization:\s*)?(apitoken|bearer)\s+", "", t, flags=re.I)
    return t.strip().strip("\"'").strip()


def token_shape():
    """for diagnosis without revealing the token."""
    t = _token()
    raw = os.environ.get("IMS_TOKEN", "")
    return {"len": len(t), "raw_len": len(raw), "uuid": bool(re.fullmatch(r"[0-9a-fA-F-]{36}", t)),
            "non_ascii_raw": sum(1 for c in raw if ord(c) > 127), "has_space": " " in t}


_SCHEME = ["ApiToken"]


def _get(path, session=None):
    s = session or requests
    last = None
    for scheme in list(_SCHEME) + [x for x in ("ApiToken", "Bearer") if x not in _SCHEME]:
        r = s.get(f"{BASE}/{path}", headers={"Authorization": f"{scheme} {_token()}"}, timeout=40)
        if r.status_code == 200:
            _SCHEME[:] = [scheme]
            return r.json()
        last = r
        if r.status_code != 401:
            break
    raise RuntimeError(f"IMS {path}: {last.status_code} {last.text[:150]}")


def _km(a, b, c, d):
    return math.hypot((a - c) * 111.0, (b - d) * 111.0 * math.cos(math.radians(a)))


def _has(st, name):
    return any((m.get("name") or "").lower() == name.lower() and m.get("active", True) for m in st.get("monitors", []))


def stations(session, cache_path):
    """station list, cached for a week."""
    try:
        c = json.load(open(cache_path))
        if time.time() - c["t"] < 7 * 86400:
            return c["stations"]
    except (OSError, ValueError, KeyError):
        pass
    sts = _get("stations", session)
    keep = []
    for s in sts:
        loc = s.get("location") or {}
        if not s.get("active", True) or loc.get("latitude") is None:
            continue
        keep.append({"id": s["stationId"], "name": s.get("name"), "lat": float(loc["latitude"]),
                     "lon": float(loc["longitude"]), "rain": _has(s, "Rain"), "temp": _has(s, "TD")})
    json.dump({"t": int(time.time()), "stations": keep}, open(cache_path, "w"), ensure_ascii=False)
    return keep


STALE_MIN = 75         # same limit as analysis.fix_with_station
BACKUP_KM = 5          # a stand-in must share the climate: Tel Aviv coast vs inland differ by 5 degrees at night


def age_min(obs, now=None):
    """minutes since the measurement, None when unreadable."""
    from datetime import datetime
    try:
        t = datetime.fromisoformat(obs["time"])
        return ((now or datetime.now(config.TZ)) - t).total_seconds() / 60
    except (TypeError, KeyError, ValueError):
        return None


def fresh(obs, now=None):
    a = age_min(obs or {}, now)
    return a is not None and a <= STALE_MIN


# The two gauges the radars are scored against, under a fixed name in the logs. 23/12: IMS gave
# Givat Ram a new number (22 -> 512), and Jerusalem silently dropped out of the radar scores.
GAUGE_NAMES = {"home": "178", "givat_shaul": "22"}


def gauge_points(smap):
    """station map -> {name in the logs: (lat, lon)}; a stand-in keeps the original's name."""
    out = {name: (smap[k]["lat"], smap[k]["lon"]) for k, name in GAUGE_NAMES.items()
           if (smap.get(k) or {}).get("lat") is not None}
    for v in smap.values():
        if v.get("lat") is not None and (v["lat"], v["lon"]) not in out.values():
            out[str(v.get("primary", v["id"]))] = (v["lat"], v["lon"])
    return out


def backups(sts, primary, lat, lon):
    """other stations near the place (closest first) that measure both rain and temperature."""
    c = [(round(_km(lat, lon, s["lat"], s["lon"]), 1), s) for s in sts
         if s["id"] != primary and s.get("rain") and s.get("temp")]
    return sorted([x for x in c if x[0] <= BACKUP_KM], key=lambda x: x[0])


def with_backup(st, obs, cands, get, now=None):
    """21/12: Givat Ram stopped reporting at 09:10 and Jerusalem silently fell back to the cold
    model (7.8 shown, 11 measured). A silent station -> the next one nearby takes its place
    ("primary" keeps the original id for the logs); a live station with a missing temperature ->
    only temperature, wind and humidity are borrowed. -> (station, obs)"""
    ok = fresh(obs, now)
    if ok and obs.get("temp") is not None:
        return st, obs
    for km, s in cands:
        o = get(s["id"])
        if not fresh(o, now) or o.get("temp") is None:
            continue
        nm = s["name"] or ""
        name = NAMES_HE.get(nm.upper(), nm.title())
        if ok:
            return {**st, "temp_from": name}, {**obs, **{k: o.get(k) for k in ("temp", "wind", "gust", "rh")}}
        return {"id": s["id"], "name": name, "km": km, "lat": s["lat"], "lon": s["lon"],
                "primary": st["id"], "primary_name": st["name"]}, o
    return st, obs


def nearest(sts):
    """location key -> nearest station with a rain gauge (within MAX_KM)."""
    out = {}
    for k, (_n, lat, lon, _r, _e) in config.LOCATIONS.items():
        best = None
        for s in sts:
            if not s["rain"]:
                continue
            d = _km(lat, lon, s["lat"], s["lon"])
            if d <= MAX_KM and (best is None or d < best[1]):
                best = (s, d)
        if best:
            nm = best[0]["name"] or ""
            out[k] = {"id": best[0]["id"], "name": NAMES_HE.get(nm.upper(), nm.title()), "km": round(best[1], 1),
                      "lat": best[0]["lat"], "lon": best[0]["lon"]}
    return out


def latest(session, sid):
    d = _get(f"stations/{sid}/data/latest", session)
    rows = d.get("data") or []
    if not rows:
        return None
    row = rows[-1]
    ch = {c.get("name"): c.get("value") for c in row.get("channels", []) if c.get("valid", True)}
    return {"time": row.get("datetime"), "rain10": ch.get("Rain"), "temp": ch.get("TD"),
            "wind": ch.get("WS"), "gust": ch.get("WSmax"), "rh": ch.get("RH")}


def run(session, cache_path):
    """-> {"ok": bool, "map": {loc: station}, "obs": {loc: latest}, "error": str}"""
    if not _token():
        return {"ok": False, "error": "no IMS_TOKEN", "shape": token_shape()}
    sts = stations(session, cache_path)
    m = nearest(sts)
    obs, cache = {}, {}

    def get(sid):
        if sid not in cache:
            try:
                cache[sid] = latest(session, sid)
            except Exception as ex:
                cache[sid] = None
                print(f"IMS station {sid}: {ex}")
        return cache[sid]
    for k, st in list(m.items()):
        _n, lat, lon, _r, _e = config.LOCATIONS[k]
        m[k], obs[k] = with_backup(st, get(st["id"]), backups(sts, st["id"], lat, lon), get)
    return {"ok": any(v for v in obs.values()), "map": m, "obs": obs, "t": int(time.time()),
            "n_stations": len(sts)}
