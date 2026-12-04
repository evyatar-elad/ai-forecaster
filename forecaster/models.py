"""Numerical model data (raw model output via Open-Meteo, no one's forecast text):
- deterministic: several global/regional models side by side, hourly
- ensembles: ECMWF ENS (51), GEFS (31), ICON-EPS (40) -> real probabilities
- local diagnostics: 850/500 hPa temperature, 500 hPa height, CAPE, sea
  surface temperature (sea-air contrast drives coastal winter showers)
"""
import statistics
import time

import requests

from . import config

FC = "https://api.open-meteo.com/v1/forecast"
ENS = "https://ensemble-api.open-meteo.com/v1/ensemble"
MARINE = "https://marine-api.open-meteo.com/v1/marine"
UA = {"User-Agent": "ai-forecaster/1.0 (personal weather bot)"}

SFC_VARS = ["precipitation", "showers", "temperature_2m", "apparent_temperature",
            "relative_humidity_2m", "wind_speed_10m", "wind_gusts_10m",
            "wind_direction_10m", "cloud_cover", "weather_code", "cape"]
UPPER_VARS = ["temperature_850hPa", "temperature_500hPa", "geopotential_height_500hPa",
              "pressure_msl", "wind_speed_850hPa", "wind_direction_850hPa",
              "wind_speed_500hPa", "wind_direction_500hPa", "freezing_level_height"]


def _get(url, params, session, tries=3):
    s = session or requests
    r = None
    for i in range(tries):
        try:
            r = s.get(url, params=params, headers=UA, timeout=90)
        except requests.RequestException as e:
            print(f"retry {url}: {e}")
            time.sleep(5 * (i + 1))
            continue
        if r.status_code == 200:
            return r.json()
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(5 * (i + 1))
            continue
        raise RuntimeError(f"{url} {r.status_code}: {r.text[:200]}")
    raise RuntimeError(f"{url}: failed after {tries} tries"
                       + (f" ({r.status_code} {r.text[:200]})" if r is not None else ""))


def _coords():
    # only the fixed points: the models see ~10 km anyway, so homes borrow the nearest
    # fixed point (alias_homes) and the cost does not grow with the number of users
    keys = list(config.BASE_KEYS)
    lats = ",".join(str(config.LOCATIONS[k][1]) for k in keys)
    lons = ",".join(str(config.LOCATIONS[k][2]) for k in keys)
    elev = ",".join(str(config.LOCATIONS[k][4]) for k in keys)
    return keys, lats, lons, elev


def fetch_deterministic(session=None):
    keys, lats, lons, elev = _coords()
    data = _get(FC, {
        "latitude": lats, "longitude": lons, "elevation": elev,
        "hourly": ",".join(SFC_VARS),
        "models": ",".join(config.DET_MODELS),
        "forecast_days": config.FORECAST_DAYS, "past_days": 1,
        "timezone": "Asia/Jerusalem",
    }, session)
    if isinstance(data, dict):
        data = [data]
    out = {}
    for k, d in zip(keys, data):
        h = d["hourly"]
        per = {}
        for m in config.DET_MODELS:
            per[m] = {v: h.get(f"{v}_{m}") for v in SFC_VARS}
        out[k] = {"time": h["time"], "models": per}
    return out


def _coords_base():
    keys = list(config.BASE_KEYS)
    return (keys, ",".join(str(config.LOCATIONS[k][1]) for k in keys),
            ",".join(str(config.LOCATIONS[k][2]) for k in keys),
            ",".join(str(config.LOCATIONS[k][4]) for k in keys))


def fetch_ensemble(session=None):
    # ensembles are heavy: only the fixed points; friends use their region's ensemble
    keys, lats, lons, elev = _coords_base()
    out = {k: {} for k in keys}
    for m in config.ENS_MODELS:
        try:
            data = _get(ENS, {
                "latitude": lats, "longitude": lons, "elevation": elev,
                "hourly": "precipitation,temperature_2m",
                "models": m, "forecast_days": config.FORECAST_DAYS,
                "timezone": "Asia/Jerusalem",
            }, session)
        except Exception as e:                      # one ensemble missing is OK
            print(f"ensemble {m} failed: {e}")
            continue
        if isinstance(data, dict):
            data = [data]
        for k, d in zip(keys, data):
            h = d["hourly"]
            mem = [v for n, v in h.items() if n.startswith("precipitation")]
            out[k][m] = {"time": h["time"], "members": mem}
    return out


def fetch_upper(session=None):
    """Upper-air diagnostics over Tel Aviv and Jerusalem (ECMWF)."""
    data = _get(FC, {
        "latitude": "32.08,31.78", "longitude": "34.78,35.2",
        "hourly": ",".join(UPPER_VARS), "models": "ecmwf_ifs025",
        "forecast_days": config.FORECAST_DAYS, "timezone": "Asia/Jerusalem",
    }, session)
    try:
        sst = _get(MARINE, {"latitude": 32.1, "longitude": 34.6,
                            "hourly": "sea_surface_temperature",
                            "forecast_days": config.FORECAST_DAYS,
                            "timezone": "Asia/Jerusalem"}, session)["hourly"]
    except Exception as e:                      # nice to have, not critical
        print(f"SST failed: {e}")
        sst = {"time": [], "sea_surface_temperature": []}
    return {"dan": data[0]["hourly"], "jlm": data[1]["hourly"], "sst": sst}


# ---------- derived ----------
def _hour_probs(ens_k, t_index_map):
    """pooled member probabilities per hour (each model weighted equally)."""
    res = {}
    for m, e in ens_k.items():
        for i, t in enumerate(e["time"]):
            vals = [mem[i] for mem in e["members"] if mem and mem[i] is not None]
            if not vals:
                continue
            p = res.setdefault(t, {"p02": [], "p1": [], "p4": [], "mean": []})
            n = len(vals)
            p["p02"].append(sum(v >= 0.2 for v in vals) / n)
            p["p1"].append(sum(v >= 1.0 for v in vals) / n)
            p["p4"].append(sum(v >= 4.0 for v in vals) / n)
            p["mean"].append(sum(vals) / n)
    return {t: {k: round(sum(v) / len(v), 2) for k, v in p.items()} for t, p in res.items()}


def summarize(det, ens):
    """Per location, per hour: model spread + ensemble probabilities."""
    out = {}
    for k, d in det.items():
        rep = config.REGION_REP[config.LOCATIONS[k][3]] if k in config.LOCATIONS else "home"
        probs = _hour_probs(ens.get(k) or ens.get(rep, {}), None)
        hours = []
        for i, t in enumerate(d["time"]):
            row = {"t": t, "precip": {}, "n_wet": 0, "n": 0}
            temps, feels, wind, gust, cloud, rh = [], [], [], [], [], []
            for m, v in d["models"].items():
                p = (v["precipitation"] or [None] * (i + 1))[i]
                if p is not None:
                    row["precip"][config.DET_MODELS[m]] = round(p, 1)
                    row["n"] += 1
                    row["n_wet"] += p >= 0.2
                for arr, name in ((temps, "temperature_2m"), (feels, "apparent_temperature"),
                                  (wind, "wind_speed_10m"), (gust, "wind_gusts_10m"),
                                  (cloud, "cloud_cover"), (rh, "relative_humidity_2m")):
                    x = (v.get(name) or [None] * (i + 1))[i]
                    if x is not None:
                        arr.append(x)
            med = lambda a: round(statistics.median(a), 1) if a else None
            row.update({
                "precip_med": med(list(row["precip"].values())),
                "precip_max": max(row["precip"].values()) if row["precip"] else None,
                "temp": med(temps), "feels": med(feels), "wind": med(wind),
                "gust": med(gust), "cloud": med(cloud), "rh": med(rh),
                "ens": probs.get(t),
            })
            hours.append(row)
        out[k] = hours
    return out


def nearest_base(k):
    _n, lat, lon, reg, _e = config.LOCATIONS[k]
    cands = [b for b in config.BASE_KEYS if config.LOCATIONS[b][3] == reg] or list(config.BASE_KEYS)
    return min(cands, key=lambda b: (config.LOCATIONS[b][1] - lat) ** 2
               + ((config.LOCATIONS[b][2] - lon) * 0.85) ** 2)


def alias_homes(m):
    """give every home the model data of the nearest fixed point (same region)."""
    if not m or not m.get("hours"):
        return m
    h = m["hours"]
    for k in list(h):
        if k not in config.BASE_KEYS:
            del h[k]
    for k in config.LOCATIONS:
        if k not in config.BASE_KEYS:
            b = nearest_base(k)
            if b in h:
                h[k] = h[b]
    return m


def run(session=None):
    det = fetch_deterministic(session)
    ens = fetch_ensemble(session)
    try:
        upper = fetch_upper(session)
    except Exception as e:
        print(f"upper air failed: {e}")
        upper = None
    return {"fetched": int(time.time()), "hours": summarize(det, ens), "upper": upper,
            "ens_models": sorted({m for k in ens for m in ens[k]})}


# ---------- 10-day outlook (Tel Aviv / home) ----------
DAILY_VARS = ["temperature_2m_max", "temperature_2m_min", "apparent_temperature_max",
              "apparent_temperature_min", "precipitation_sum", "wind_speed_10m_max",
              "wind_gusts_10m_max", "weather_code", "cloud_cover_mean", "sunshine_duration"]
OUTLOOK_MODELS = ["ecmwf_ifs025", "gfs_seamless", "icon_seamless"]


OUTLOOK_POINTS = {"dan": "home", "jlm": "katamon"}


def fetch_outlooks(session=None, days=10):
    """{region: daily table} - Jerusalem is much colder than Tel Aviv, so each gets its own."""
    return {reg: fetch_outlook(session, days, key) for reg, key in OUTLOOK_POINTS.items()}


def fetch_outlook(session=None, days=10, key="home"):
    """Daily table for one point: model medians + ensemble chance of a wet day."""
    _n, lat, lon, _reg, elev = config.LOCATIONS[key]
    det = _get(FC, {"latitude": lat, "longitude": lon, "elevation": elev,
                    "daily": ",".join(DAILY_VARS), "models": ",".join(OUTLOOK_MODELS),
                    "forecast_days": days, "timezone": "Asia/Jerusalem"}, session)
    d = det["daily"]
    out = []
    for i, day in enumerate(d["time"]):
        row = {"date": day}
        for v in DAILY_VARS:
            vals = [d.get(f"{v}_{m}", [None] * (i + 1))[i] for m in OUTLOOK_MODELS]
            vals = [x for x in vals if x is not None]
            if v == "weather_code":
                row[v] = sorted(vals)[len(vals) // 2] if vals else None    # median, not the worst
            else:
                row[v] = round(statistics.median(vals), 1) if vals else None
        row["models_mm"] = {m: d.get(f"precipitation_sum_{m}", [None] * (i + 1))[i] for m in OUTLOOK_MODELS}
        out.append(row)
    # ensemble chance of >= 1 mm in the day (ECMWF ENS + GEFS, equal weight)
    probs = {}
    for m in ("ecmwf_ifs025", "gfs025"):
        try:
            e = _get(ENS, {"latitude": lat, "longitude": lon, "elevation": elev,
                           "hourly": "precipitation", "models": m, "forecast_days": days,
                           "timezone": "Asia/Jerusalem"}, session)
        except Exception as ex:
            print(f"outlook ensemble {m} failed: {ex}")
            continue
        h = e["hourly"]
        mem = [v for n, v in h.items() if n.startswith("precipitation")]
        days_idx = {}
        for i, t in enumerate(h["time"]):
            days_idx.setdefault(t[:10], []).append(i)
        for day, idx in days_idx.items():
            sums = [sum((mm[i] or 0) for i in idx) for mm in mem if mm]
            if sums and len(idx) >= 20:
                probs.setdefault(day, []).append(sum(s >= 1.0 for s in sums) / len(sums))
    for row in out:
        p = probs.get(row["date"])
        row["p_wet"] = round(sum(p) / len(p), 2) if p else None
    return out
