"""Shared vocabulary for Telegram and the web page: rain words, icons, chance
words, clothing, day labels. Also a rule-based forecast in the same structure
as the AI one, used when the AI is unavailable."""
import math
from datetime import datetime, timedelta

from . import config

RAIN = {  # key -> (word, icon, explanation)
    "none": ("יבש", "☀️", "לא יורד"),
    "drizzle": ("טפטוף", "💧", "בקושי מרטיב"),
    "light": ("גשם קל", "🌦", "נרטבים לאט, מטריה מספיקה"),
    "moderate": ("גשם בינוני", "🌧", "נרטבים תוך דקות, שלוליות"),
    "heavy": ("גשם חזק", "⛈", "שלוליות גדולות, נעלי גשם"),
    "violent": ("גשם עז", "⛈", "הצפות בכבישים"),
}
ORDER = ["none", "drizzle", "light", "moderate", "heavy", "violent"]
# radar/model rate (mm/h) -> key
RATE_KEYS = [(0.2, "drizzle"), (0.7, "light"), (2.5, "moderate"), (8.0, "heavy"), (25.0, "violent")]

WEAR = {
    "tshirt": ("👕", "חולצה קצרה"), "sweatshirt": ("👚", "סווטשירט"), "coat": ("🧥", "מעיל"),
    "raincoat": ("🧥", "מעיל גשם"), "warm_coat": ("🧥", "מעיל חורף"),
}
SHOES = {"sandals": ("🩴", "סנדלים"), "regular": ("👟", "נעליים רגילות"), "rain": ("🥾", "נעלי גשם")}
UMB = {"no": ("", ""), "maybe": ("🌂", "מטריה קטנה בתיק"), "yes": ("☂️", "מטריה")}
REL = {"high": ("●●●", "גבוהה"), "medium": ("●●○", "בינונית"), "low": ("●○○", "נמוכה")}
DAYS = ["ב'", "ג'", "ד'", "ה'", "ו'", "שבת", "א'"]
DAYS_FULL = ["שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת", "ראשון"]


def rate_key(rate):
    k = "none"
    for thr, key in RATE_KEYS:
        if rate is not None and rate >= thr:
            k = key
    return k


def chance_word(p):
    """p: 0-100"""
    if p >= 85:
        return "כמעט בטוח"
    if p >= 60:
        return "סביר"
    if p >= 35:
        return "אולי"
    if p >= 15:
        return "לא סביר"
    return "לא צפוי"


def rain_phrase(rain, on_off=False):
    w = RAIN.get(rain, RAIN["none"])[0]
    if rain != "none" and on_off:
        w += " עם הפסקות"
    return w


def day_short(dt):
    return f"{DAYS[dt.weekday()]} {dt.day}/{dt.month}"


def day_label(dt, now):
    d = (dt.date() - now.date()).days
    base = {0: "היום", 1: "מחר"}.get(d, f"יום {DAYS_FULL[dt.weekday()]}")
    return f"{base} · {day_short(dt)}"


DAYKEY = {"today": 0, "tomorrow": 1, "after": 2}


def block_day(block, now):
    return now + timedelta(days=DAYKEY.get(block.get("day"), 0))


def fmt_range(r, now):
    """'today 14:00-18:00' -> 'היום 14:00-18:00'"""
    parts = r.split()
    if len(parts) == 2 and parts[0] in DAYKEY:
        d = DAYKEY[parts[0]]
        lab = {0: "היום", 1: "מחר"}.get(d, "מחרתיים")
        return f"{lab} {parts[1]}"
    return r


def is_day(dt, lat=32.08, lon=34.78):
    """sun above the horizon (simple solar position)."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=config.TZ)
    doy = dt.timetuple().tm_yday
    hour = dt.hour + dt.minute / 60 - dt.utcoffset().total_seconds() / 3600
    decl = 23.44 * math.sin(math.radians(360 / 365 * (doy - 81)))
    solar_time = hour + lon / 15
    ha = 15 * (solar_time - 12)
    el = math.degrees(math.asin(math.sin(math.radians(lat)) * math.sin(math.radians(decl))
                                + math.cos(math.radians(lat)) * math.cos(math.radians(decl)) * math.cos(math.radians(ha))))
    return el > -0.8


def hour_icon(h, dt):
    """icon for one model hour."""
    p = h["p"]
    day = is_day(dt)
    if p >= 0.5:
        return RAIN[rate_key(max(h["mm"] or 0, 0.2))][1]
    if p >= 0.25:
        return "🌦" if day else "🌧"
    c = h.get("cloud") or 0
    if c < 30:
        return "☀️" if day else "🌙"
    if c < 75:
        return "⛅" if day else "☁️"
    return "☁️"


def daily_icon(r):
    p = r.get("p_wet")
    mm = r.get("precipitation_sum") or 0
    if p is None:
        p = 0.7 if mm >= 1 else 0.1
    if p >= 0.6:
        return "⛈" if mm >= 15 else "🌧"
    if p >= 0.3:
        return "🌦"
    code = r.get("weather_code") or 0
    return "☀️" if code <= 1 else ("⛅" if code <= 2 else "☁️")


def wear_rules(feels_min, rain_p, gust):
    layers = ["tshirt"]
    if feels_min is None:
        feels_min = 18
    if feels_min < 21:
        layers.append("sweatshirt")
    if feels_min < 9:
        layers.append("warm_coat")
    elif rain_p >= 0.4:
        layers.append("raincoat")
    elif feels_min < 15:
        layers.append("coat")
    return {"layers": layers, "neck": feels_min < 11 or (feels_min < 14 and gust >= 40),
            "gloves": feels_min < 7,
            "shoes": "rain" if rain_p >= 0.6 else ("sandals" if feels_min >= 24 and rain_p < 0.1 else "regular"),
            "umbrella": "yes" if rain_p >= 0.5 else ("maybe" if rain_p >= 0.25 else "no"), "tip": ""}


def rule_forecast(an, now):
    """Same structure as the AI forecast (subset), from models + radar only."""
    def blocks_for(outlook):
        out, cur = [], None
        for h in outlook[:36]:
            t = datetime.fromisoformat(h["t"])
            p = h["p"]
            key = "none" if p < 0.3 else rate_key(max(h["mm"] or 0, 0.2))
            on_off = 0.3 <= p < 0.7
            d = (t.date() - now.date()).days
            dk = "today" if d <= 0 else ("tomorrow" if d == 1 else "after")
            if cur and cur["rain"] == key and cur["day"] == dk:
                cur["end"] = f"{(t + timedelta(hours=1)):%H:%M}"
                cur["chance"] = max(cur["chance"], round(p * 100))
                cur["on_off"] = cur["on_off"] or on_off
            else:
                cur = {"day": dk, "start": f"{t:%H:%M}", "end": f"{(t + timedelta(hours=1)):%H:%M}",
                       "rain": key, "on_off": on_off, "chance": round(p * 100), "note": ""}
                out.append(cur)
        return out[:8]

    home = an["regions"]["dan"]["outlook"]
    ride, bus = [], []
    for h in home[:36]:
        t = datetime.fromisoformat(h["t"])
        if not 6 <= t.hour <= 22:
            continue
        d = (t.date() - now.date()).days
        dk = "today" if d <= 0 else ("tomorrow" if d == 1 else "after")
        lst = ride if h["p"] < 0.3 else bus
        if lst and lst[-1][0] == dk and lst[-1][2] == t.hour:
            lst[-1] = (dk, lst[-1][1], t.hour + 1)
        else:
            lst.append((dk, t.hour, t.hour + 1))
    fmt = lambda xs: [f"{dk} {a:02d}:00-{b % 24:02d}:00" for dk, a, b in xs]
    nxt = home[:14]
    feels = [h["feels"] for h in nxt if h["feels"] is not None]
    pmax = max((h["p"] for h in nxt), default=0)
    gust = max((h["gust"] or 0 for h in nxt), default=0)
    return {
        "now": "", "today": "", "tomorrow": "",
        "blocks": blocks_for(home),
        "bike": {"ride": fmt(ride), "bus": fmt(bus), "tip": ""},
        "wear": wear_rules(min(feels) if feels else None, pmax, gust),
        "reliability": None, "others": "",
        "jlm": {"now": "", "today": "", "tomorrow": "", "blocks": blocks_for(an["regions"]["jlm"]["outlook"]),
                "wear_tip": ""},
        "days": [], "tech": "", "_rules": True,
    }


def temps_line(outlook, hours=14):
    t = [h["temp"] for h in outlook[:hours] if h["temp"] is not None]
    f = [h["feels"] for h in outlook[:hours] if h["feels"] is not None]
    w = [h["gust"] for h in outlook[:hours] if h["gust"] is not None]
    if not t:
        return ""
    s = f"🌡 {min(t):.0f}-{max(t):.0f}° · מרגיש {min(f):.0f}-{max(f):.0f}°"
    if w and max(w) >= 35:
        s += f" · 💨 רוח עד {max(w):.0f} קמ\"ש"
    return s


def wear_items(w):
    items = [WEAR[x] for x in w.get("layers", []) if x in WEAR]
    if w.get("neck"):
        items.append(("🧣", "צעיף / חם-צוואר"))
    if w.get("gloves"):
        items.append(("🧤", "כפפות"))
    if w.get("shoes") in SHOES:
        items.append(SHOES[w["shoes"]])
    if UMB.get(w.get("umbrella", "no"), ("", ""))[0]:
        items.append(UMB[w["umbrella"]])
    return items
