"""Deterministic layer: blend radar nowcast (0-2 h) and models (2-72 h) into a
timeline per location, plus rule-based advice. Works without the AI; the AI
layer interprets this and writes the human forecast on top."""
import statistics
from datetime import datetime, timedelta

from . import config, tempfix


def rain_class(rate):
    key, he = "none", "יבש"
    for thr, k, h in config.RAIN_CLASSES:
        if rate is not None and rate >= thr:
            key, he = k, h
    return key, he


def _local(ts):
    return datetime.fromtimestamp(ts, config.TZ)


def hourly_outlook(hours, now):
    """Model hours from now on: probability + typical intensity."""
    out = []
    now_h = now.replace(minute=0, second=0, microsecond=0, tzinfo=None)
    for row in hours:
        t = datetime.fromisoformat(row["t"])
        if t < now_h:
            continue
        n = row["n"] or 1
        det_p = row["n_wet"] / n
        ens = row.get("ens") or {}
        p = det_p if "p02" not in ens else 0.5 * det_p + 0.5 * ens["p02"]
        wet = [v for v in row["precip"].values() if v >= 0.2]
        inten = statistics.median(wet) if wet else 0.0
        k, he = rain_class(inten if p >= 0.35 else 0.0)
        out.append({
            "t": row["t"], "p": round(p, 2), "mm": round(inten, 1),
            "p_heavy": (ens or {}).get("p4"), "cls": k, "cls_he": he,
            "temp": row["temp"], "feels": feels_like(row["temp"], row.get("rh"), row["wind"]), "wind": row["wind"],
            "feels_at": row["feels"],          # the models' apparent temperature: the clothing rules were tuned on it
            "gust": row["gust"], "cloud": row["cloud"], "rh": row.get("rh"), "models": row["precip"],
        })
    return out


FIX_HOURS = 6          # the station-vs-model gap fades out over this many hours


def feels_like(t, rh, wind_kmh):
    """18/12: "feels like" the way weather apps and stations show it: wind chill (NWS) when cold
    and windy, heat index when hot and humid, else the temperature. Open-Meteo's apparent
    temperature (Steadman) sits ~2.5° below the air even in still, cool air - Jerusalem showed
    4° while the roof station there said 7.6°."""
    if t is None:
        return None
    wind_kmh = wind_kmh or 0.0
    if t <= 10 and wind_kmh > 4.8:
        v = wind_kmh ** 0.16
        return round(min(t, 13.12 + 0.6215 * t - 11.37 * v + 0.3965 * t * v), 1)
    if t >= 27 and rh is not None and rh >= 40:
        f = t * 9 / 5 + 32
        hi = (-42.379 + 2.04901523 * f + 10.14333127 * rh - 0.22475541 * f * rh - 6.83783e-3 * f * f
              - 5.481717e-2 * rh * rh + 1.22874e-3 * f * f * rh + 8.5282e-4 * f * rh * rh - 1.99e-6 * f * f * rh * rh)
        return round(max(t, (hi - 32) * 5 / 9), 1)
    return round(t, 1)


def fix_with_station(ol, obs, now, max_age_min=75):
    """18/12: the models run ~2° cold on clear nights and their 10 m wind is too strong in town,
    so "feels like" came out 3-4° too cold (Jerusalem 4° vs 7.7° measured). The nearest IMS
    station's temperature and wind replace the model's for now, and the gap fades over
    FIX_HOURS (feels_like is recomputed from the fixed temperature and wind). Changes the rows
    in place; keeps the uncorrected values in temp_model/feels_model."""
    if not ol or not obs or obs.get("temp") is None:
        return None
    try:
        t_obs = datetime.fromisoformat(obs["time"])
    except (TypeError, ValueError):
        return None
    if t_obs.tzinfo is None:
        t_obs = t_obs.replace(tzinfo=now.tzinfo)
    if (now - t_obs).total_seconds() > max_age_min * 60:
        return None
    r0 = ol[0]
    if r0.get("temp") is None:
        return None
    d_t = obs["temp"] - r0["temp"]
    d_w = (obs["wind"] * 3.6 - r0["wind"]) if obs.get("wind") is not None and r0.get("wind") is not None else 0.0
    for row in ol:
        h = max(0.0, (datetime.fromisoformat(row["t"]).replace(tzinfo=now.tzinfo) - now).total_seconds() / 3600)
        w = max(0.0, 1 - h / FIX_HOURS) if h > 0 else 1.0
        if w <= 0 or row.get("temp") is None:
            continue
        row.setdefault("temp_model", row["temp"])       # tempfix.apply may have set them already
        row.setdefault("feels_model", row.get("feels"))
        if row.get("feels_at") is not None:             # the clothing scale moves with the temperature fix
            row["feels_at"] = round(row["feels_at"] + d_t * w, 1)
        row["temp"] = round(row["temp"] + d_t * w, 1)
        row["wind"] = round(max(0.0, (row.get("wind") or 0.0) + d_w * w), 1)
        row["feels"] = feels_like(row["temp"], row.get("rh"), row["wind"])
        row["fix"] = round(d_t * w, 1)
    return {"d_temp": round(d_t, 1), "d_wind": round(d_w, 1)}


HOLD_MIN = 20          # rain closer than this is shown even if only one radar has it
HOLD_P = 0.10


def hold_unconfirmed(loc, outlook, now):
    """22/12: "light rain starts at 20:05" came from one radar only, 75 minutes ahead, while the other
    radar was dry and every model said 0%. In the log (6-22/12) such a step was wrong in most cases.
    A future wet stretch is held back (rate 0, kept in loc["doubt"] for a small note) only when ALL
    hold: it starts more than HOLD_MIN from now, every step of it is seen by one radar only, and the models
    give under HOLD_P for the hour before, of and after it. Closer than that, or confirmed: shown."""
    for f in loc["future"]:                        # the same radar data serves several rounds: start clean
        if "held" in f:
            f["rate"], f["near"] = f.pop("held")
    if "held_ap" in loc:
        loc["approach"] = loc.pop("held_ap")
    loc.pop("doubt", None)
    if not outlook:
        return
    p = {}
    for h in outlook:
        p[int(datetime.fromisoformat(h["t"]).replace(tzinfo=config.TZ).timestamp())] = h["p"] or 0
    ts = now.timestamp()

    def dry_models(t):
        hr = int(t // 3600 * 3600)
        v = [p[x] for x in (hr - 3600, hr, hr + 3600) if x in p]
        return len(v) >= 2 and max(v) < HOLD_P
    if (loc["past"][-1]["near"] or 0) < 0.2:       # rain already around the place is never held back
        runs, cur = [], []
        for f in loc["future"]:
            if (f["rate"] or 0) >= 0.2 or (f["near"] or 0) >= 0.2:
                cur.append(f)
            elif cur:
                runs.append(cur)
                cur = []
        if cur:
            runs.append(cur)
        for run in runs:
            if run[0]["t"] - ts > HOLD_MIN * 60 and all(f.get("one") and dry_models(f["t"]) for f in run):
                wet = [f for f in run if (f["rate"] or 0) >= 0.2]
                if wet and "doubt" not in loc:
                    loc["doubt"] = {"t": wet[0]["t"], "peak": max(f["rate"] for f in wet)}
                for f in run:
                    f["held"] = (f["rate"], f["near"])
                    f["rate"] = f["near"] = 0.0
    ap = loc.get("approach")
    if ap and loc.get("ap_one") and ap["a"] - ts > HOLD_MIN * 60 and dry_models(ap["a"]) and dry_models(ap["b"]):
        loc["held_ap"], loc["approach"] = ap, None


RADAR_MAX_AGE = 40      # minutes: an older picture says nothing about now or the next hours


def radar_live(radar_data, now):
    return bool(radar_data) and now.timestamp() - radar_data["time"] <= RADAR_MAX_AGE * 60


def radar_off(obs, now):
    """No radar, or only an old picture (28/12): same shape as radar_now, but it knows nothing except
    what a rain gauge measured in the last minutes. off=True -> everything else is the forecast."""
    rate = 0.0
    try:
        if (now - datetime.fromisoformat(obs["time"])).total_seconds() <= 25 * 60 and (obs.get("rain10") or 0) >= 0.1:
            rate = obs["rain10"] * 6
    except (TypeError, KeyError, ValueError):
        pass
    return {"off": True, "raining": rate > 0, "filled": False, "rate": round(rate, 1), "near": 0.0,
            "gauge": (obs or {}).get("rain10"), "max15": 0, "frame_age": 999, "now_t": 0, "start": None,
            "stop": None, "stop_early": None, "stop_model": None, "horizon": 0, "peak": round(rate, 1),
            "maybe": False, "nearest_km": None, "approach": None, "doubt": None}


def radar_now(loc_radar, outlook=None, obs=None):
    """Radar view of one point for the next 2 hours: raining now? when does rain
    start / stop, how strong. Conservative on "stops": the point AND everything
    within 3 km must be dry for 30 minutes. obs = nearest IMS gauge (ground truth).
    Beyond the 2-hour radar horizon the end comes from the models."""
    # the last radar image is 5-20 minutes old: "now" = the nowcast step closest to the clock
    series = [loc_radar["past"][-1]] + list(loc_radar["future"])
    now_ts = datetime.now(config.TZ).timestamp()
    cur = max([i for i, f in enumerate(series) if f["t"] <= now_ts + 300] or [0])
    frame_age = (now_ts - loc_radar["past"][-1]["t"]) / 60
    fut = series[cur + 1:]
    now_rate = series[cur]["rate"] or 0.0
    near_now = series[cur]["near"] or 0.0
    gauge = (obs or {}).get("rain10")
    age = None
    try:
        age = (datetime.now(config.TZ) - datetime.fromisoformat(obs["time"])).total_seconds() / 60
    except (TypeError, KeyError, ValueError):
        pass
    gauge_wet = gauge is not None and gauge >= 0.1 and age is not None and age <= 25
    raining = now_rate >= 0.2 or gauge_wet
    if gauge_wet:            # mm in 10 min -> mm/h, radar may underestimate
        now_rate = max(now_rate, gauge * 6)
    pts = [(f["t"], f["rate"] or 0, f["near"] or 0) for f in fut]
    start = stop_early = stop = None
    i0 = 0
    if not raining:
        for i, (t, r, _n) in enumerate(pts):
            nxt = pts[i + 1][1] if i + 1 < len(pts) else 0
            if r >= 1.0 or (r >= 0.2 and nxt >= 0.2):
                start, i0 = t, i
                break
    if raining or start:
        for i in range(i0, len(pts)):
            if stop_early is None and all(r < 0.2 for _, r, _n in pts[i:i + 3]) and i + 3 <= len(pts):
                stop_early = pts[i][0]
            if all(r < 0.2 and n < 0.5 for _, r, n in pts[i:i + 3]) and i + 3 <= len(pts):
                stop = pts[i][0]
                break
    wet = [r for t, r, _n in pts[i0:] if not stop or t < stop] if (raining or start) else []
    # 28/12: steps that rain only within 3 km (run.fill_near) are a "may", and don't set the strength
    # of rain seen at the point itself
    sure = [f["rate"] for f in fut[i0:] if (f["rate"] or 0) >= 0.2 and not f.get("filled")
            and (not stop or f["t"] < stop)] if (raining or start) else []
    maybe = bool(start) and not raining and not sure
    peak = max([now_rate if raining else 0] + (sure or ([] if raining else wet))) if (raining or start) else 0.0
    # 29/12: light rain now that will get heavy within the hour (headline + alert use the same answer)
    stronger = None
    if raining and now_rate < 4:
        wide = fut[: config.ALERT_LOOKAHEAD_MIN // 10]
        hv = next((i for i, f in enumerate(wide) if (f["rate"] or 0) >= 8), None)
        if hv is not None:
            stronger = {"t": wide[hv]["t"], "maybe": bool(wide[hv].get("filled")),
                        "top": max(f["rate"] or 0 for f in wide[hv:hv + 2])}
    stop_model = None
    horizon = fut[-1]["t"] if fut else 0
    if (raining or start) and not stop and outlook:
        for j in range(len(outlook) - 1):
            tj = datetime.fromisoformat(outlook[j]["t"]).replace(tzinfo=config.TZ).timestamp()
            if tj < horizon:
                continue
            if outlook[j]["p"] < 0.35 and outlook[j + 1]["p"] < 0.35:
                stop_model = outlook[j]["t"]
                break
    return {"raining": raining, "filled": bool(series[cur].get("filled")) and not gauge_wet, "rate": round(now_rate, 1), "near": near_now, "gauge": gauge,
            "max15": loc_radar.get("max15") or 0, "frame_age": round(frame_age), "now_t": series[cur]["t"],
            "start": start, "stop": stop, "stop_early": stop_early if stop_early != stop else None,
            "stop_model": stop_model, "horizon": horizon,
            "peak": round(peak, 1), "maybe": maybe, "stronger": stronger, "nearest_km": loc_radar.get("nearest_km"),
            "approach": loc_radar.get("approach"), "doubt": loc_radar.get("doubt")}


def episodes(outlook, hours=48):
    """Rain episodes from the hourly model outlook: start, end, strength, chance."""
    eps, cur = [], None
    for h in outlook[:hours]:
        wet = h["p"] >= 0.35
        if wet:
            if not cur:
                cur = {"start": h["t"], "end": h["t"], "p": h["p"], "mm": h["mm"] or 0,
                       "heavy": h.get("p_heavy") or 0}
            else:
                cur["end"] = h["t"]
                cur["p"] = max(cur["p"], h["p"])
                cur["mm"] = max(cur["mm"], h["mm"] or 0)
                cur["heavy"] = max(cur["heavy"], h.get("p_heavy") or 0)
        elif cur:
            eps.append(cur)
            cur = None
    if cur:
        eps.append(cur)
    for e in eps:
        e["cls"] = rain_class(max(e["mm"], 0.2))[1]
        e["showery"] = e["p"] < 0.7
    return eps


def advice(outlook, rnow, hours=12):
    """Rule-based fallback advice for the coming hours."""
    nxt = outlook[:hours]
    if not nxt:
        return {}
    pmax = max(h["p"] for h in nxt)
    heavy = max((h["p_heavy"] or 0) for h in nxt)
    mm_max = max(h["mm"] for h in nxt)
    feels = [h.get("feels_at", h["feels"]) for h in nxt if h.get("feels_at", h["feels"]) is not None]
    fmin = min(feels) if feels else None
    gust = max((h["gust"] or 0) for h in nxt)
    if rnow and rnow["raining"]:
        bike = "יורד גשם עכשיו - עדיף לא לרכוב"
    elif rnow and rnow["start"]:
        bike = f"גשם צפוי להגיע ב-{_local(rnow['start']):%H:%M} - לרכוב רק לנסיעה קצרה לפני כן"
    elif pmax < 0.2:
        bike = "אפשר לרכוב"
    elif pmax < 0.5:
        bike = "אפשר לרכוב, עם סיכון למקלחת קצרה - לבדוק את המכ\"ם לפני היציאה"
    else:
        bike = "סיכוי גבוה לגשם - עדיף בלי אופניים, או רק בהפסקות"
    if gust >= 50:
        bike += f"; משבי רוח עד {gust:.0f} קמ\"ש"
    if pmax < 0.2:
        walk = "בלי מטריה"
    elif heavy >= 0.2 or mm_max >= 4:
        walk = "מטריה ונעלי גשם (צפויות שלוליות)"
    elif mm_max >= 1:
        walk = "מטריה"
    else:
        walk = "אולי מטריה קטנה, בעיקר טפטוף"
    if fmin is None:
        cloth = ""
    elif fmin < 8:
        cloth = "מעיל חורף"
    elif fmin < 13:
        cloth = "מעיל או סוודר עבה"
    elif fmin < 17:
        cloth = "סווטשירט או ז'קט קל"
    elif fmin < 22:
        cloth = "שרוול ארוך דק / שכבה קלה לערב"
    else:
        cloth = "קצר"
    return {"bike": bike, "walk": walk, "clothing": cloth,
            "p_max": pmax, "feels_min": fmin, "gust_max": gust}


def region_rollup(outlooks, region):
    """median over the region's points, hour by hour."""
    keys = [k for k in config.BASE_KEYS if config.LOCATIONS[k][3] == region]
    rows = list(zip(*[outlooks[k] for k in keys]))
    out = []
    for grp in rows:
        med = lambda f: (round(statistics.median([g[f] for g in grp if g[f] is not None]), 1)
                         if any(g[f] is not None for g in grp) else None)
        out.append({"t": grp[0]["t"], "p": max(g["p"] for g in grp), "mm": med("mm"),
                    "p_heavy": max((g["p_heavy"] or 0) for g in grp),
                    "temp": med("temp"), "feels": med("feels"), "wind": med("wind"),
                    "gust": med("gust"), "cloud": med("cloud"),
                    "models": grp[0]["models"]})
    return out


def build(models_data, radar_data, now=None, ims_data=None, report=None, radar_factor=None):
    now = now or datetime.now(config.TZ)
    res = {"generated": int(now.timestamp()), "locations": {}, "regions": {}}
    outlooks = {}
    if not radar_live(radar_data, now):
        radar_data = None
    for k, (name, *_rest) in config.LOCATIONS.items():
        ol = hourly_outlook(models_data["hours"][k], now) if models_data and k in models_data["hours"] else []
        obs = ((ims_data or {}).get("obs") or {}).get(k)
        learned = ((models_data or {}).get("_tfix") or {}).get(tempfix.key_of(k)) or []
        if learned:
            tempfix.apply(ol, learned, now)     # every hour ahead; the station then sets "now"
        fix = fix_with_station(ol, obs, now)
        outlooks[k] = ol
        if radar_data:
            hold_unconfirmed(radar_data["locations"][k], ol, now)
        rn = radar_now(radar_data["locations"][k], ol, obs) if radar_data else radar_off(obs, now)
        if rn and radar_factor:
            rn["rate"] = round(rn["rate"] * radar_factor, 1)
            rn["peak"] = round(rn["peak"] * radar_factor, 1)
            rn["factor"] = radar_factor
        if rn and k in ("home", "givatayim") and report and now.timestamp() - report["t"] < 30 * 60:
            # the user's own report beats the radar for half an hour
            rn["report"] = report
            if report["kind"] == "dry":
                rn["raining"] = False
                rn["rate"] = 0.0
            else:
                rn["raining"] = True
                rn["rate"] = max(rn["rate"], 8.0 if report["kind"] == "heavy" else 1.0)
        # same hour yesterday (the models data starts one day back)
        yest = None
        if models_data:
            key = (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:00")
            yest = next((r["temp"] for r in models_data["hours"].get(k, []) if r["t"] == key), None)
        yest = tempfix.yesterday(learned, now) or yest      # "now" is a station value: compare like with like
        res["locations"][k] = {"name": name, "region": _rest[2], "radar": rn, "obs": obs, "yesterday": yest,
                               "outlook": ol[:48], "advice": advice(ol, rn), "fix": fix}
    res["_radar_loc"] = radar_data["locations"] if radar_data else {}
    res["days"] = (models_data or {}).get("outlook") or {}     # 10 days per region: "next rain" on dry days
    for reg in config.REGIONS:
        roll = region_rollup(outlooks, reg) if models_data else []
        res["regions"][reg] = {"name": config.REGIONS[reg], "outlook": roll[:72]}
    return res


def ai_digest(an, models_data, radar_data, synoptic_text, short=False, ims_data=None, verify_data=None):
    """Compact text table for the AI: hourly next 24 h, 3-hourly to 72 h."""
    lines = []
    up = models_data["upper"]
    for reg in config.REGIONS:
        lines.append(f"## {reg} ({config.REGIONS[reg]})")
        lines.append("time | P(rain>=0.2mm/h) | P(>=4mm/h) | median wet mm/h | models mm/h "
                     "| T | feels | wind | gust | cloud%")
        for i, h in enumerate(an["regions"][reg]["outlook"]):
            if i >= 24 and i % 3 or (short and i >= 30):
                continue
            mods = " ".join(f"{m}:{v}" for m, v in h["models"].items())
            lines.append(f"{h['t'][5:16]} | {h['p']:.2f} | {h['p_heavy'] or 0:.2f} | {h['mm']} | {mods} "
                         f"| {h['temp']} | {h['feels']} | {h['wind']} | {h['gust']} | {h['cloud']}")
    if not up or short:
        up = {"dan": {"time": []}, "sst": {"time": [], "sea_surface_temperature": []}}
    lines.append("\n## Upper air over Tel Aviv (ECMWF), 3-hourly; SST off Tel Aviv")
    lines.append("time | T850 | T500 | Z500 m | MSLP | wind850 dir/speed | wind500 dir/speed | SST | SST-T850")
    sst = dict(zip(up["sst"]["time"], up["sst"]["sea_surface_temperature"]))
    d = up["dan"]
    nowiso = datetime.now(config.TZ).strftime("%Y-%m-%dT%H:00")
    for i, t in enumerate(d["time"]):
        if t < nowiso or i % 3:
            continue
        s = sst.get(t)
        t850 = d["temperature_850hPa"][i]
        diff = round(s - t850, 1) if s is not None and t850 is not None else None
        lines.append(f"{t[5:16]} | {t850} | {d['temperature_500hPa'][i]} | {d['geopotential_height_500hPa'][i]} "
                     f"| {d['pressure_msl'][i]} | {d['wind_direction_850hPa'][i]}/{d['wind_speed_850hPa'][i]} "
                     f"| {d['wind_direction_500hPa'][i]}/{d['wind_speed_500hPa'][i]} | {s} | {diff}")
    if not short:
        lines.append("\n## Synoptic (ECMWF grid)\n" + (synoptic_text or "n/a"))
    ols = models_data.get("outlook") or {}
    if isinstance(ols, list):
        ols = {"dan": ols}
    for reg, ol in ols.items():
        place = "Tel Aviv" if reg == "dan" else "Jerusalem (Givat Shaul, ~800 m)"
        lines.append(f"\n## 10-day daily table, {place} (median of ECMWF/GFS/ICON; P = ensemble chance of >=1 mm)")
        lines.append("date | Tmin | Tmax | feels min/max | rain mm | P(wet day) | wind max | gust max | cloud% | sun hours | per-model mm")
        for r in ol:
            lines.append(f"{r['date']} | {r['temperature_2m_min']} | {r['temperature_2m_max']} | "
                         f"{r['apparent_temperature_min']}/{r['apparent_temperature_max']} | {r['precipitation_sum']} | "
                         f"{r.get('p_wet')} | {r['wind_speed_10m_max']} | {r['wind_gusts_10m_max']} | {r.get('cloud_cover_mean')} | "
                         f"{round((r.get('sunshine_duration') or 0) / 3600, 1)} | {r['models_mm']}")
    if radar_live(radar_data, datetime.now(config.TZ)):
        m = radar_data["motion"]
        lines.append(f"\n## Radar now ({_local(radar_data['time']):%H:%M}): wet area {radar_data['area_wet_km2']} km2 "
                     f"in domain 31-34N/33-36E, max {radar_data['max_rate']} mm/h, echoes move from "
                     f"{m['from_deg']} deg at {m['speed_kmh']} km/h")
        for k, loc in an["locations"].items():
            r = loc["radar"]
            ob = loc.get("obs")
            st = ((ims_data or {}).get("map") or {}).get(k)
            if ob and st:
                lines.append(f"- {k}: IMS rain gauge '{st['name']}' ({st['km']} km away) at {ob['time']}: "
                             f"rain last 10 min {ob['rain10']} mm, temp {ob['temp']}, wind {ob['wind']} m/s")
            fut = radar_data["locations"][k]["future"]
            seq = " ".join(f"{(f['rate'] or 0):.1f}" for f in fut)
            lines.append(f"- {k}: now {r['rate']} mm/h (max within 3 km {r['near']}), nearest rain "
                         f"{r['nearest_km']} km; nowcast next 2h every 10 min: {seq}")
    from .verify import digest_lines
    lines += digest_lines(verify_data)
    return "\n".join(lines)
