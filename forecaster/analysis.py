"""Deterministic layer: blend radar nowcast (0-2 h) and models (2-72 h) into a
timeline per location, plus rule-based advice. Works without the AI; the AI
layer interprets this and writes the human forecast on top."""
import statistics
from datetime import datetime, timedelta

from . import config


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
            "temp": row["temp"], "feels": row["feels"], "wind": row["wind"],
            "gust": row["gust"], "cloud": row["cloud"], "rh": row.get("rh"), "models": row["precip"],
        })
    return out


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
    peak = max([now_rate if raining else 0] + wet) if (raining or start) else 0.0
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
            "peak": round(peak, 1), "nearest_km": loc_radar.get("nearest_km"),
            "approach": loc_radar.get("approach")}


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
    feels = [h["feels"] for h in nxt if h["feels"] is not None]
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
    for k, (name, *_rest) in config.LOCATIONS.items():
        ol = hourly_outlook(models_data["hours"][k], now) if models_data and k in models_data["hours"] else []
        outlooks[k] = ol
        obs = ((ims_data or {}).get("obs") or {}).get(k)
        rn = radar_now(radar_data["locations"][k], ol, obs) if radar_data else None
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
        res["locations"][k] = {"name": name, "region": _rest[2], "radar": rn, "obs": obs, "yesterday": yest,
                               "outlook": ol[:48], "advice": advice(ol, rn)}
    res["_radar_loc"] = radar_data["locations"] if radar_data else {}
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
    if radar_data:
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
