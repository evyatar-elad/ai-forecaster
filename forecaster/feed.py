"""Open JSON per place for widgets (18/12): site/api/<key>.json, rebuilt with the site.

A public file: never a name, an address or coordinates. A friend's file has the same random
key as their page (place-u<key>.html), so only who has the link can find it.
Credit to the site travels inside every file ("source")."""
import json
import os
from datetime import timedelta

from . import config, render as R, timeline as T
from .messages import PAGE

RAIN_WORDS = {k: v[0] for k, v in R.RAIN.items()}


def _page_url(key):
    return PAGE + ("" if key == "home" else f"place-{key}.html")


def build(path, an, fc, now, key="home", outlook_days=None):
    fc = fc or R.rule_forecast(an, now)
    region = config.LOCATIONS[key][3] if key in config.LOCATIONS else "dan"
    fc = R.region_fc(fc, region)
    hours = T.build(an, fc, now, loc=key, region=region)
    sm = T.summary(hours, an["locations"][key].get("radar"), now, days=(an.get("days") or {}).get(region))
    rows = []
    for h in hours:
        rows.append({
            "start": h["t"].isoformat(timespec="minutes"),
            "end": h["end"].isoformat(timespec="minutes"),
            "source": "radar" if h["src"] == "radar" else "forecast",
            "rain": h["show"], "rain_he": ("ייתכן " if h.get("maybe") else "") + RAIN_WORDS.get(h["show"], "יבש"),
            "maybe": bool(h.get("maybe")),     # rain passing within 3 km: it may miss the place
            "chance": h["chance"],             # % (None on radar rows: the radar sees it)
            "temp": h.get("temp"), "feels": h.get("feels"),
            "cloud": h.get("cloud"), "gust_kmh": h.get("gust"),
            "note": h.get("note") or "",
        })
    od = outlook_days.get(region) if isinstance(outlook_days, dict) else None
    texts = {d["date"]: d["text"] for d in (fc.get("days") or [])}
    days = []
    for r in od or []:
        if r.get("temperature_2m_min") is None or r["date"] < now.strftime("%Y-%m-%d"):
            continue
        p = r.get("p_wet")
        days.append({"date": r["date"], "max": r["temperature_2m_max"], "min": r["temperature_2m_min"],
                     "chance": None if p is None else round(p * 100), "rain_mm": r.get("precipitation_sum"),
                     "gust_kmh": r.get("wind_gusts_10m_max"), "text": texts.get(r["date"], "")})
    out = {
        "source": {"name": "חזאי AI של אביתר", "url": _page_url(key),
                   "credit": "תחזית: חזאי AI של אביתר · weather.evyatar-elad.com",
                   "please": "Show the credit with a link to the url when you display this data."},
        "place": {"home": "מרכז תל אביב", "katamon": "ירושלים"}.get(key, "הבית שלי"),
        "updated": now.isoformat(timespec="minutes"),
        "now": {"head": sm["head"], "radar": sm["radar"], "forecast": sm["fc"]},
        "hours": rows,
        "days": days,
        "units": {"temp": "C", "chance": "%", "rain_mm": "mm", "gust_kmh": "km/h",
                  "rain": "none / drizzle / light / moderate / heavy / violent"},
    }
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
