"""The owner's trips abroad (owner-only and private).

The plan (dates and cities) is NOT in the public repo: the owner types it in the site's settings,
it is stored in Supabase (contexts "trip_plan"), and everything built from it goes back to
Supabase only ("trip_html" for the site, read by the web function for the owner alone;
"trip_ai" so a restart does not pay for the forecaster again). Nothing is logged or committed.

Plan format, one line per stay (English names for the map search, Hebrew label in brackets):
    11/12 Munich (מינכן)
    12/12-15/12 Nuremberg (נירנברג) | Rothenburg ob der Tauber (רוטנבורג), Bamberg (במברג)
After "|": day trips that can be on any day of that stay.

Per place: Open-Meteo forecast (16 days, local time), a live radar point from RainViewer
(global tiles, the same nowcast code as at home), and a detailed write-up by the forecaster.
"""
import json
import math
import re
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

from . import ai, config, radar, render as R

FC = "https://api.open-meteo.com/v1/forecast"
GEO = "https://geocoding-api.open-meteo.com/v1/search"
HOURLY = ("temperature_2m,apparent_temperature,precipitation,snowfall,precipitation_probability,"
          "cloud_cover,wind_speed_10m,wind_gusts_10m,is_day")
DAILY = ("temperature_2m_max,temperature_2m_min,apparent_temperature_max,apparent_temperature_min,"
         "precipitation_sum,snowfall_sum,precipitation_probability_max,sunshine_duration,sunrise,sunset,"
         "wind_gusts_10m_max")
LINE = re.compile(r"^\s*(\d{1,2})[/.](\d{1,2})(?:[/.](\d{2,4}))?(?:\s*-\s*(\d{1,2})[/.](\d{1,2})(?:[/.](\d{2,4}))?)?\s+(.+?)\s*$")
WD = ["ב'", "ג'", "ד'", "ה'", "ו'", "שבת", "א'"]       # Monday first (date.weekday())


# ---------- plan ----------
def _name(s):
    """'Munich (מינכן)' -> ('Munich', 'מינכן')"""
    m = re.match(r"^(.*?)\s*\((.+)\)\s*$", s.strip())
    return (m.group(1).strip(), m.group(2).strip()) if m else (s.strip(), s.strip())


def parse(text, today):
    """-> list of stays {a, b (dates), city: (query, label), side: [(query, label)]}"""
    out = []
    for raw in (text or "").splitlines():
        m = LINE.match(raw)
        if not m:
            continue
        d1, m1, y1, d2, m2, y2, rest = m.groups()

        def mk(d, mo, y):
            yr = int(y) + (2000 if y and len(y) == 2 else 0) if y else today.year
            dt = date(yr, int(mo), int(d))
            if not y and dt < today - timedelta(days=60):
                dt = dt.replace(year=dt.year + 1)
            return dt
        try:
            a = mk(d1, m1, y1)
            b = mk(d2, m2, y2) if d2 else a
        except ValueError:
            continue
        main, _, side = rest.partition("|")
        out.append({"a": a, "b": b, "city": _name(main),
                    "side": [_name(x) for x in side.split(",") if x.strip()]})
    return out


def span(plan):
    return (min(s["a"] for s in plan), max(s["b"] for s in plan)) if plan else (None, None)


def places_on(plan, d):
    """the places of one day: [(query, label, kind)] kind = 'main' / 'side'"""
    out, seen = [], set()
    for s in plan:
        if s["a"] <= d <= s["b"]:
            for q, lab in [s["city"]]:
                if q not in seen:
                    out.append((q, lab, "main")); seen.add(q)
    for s in plan:
        if s["a"] <= d <= s["b"]:
            for q, lab in s["side"]:
                if q not in seen:
                    out.append((q, lab, "side")); seen.add(q)
    return out


def active(plan, today):
    """show the trip from 16 days before it starts until its last day."""
    a, b = span(plan)
    return bool(a) and today <= b and (a - today).days <= 16


# ---------- data ----------
def _km(a, b, c, d):
    r = math.pi / 180
    x = (d - b) * r * math.cos((a + c) / 2 * r)
    return 6371 * math.hypot(x, (c - a) * r)


def geocode(s, q, cache, near=None, day_trip=False):
    """12/12: "Bamberg" came back as Bamberg, South Carolina. A day trip = the same-name place
    closest to its base (near). A base city = the search's first (biggest) result, unless it is
    over 1,500 km from the previous city (then the closest one)."""
    if q in cache:
        return cache[q]
    r = s.get(GEO, params={"name": q, "count": 10, "language": "en", "format": "json"}, timeout=30)
    r.raise_for_status()
    found = r.json().get("results") or []
    if not found:
        raise RuntimeError("place not found")
    dist = (lambda x: _km(near[0], near[1], x["latitude"], x["longitude"])) if near else None
    res = found[0]
    if near and (day_trip or dist(res) > 1500):
        res = min(found, key=dist)
    cache[q] = {"lat": res["latitude"], "lon": res["longitude"], "elev": res.get("elevation"),
                "tz": res.get("timezone") or "Europe/Berlin"}
    return cache[q]


def forecast(s, g):
    p = {"latitude": g["lat"], "longitude": g["lon"], "hourly": HOURLY, "daily": DAILY,
         "timezone": g["tz"], "forecast_days": 16}
    if g.get("elev") is not None:
        p["elevation"] = g["elev"]
    r = s.get(FC, params=p, timeout=40)
    r.raise_for_status()
    return r.json()


def radar_points(s, pts):
    """RainViewer is global: the same nowcast as at home, for the places of the day.
    pts {q: (lat, lon)} -> {q: {raining, rate, start, stop, near_km, frame_t}}"""
    out = {}
    for q, (lat, lon) in pts.items():
        # one small window per place (12/12: one combined box over places far apart - a day trip,
        # or a name found in the wrong country - meant thousands of tiles and the runner ran out of memory)
        box = {"lat_min": lat - 0.35, "lat_max": lat + 0.35, "lon_min": lon - 0.5, "lon_max": lon + 0.5}
        grid = radar.Grid(box=box)
        if (grid.tx1 - grid.tx0 + 1) * (grid.ty1 - grid.ty0 + 1) > 4:
            continue
        try:
            out[q] = _radar_point(s, grid, lat, lon)
        except Exception as ex:
            print("trip radar point failed:", type(ex).__name__)
    return out


def _radar_point(s, grid, lat, lon):
    frames = radar.fetch_frames(grid, s)
    times = [t for t, _ in frames]
    rates = [radar.dbz_to_rate(d) for _, d in frames]
    del frames
    _uv, fc, _still = radar.nowcast(radar.drop_glitches(grid, rates), km_per_px=grid.km_per_px)
    now = time.time()
    if True:
        past = radar.point_series(grid, rates, lat, lon)
        fut = radar.point_series(grid, list(fc), lat, lon)
        steps = [(times[-1], past[-1])] + [(times[-1] + (i + 1) * 600, p) for i, p in enumerate(fut)]
        cur = min(range(len(steps)), key=lambda i: abs(steps[i][0] - now))
        rate, near = steps[cur][1]
        raining = rate >= 0.2
        start = stop = None
        for i in range(cur + 1, len(steps)):
            r_, n_ = steps[i][1]
            if not raining and start is None and r_ >= 0.2:
                start = steps[i][0]
                break
            if raining and r_ < 0.2 and n_ < 0.5:
                stop = steps[i][0]
                break
        peak = max([rate] + [p[0] for _, p in steps[cur:]])
        return {"raining": raining, "rate": round(rate, 1), "near": round(near, 1), "start": start,
                "stop": stop, "peak": round(peak, 1), "until": steps[-1][0], "frame_t": times[-1],
                "near_km": radar.nearest_rain_km(grid, rates[-1], lat, lon)}


# ---------- one day at one place ----------
def _hours(fcj, d):
    h = fcj["hourly"]
    out = []
    for i, t in enumerate(h["time"]):
        if t.startswith(d.isoformat()):
            out.append({k: h[k][i] for k in h})
    return out


def _daily(fcj, d):
    dd = fcj["daily"]
    try:
        i = dd["time"].index(d.isoformat())
    except ValueError:
        return None
    return {k: dd[k][i] for k in dd}


def _ranges(hs, ok):
    """hours where ok(h) -> 'HH:00-HH:00, ...'"""
    sel = [int(h["time"][11:13]) for h in hs if ok(h)]
    if not sel:
        return ""
    out, a, b = [], sel[0], sel[0]
    for x in sel[1:]:
        if x == b + 1:
            b = x
        else:
            out.append((a, b)); a = b = x
    out.append((a, b))
    return ", ".join(f"{x:02d}:00-{y + 1:02d}:00" for x, y in out)


def day_facts(fcj, d):
    """the numbers for one day, already as short Hebrew phrases."""
    dl = _daily(fcj, d)
    if not dl:
        return None
    hs = _hours(fcj, d)
    awake = [h for h in hs if 8 <= int(h["time"][11:13]) <= 22]
    wet = lambda h: (h.get("precipitation_probability") or 0) >= 40 or (h.get("precipitation") or 0) >= 0.2
    snowy = lambda h: wet(h) and ((h.get("snowfall") or 0) > 0 or (h.get("temperature_2m") or 9) <= 0.5)
    rainy = lambda h: wet(h) and not snowy(h)
    sunny = lambda h: h.get("is_day") and (h.get("cloud_cover") or 0) < 50 and not wet(h)
    f = {"tmin": round(dl["temperature_2m_min"]), "tmax": round(dl["temperature_2m_max"]),
         "fmin": round(dl["apparent_temperature_min"]), "fmax": round(dl["apparent_temperature_max"]),
         "mm": round(dl["precipitation_sum"] or 0, 1), "snow_cm": round(dl["snowfall_sum"] or 0, 1),
         "pmax": dl.get("precipitation_probability_max"), "gust": round(dl["wind_gusts_10m_max"] or 0),
         "sunrise": (dl.get("sunrise") or "")[11:16], "sunset": (dl.get("sunset") or "")[11:16],
         "rain_h": _ranges(awake, rainy), "snow_h": _ranges(awake, snowy), "sun_h": _ranges(awake, sunny)}
    # 3-hourly lines for the forecaster
    f["lines"] = [f'{h["time"][11:16]} {h["temperature_2m"]:.0f}° (מרגיש {h["apparent_temperature"]:.0f}°), '
                  f'משקעים {h["precipitation"]:.1f} מ"מ{" (שלג " + format(h["snowfall"], ".1f") + " ס\"מ)" if h.get("snowfall") else ""}, '
                  f'סיכוי {h.get("precipitation_probability")}%, עננות {h["cloud_cover"]}%, משבים {h["wind_gusts_10m"]:.0f} קמ"ש'
                  for h in hs if int(h["time"][11:13]) % 3 == 0 and 6 <= int(h["time"][11:13]) <= 23]
    return f


def wear(f):
    """rules (the forecaster may add more): layers by how cold it feels."""
    w = []
    lo = f["fmin"]
    if lo <= -3:
        w += ["מעיל חורף עבה", "שכבה תרמית (חולצה + גטקס)", "כובע צמר", "כפפות", "צעיף"]
    elif lo <= 3:
        w += ["מעיל חם", "שכבה תרמית", "כובע", "כפפות", "צעיף"]
    elif lo <= 8:
        w += ["מעיל", "סוודר", "צעיף"]
    else:
        w += ["מעיל קל או סווטשירט"]
    if f["snow_h"] or f["snow_cm"] >= 0.5:
        w.append("נעליים אטומות למים עם סוליה שלא מחליקה")
    elif f["rain_h"]:
        w += ["נעליים אטומות למים", "מטריה או מעיל גשם"]
    return w


# ---------- the forecaster ----------
TRIP_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["days"],
    "properties": {"days": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["date", "place", "text", "wear_add", "best_time"],
        "properties": {
            "date": {"type": "string", "description": "YYYY-MM-DD"},
            "place": {"type": "string", "description": "the place label exactly as given"},
            "text": {"type": "string", "description": "detailed Hebrew forecast for that day there, 60-110 words"},
            "wear_add": {"type": "string", "description": "clothes beyond the basic list, short, or empty"},
            "best_time": {"type": "string", "description": "the nicest hours to be outside (markets, walking), short"}}}}}}

TRIP_SYSTEM = ai.ANALYST.split("Friends and family")[0].replace(
    "who lives in central Tel Aviv", "who lives in central Tel Aviv and is now on a winter trip abroad") + """
Now you forecast his trip abroad (Christmas markets in Germany and Austria). For every day and every
place you get model numbers (best local model, local time). Write for each (day, place) a detailed,
practical Hebrew forecast: how the morning, afternoon and evening feel outside, when rain or snow
start and stop and how strong, how cold it really feels (wind, damp), slippery roads or snow for
mountain places, fog, and what it means for walking in outdoor markets in the evening, a day trip,
a spa in the snow or a sauna. Far days are less certain: say so in plain words.
Times are local (Central Europe). Use the place labels exactly as given.
""" + "\n" + ai.STYLE.replace("אביתר", "אביתר בטיול")


def ask_ai(days, usage_path):
    """days: [(date, label, facts)] -> {(date iso, label): {...}} or raises"""
    client = ai._client()
    if not client:
        return {}
    lines = []
    for d, lab, f in days:
        lines.append(f"### {d.isoformat()} ({WD[d.weekday()]}) - {lab}\n"
                     f"טמפ' {f['tmin']}..{f['tmax']}° (מרגיש {f['fmin']}..{f['fmax']}°), משקעים {f['mm']} מ\"מ, "
                     f"שלג {f['snow_cm']} ס\"מ, סיכוי עד {f['pmax']}%, משבים עד {f['gust']} קמ\"ש, "
                     f"זריחה {f['sunrise']} שקיעה {f['sunset']}\n" + "\n".join(f["lines"]))
    params = dict(model=config.AI_MODEL, max_tokens=16000, system=TRIP_SYSTEM,
                  messages=[{"role": "user", "content": "\n\n".join(lines) + "\n\nWrite the trip forecast (JSON)."}],
                  output_config={"effort": "medium", "format": {"type": "json_schema", "schema": TRIP_SCHEMA}})
    t0 = time.time()
    resp = ai._create(client, params)
    data = json.loads(next(b.text for b in resp.content if b.type == "text"))
    ai._log_usage(resp, t0, usage_path, "trip")
    return {(x["date"], x["place"]): x for x in data.get("days", [])}


# ---------- output ----------
def _e(s):
    import html
    return html.escape(str(s or ""), quote=True)


def _radar_line(rd, tz, temp):
    if not rd:
        return ""
    loc = lambda t: datetime.fromtimestamp(t, ZoneInfo(tz)).strftime("%H:%M")
    snow = temp is not None and temp <= 1
    word = lambda r: ("שלג" if snow else R.RAIN[R.rate_key(max(r, 0.2))][0])
    if time.time() - rd["frame_t"] > 45 * 60:
        return "📡 המכ\"ם לא התעדכן כבר יותר מחצי שעה"
    if rd["raining"]:
        end = f", אמור להיחלש סביב {loc(rd['stop'])}" if rd["stop"] else f", וימשיך גם אחרי {loc(rd['until'])}"
        return f"📡 מכ\"ם עכשיו: יורד {word(rd['rate'])}{end}"
    if rd["start"]:
        return f"📡 מכ\"ם עכשיו: {word(rd['peak'])} צפוי להתחיל סביב {loc(rd['start'])}"
    if rd["near"] >= 0.5:
        return "📡 מכ\"ם עכשיו: יש משקעים ממש קרוב (עד 3 ק\"מ)"
    return f"📡 מכ\"ם עכשיו: בלי משקעים, ולא נראה שמשהו מגיע עד {loc(rd['until'])}"


def build(plan, fcs, geo, radar_now, ai_days, now_il):
    """-> (html for the site, {date iso: telegram text})"""
    today = now_il.date()
    a, b = span(plan)
    first = max(a, today)
    days = [first + timedelta(days=i) for i in range((b - first).days + 1)]
    cards, texts = [], {}
    for d in days:
        badge = "היום" if d == today else "מחר" if d == today + timedelta(days=1) else ""
        rows, tlines = [], []
        for q, lab, kind in places_on(plan, d):
            fcj = fcs.get(q)
            f = day_facts(fcj, d) if fcj else None
            if not f:
                rows.append(f'<div class="tp"><b>{_e(lab)}</b><p class="mute">עוד אין תחזית ליום הזה</p></div>')
                continue
            x = ai_days.get((d.isoformat(), lab)) or {}
            sky = []
            if f["snow_h"]:
                sky.append(f"❄️ שלג {f['snow_h']}" + (f" (עד {f['snow_cm']:g} ס\"מ)" if f["snow_cm"] >= 0.5 else ""))
            if f["rain_h"]:
                sky.append(f"☔️ גשם {f['rain_h']}")
            if not f["snow_h"] and not f["rain_h"]:
                sky.append("בלי גשם ובלי שלג")
            sky.append(f"☀️ שמש {f['sun_h']}" if f["sun_h"] else "☁️ כמעט בלי שמש")
            w = wear(f) + ([x["wear_add"]] if x.get("wear_add") else [])
            rd = radar_now.get(q) if d == today else None
            cur_t = None
            if rd and fcj:
                hh = f"{now_il.astimezone(ZoneInfo(geo[q]['tz'])):%Y-%m-%dT%H}:00"
                try:
                    cur_t = fcj["hourly"]["temperature_2m"][fcj["hourly"]["time"].index(hh)]
                except ValueError:
                    pass
            rl = _radar_line(rd, geo[q]["tz"], cur_t) if rd else ""
            head = f"{'🚌 טיול יום אפשרי: ' if kind == 'side' else '📍 '}{lab}"
            temps = f"🌡️ {f['tmin']}° עד {f['tmax']}° (מרגיש {f['fmin']}° עד {f['fmax']}°) · 💨 משבים עד {f['gust']} קמ\"ש"
            rows.append(
                f'<div class="tp{" side" if kind == "side" else ""}"><b>{_e(head)}</b>'
                + (f'<p class="src-line">{_e(rl)}</p>' if rl else "")
                + f'<p>{_e(temps)}</p><p>{_e(" · ".join(sky))}</p>'
                + (f'<p class="say">{_e(x["text"])}</p>' if x.get("text") else "")
                + (f'<p>🕒 הכי נעים בחוץ: {_e(x["best_time"])}</p>' if x.get("best_time") else "")
                + f'<p>👕 {_e(", ".join(w))}</p>'
                + f'<p class="mute">זריחה {f["sunrise"]} · שקיעה {f["sunset"]} (שעון מקומי, שעה פחות מישראל)</p></div>')
            tlines.append(f"<b>{_e(head)}</b>" + (f"\n{_e(rl)}" if rl else "") + f"\n{_e(temps)}\n{_e(' · '.join(sky))}"
                          + (f"\n{_e(x['text'])}" if x.get("text") else "")
                          + (f"\n🕒 הכי נעים בחוץ: {_e(x['best_time'])}" if x.get("best_time") else "")
                          + f"\n👕 {_e(', '.join(w))}")
        title = f"{WD[d.weekday()]} {d.day}/{d.month}" + (f" · {badge}" if badge else "")
        far = (d - today).days >= 4
        cards.append(f'<details class="card tday"{" open" if badge or d == first else ""}><summary>📅 {_e(title)}'
                     + (' <span class="mute">(רחוק - עוד יכול להשתנות)</span>' if far else "")
                     + f'</summary>{"".join(rows)}</details>')
        texts[d.isoformat()] = f"✈️ <b>{_e(title)}</b>\n\n" + "\n\n".join(tlines)
    html = (f'<section class="card"><h2>✈️ הטיול ({a.day}/{a.month}-{b.day}/{b.month})</h2>'
            '<p class="mute">תחזית לכל יום לפי המקום שבו תהיה. טיולי יום מופיעים בכל הימים שבהם הם אפשריים. '
            f'עודכן {now_il:%H:%M} (שעון ישראל).</p></section>' + "".join(cards))
    return html, texts
