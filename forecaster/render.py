"""Shared vocabulary for Telegram and the web page: rain words, icons, chance
words, clothing, day labels. Also a rule-based forecast in the same structure
as the AI one, used when the AI is unavailable."""
import math
from datetime import datetime, timedelta

from . import config

RAIN = {  # key -> (word, icon, explanation)
    "none": ("יבש", "☀️", "לא יורד"),
    "drizzle": ("טפטוף", "💧", "בקושי מרטיב"),
    "light": ("גשם קל", "🌦️", "נרטבים לאט, מטריה מספיקה"),
    "moderate": ("גשם בינוני", "🌧️", "נרטבים תוך דקות, שלוליות"),
    "heavy": ("גשם חזק", "⛈️", "שלוליות גדולות, נעלי גשם"),
    "violent": ("גשם עז", "⛈️", "הצפות בכבישים"),
}
ORDER = ["none", "drizzle", "light", "moderate", "heavy", "violent"]
# radar/model rate (mm/h) -> key
RATE_KEYS = [(0.2, "drizzle"), (0.7, "light"), (2.5, "moderate"), (8.0, "heavy"), (25.0, "violent")]

WEAR = {
    "thermal_top": ("🎽", "גופיה תרמית"), "thermal_bottom": ("🩲", "גטקס תרמי"),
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
        return "סיכוי גבוה מאוד"
    if p >= 60:
        return "סיכוי גבוה"
    if p >= 35:
        return "סיכוי בינוני"
    if p >= 15:
        return "סיכוי נמוך"
    return "סיכוי קלוש"


def region_fc(fc, region):
    """the forecast as seen from a region: Jerusalem homes get the Jerusalem texts, hours,
    clothes, reliability and days (the Tel Aviv ones stay under the usual keys for Tel Aviv)."""
    if region == "dan" or not fc:
        return fc
    j = fc.get("jlm") or {}
    out = {**fc, "today": j.get("today", ""), "tomorrow": j.get("tomorrow", ""), "days": j.get("days") or []}
    out["wear"] = j.get("wear") or {}
    out["reliability"] = j.get("reliability")
    return out


def rel_for(fc, day):
    """reliability for 'today' / 'tomorrow' (old forecasts had one value for both)."""
    rel = (fc or {}).get("reliability")
    if not rel:
        return None
    if "level" in rel:
        return rel if day == "today" else None
    return rel.get(day)


def laundry(outlook, now):
    """When to hang laundry outside today: daylight hours with no rain, little cloud,
    not too humid. -> short line"""
    good = []
    rows = rest_of_day(outlook, now, 0)
    if now.hour >= 15:      # late: talk about tomorrow
        rows, lab = rest_of_day(outlook, now, 1), "מחר "
    else:
        lab = ""
    for h in rows:
        t = datetime.fromisoformat(h["t"]).replace(tzinfo=config.TZ)
        if not 8 <= t.hour < 16 or not is_day(t):
            continue
        ok = h["p"] < 0.2 and (h.get("cloud") or 0) < 60 and (h.get("rh") or 60) < 80
        good.append((t, ok, h))
    if not good:
        return ""
    if any(h["p"] >= 0.4 for _, _, h in good):
        return f"🧺 כביסה {lab}- לא לתלות בחוץ, צפוי גשם"
    oks = [t for t, ok, _ in good if ok]
    if len(oks) >= 3:
        return f"🧺 כביסה {lab}- טוב לתלות, {oks[0]:%H}:00-{oks[-1].hour + 1:02d}:00"
    return f"🧺 כביסה {lab}- תתייבש לאט (מעונן או לח)"


def rain_chances(hours):
    """the official timeline's rain chance per hour ('YYYY-MM-DDTHH' -> 0..1), so the sun line never
    promises sun in an hour the rows below call rainy (7/12: 'sun 07:00' next to 'light rain 75%')."""
    out = {}
    for h in hours or []:
        if h.get("show", "none") == "none":
            continue
        p = 1.0 if h.get("chance") is None else h["chance"] / 100
        t = h["t"]
        while t < h["end"]:
            k = f"{t:%Y-%m-%dT%H}"
            out[k] = max(out.get(k, 0), p)
            t = t.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    return out


def sun_laundry(hourly, now, lat=32.08, lon=34.78, chances=None):
    """One line for everyone: WHEN the sun is out today/tomorrow + whether to hang laundry
    (they go together: sun = laundry dries). Today until sunset, then only tomorrow. Summer days that are sunny all day stay short.
    -> '☀️ היום שמש 10:00-12:00 · מחר שמש כל היום. 🧺 כביסה היום: אפשר לתלות'"""
    def day_info(day):
        rows = rest_of_day(hourly or [], now, day)
        light, sunny, rainy, humid, clear = [], [], False, [], []
        for h in rows:
            t = datetime.fromisoformat(h["t"]).replace(tzinfo=config.TZ)
            if not is_day(t + timedelta(minutes=30), lat, lon):
                continue
            light.append(t)
            h = dict(h, p=max(h.get("p") or 0, (chances or {}).get(h["t"][:13], 0)))
            rainy = rainy or (h.get("p") or 0) >= 0.4
            # up to 75% cloud the sun still comes out between the clouds (7/12: the forecaster said
            # "sun between clouds" for 55-70% while the page showed only one sunny hour)
            if (h.get("cloud") or 0) < 75 and (h.get("p") or 0) < 0.3:
                sunny.append(t)
                clear.append((h.get("cloud") or 0) < 40)
                humid.append((h.get("rh") or 60) >= 85)
        if not light:
            return None
        between = sunny and sum(clear) < len(clear) / 2      # mostly partly cloudy
        if not sunny:
            txt = "כמעט בלי שמש"
        elif len(sunny) == len(light) and len(light) >= 4:
            txt = "כל היום" + (" (בין עננים)" if between else "")
        else:
            out, a, b = [], sunny[0], sunny[0]
            for t in sunny[1:]:
                if t - b == timedelta(hours=1):
                    b = t
                else:
                    out.append((a, b)); a = b = t
            out.append((a, b))
            txt = ", ".join(f"{x:%H}:00-{y.hour + 1:02d}:00" for x, y in out) + (" (בין עננים)" if between else "")
        if rainy:
            dry = "לא לתלות בחוץ, צפוי גשם"
        elif len(sunny) >= 3 and not all(humid):
            dry = "אפשר לתלות"
        else:
            dry = "תתייבש לאט (מעט שמש)"
        return txt, dry, bool(sunny)
    after_sunset = now.hour >= 12 and not is_day(now, lat, lon)
    today = None if after_sunset else day_info(0)
    tom = day_info(1)
    shown = [x for x in (today, tom) if x]
    if shown and all(x[0] == "כל היום" and x[1] == "אפשר לתלות" for x in shown):
        return ""          # summer: sun all day and laundry fine - nothing worth saying
    def part(lab, info):
        return f"{lab} {info[0]}" if info[0] == "כמעט בלי שמש" else f"{lab} שמש {info[0]}"
    parts = ([part("היום", today)] if today else []) + ([part("מחר", tom)] if tom else [])
    if not parts:
        return ""
    icon = "☀️" if (today and today[2]) or (not today and tom and tom[2]) else "☁️"
    line = f"{icon} " + " · ".join(parts)
    if today:                 # today until sunset, then tomorrow
        line += f". 🧺 כביסה היום: {today[1]}"
    elif tom:
        line += f". 🧺 כביסה מחר: {tom[1]}"
    return line


def umbrella_word(p):
    """umbrella only (no riding advice) - for Telegram lines."""
    if p >= 60:
        return "☂️ מטריה"
    if p >= 30:
        return "🌂 מטריה בתיק"
    return ""


def chance_action(p, rain="light"):
    """what to do with this chance of rain (research: say what it means for you)."""
    heavy = rain in ("moderate", "heavy", "violent")
    if p >= 60:
        return "עדיף אוטובוס, מטריה" if heavy else "לא לרכוב, מטריה"
    if p >= 30:
        return "מטריה בתיק"
    return "כנראה לא צריך מטריה"


def wind_word(gust):
    """plain meaning of the strongest gusts (km/h) for an e-bike rider."""
    if gust is None or gust < 20:
        return "רוח חלשה"
    if gust < 35:
        return "רוח ערה"
    if gust < 50:
        return "רוח חזקה, מורגשת ברכיבה"
    if gust < 70:
        return "רוח חזקה מאוד, רכיבה לא נעימה"
    return "סערה - לא לרכוב"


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
        return "🌦️" if day else "🌧️"
    c = h.get("cloud") or 0
    if c < 30:
        return "☀️" if day else "🌙"
    if c < 75:
        return "⛅️" if day else "☁️"
    return "☁️"


def daily_icon(r):
    """one icon per day that agrees with the numbers: rain chance first, then clouds."""
    p = r.get("p_wet")
    mm = r.get("precipitation_sum") or 0
    if p is None:
        p = 0.7 if mm >= 1 else 0.1
    if p >= 0.7:
        return "⛈️" if mm >= 15 or (r.get("weather_code") or 0) >= 95 else "🌧️"
    if p >= 0.5:
        return "🌦️"
    # below 50% it will most likely NOT rain: show the sky (the chance is printed next to it)
    cloud = r.get("cloud_cover_mean")
    if cloud is None:                       # older data: fall back to the weather code
        code = r.get("weather_code") or 0
        return "☀️" if code <= 1 else ("🌤️" if code <= 2 else "☁️")
    return "☀️" if cloud < 25 else "🌤️" if cloud < 50 else "⛅️" if cloud < 80 else "☁️"

def wear_rules(feels_min, rain_p, gust):
    if feels_min is None:
        feels_min = 18
    layers = []
    if feels_min < 6 or (feels_min < 9 and gust >= 40):
        layers += ["thermal_top", "thermal_bottom"]
    elif feels_min < 9:
        layers.append("thermal_top")
    layers.append("tshirt")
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
    """Fallback when the AI is unavailable: the timeline uses the models for
    every hour; only the clothing comes from simple rules."""
    def wear_at(key):
        # the rest of today, until midnight
        nxt = [h for h in an["locations"][key]["outlook"] if h["t"][:10] == now.strftime("%Y-%m-%d")] \
            or an["locations"][key]["outlook"][:1]
        feels = [x for x in (ride_feels(h) for h in nxt) if x is not None]
        pmax = max((h["p"] for h in nxt), default=0)
        gust = max((h["gust"] or 0 for h in nxt), default=0)
        return wear_rules(min(feels) if feels else None, pmax, gust)
    return {"today": "", "tomorrow": "", "hours": [], "bike_tip": "",
            "wear": wear_at("home"),
            "reliability": None, "others": "",
            "jlm": {"today": "", "tomorrow": "", "hours": [], "wear": wear_at("katamon"), "reliability": None, "days": []},
            "days": [], "tech": "", "_rules": True}


def wear_tomorrow(an, key, now):
    """clothes for tomorrow (00:00-24:00), for the evening message about tomorrow."""
    day = (now + timedelta(days=1)).strftime("%Y-%m-%d")
    hrs = [h for h in an["locations"][key]["outlook"] if h["t"][:10] == day]
    if not hrs:
        return {}
    feels = [x for x in (ride_feels(h) for h in hrs) if x is not None]
    return wear_rules(min(feels) if feels else None, max(h["p"] for h in hrs),
                      max((h["gust"] or 0) for h in hrs))


def temps_line(outlook, hours=14):
    t = [h["temp"] for h in outlook[:hours] if h["temp"] is not None]
    f = [h["feels"] for h in outlook[:hours] if h["feels"] is not None]
    w = [h["gust"] for h in outlook[:hours] if h["gust"] is not None]
    if not t:
        return ""
    rng = lambda a, b: f"{a:.0f}°" if round(a) == round(b) else f"{a:.0f}-{b:.0f}°"
    s = f"🌡 {rng(min(t), max(t))} · מרגיש {rng(min(f), max(f))}"
    if w and max(w) >= 20:
        s += f" · 💨 {wind_word(max(w))} (עד {max(w):.0f} קמ\"ש)"
    return s


def rest_of_day(outlook, now, day=0):
    """hourly rows of one calendar day (today: from now on)."""
    out = []
    for h in outlook:
        t = datetime.fromisoformat(h["t"]).replace(tzinfo=config.TZ)
        if (t.date() - now.date()).days == day and (day or t >= now.replace(minute=0, second=0, microsecond=0)):
            out.append(h)
    return out


def wear_for_day(w, hours, now):
    """clothes are for the rest of today, until midnight (then the new day). Shoes and
    umbrella cover all of it: nobody knows when the person comes back, so a dry break
    must not turn rain shoes into regular ones. Only upgrades.
    hours: timeline rows (t, end, show, chance; radar rows have chance None = seen)."""
    w = dict(w or {})
    peak = 0
    for h in hours or []:
        if h["t"].date() != now.date() or h.get("show", "none") == "none":
            continue
        peak = max(peak, 100 if h.get("chance") is None else h["chance"])
    if peak >= 50:
        w["shoes"] = "rain"
        w["umbrella"] = "yes"
    elif peak >= 30 and w.get("umbrella", "no") == "no":
        w["umbrella"] = "maybe"
    return w


PARTS = [("בבוקר", 6, 11), ("בצהריים", 11, 16), ("בערב", 16, 23)]
RIDE_KMH = 20          # an e-bike makes its own wind


def ride_feels(h):
    """21/12: how cold it feels on the bike: wind chill (NWS) with at least the riding wind,
    up to 16 degrees (above that the riding wind barely matters). Replaces the models'
    apparent temperature for the clothes, which sat ~3 degrees under the air even in still
    air and put thermals and gloves on a 9-19 degree sunny day."""
    t = h.get("temp")
    if t is None:
        return h.get("feels")
    if t > 16:
        return h.get("feels", t)
    v = max(h.get("wind") or 0, RIDE_KMH) ** 0.16
    return round(min(t, 13.12 + 0.6215 * t - 11.37 * v + 0.3965 * t * v), 1)


def rain_hours(hours, day):
    """31/12: hours of `day` in which the timeline shows rain: seen by the radar, or 50%+ in the
    forecast (as for shoes and umbrella). -> ({hour}, {the ones the radar sees})"""
    wet, seen = set(), set()
    for h in hours or []:
        if h.get("show", "none") == "none" or (h.get("chance") is not None and h["chance"] < 50):
            continue
        t = h["t"].replace(minute=0, second=0, microsecond=0)
        while t < h["end"]:
            if t.strftime("%Y-%m-%d") == day:
                wet.add(t.hour)
                if h.get("chance") is None:
                    seen.add(t.hour)
            t += timedelta(hours=1)
    return wet, seen


def with_raincoat(w):
    """the same clothes, ready for rain (a winter coat is enough)."""
    la = list(w.get("layers") or [])
    if "warm_coat" in la or "raincoat" in la:
        return w
    return dict(w, layers=["raincoat" if x == "coat" else x for x in la] + ([] if "coat" in la else ["raincoat"]))


def wear_parts(outlook, day, now, wet=()):
    """21/12: clothes by part of the day, only for the hours one is out (06-23), not the night.
    The evening message used the coldest hour of 00-24 (05:00!) and dressed a sunny 9-19 day in
    thermals and gloves. -> [(label, wear)] with equal parts merged ("בבוקר ובערב"), or one item
    when the whole day dresses the same. day: "YYYY-MM-DD"; today skips parts already over."""
    groups = []
    for label, a, b in PARTS:
        if day == now.strftime("%Y-%m-%d") and b <= now.hour:
            continue
        hrs = [h for h in outlook if h["t"][:10] == day and a <= int(h["t"][11:13]) < b]
        f = [x for x in (ride_feels(h) for h in hrs) if x is not None]
        if not f:
            continue
        w = wear_rules(min(f), max(h["p"] for h in hrs), max((h["gust"] or 0) for h in hrs))
        if any(a <= x < b or (b == 23 and x == 23) for x in wet):
            w = with_raincoat(w)
        sig = (tuple(w["layers"]), w["neck"], w["gloves"])
        for g in groups:
            if g[0] == sig:
                g[1].append(label)
                break
        else:
            groups.append([sig, [label], w])
    return [(" ו".join(labels), w) for _sig, labels, w in groups]


def layer_items(w):
    items = [WEAR[x] for x in w.get("layers", []) if x in WEAR]
    if w.get("neck"):
        items.append(("🧣", "צעיף / חם-צוואר"))
    if w.get("gloves"):
        items.append(("🧤", "כפפות"))
    return items


def foot_items(w):
    items = []
    if w.get("shoes") in SHOES:
        items.append(SHOES[w["shoes"]])
    if UMB.get(w.get("umbrella", "no"), ("", ""))[0]:
        items.append(UMB[w["umbrella"]])
    return items


COATS = ["warm_coat", "raincoat", "coat"]      # one a day: nobody takes two


def wear_split(outlook, day, now, whole, keep_whole=False, hours=None):
    """-> [(label or "", [(icon, text)])]. 30/12: every item is written once: what fits the whole day
    (with shoes and umbrella, from `whole`), then only what to ADD in some part of it ("להוסיף בערב").
    One coat for the day: the winter coat before the raincoat before the plain one.
    The day dresses the same -> one row without a label: its layers, or the whole-day set as it was
    when keep_whole (the forecaster's own clothes for today).
    hours: the timeline; rain in it means a raincoat even when the models give it a low chance (31/12).
    Rain the radar sees before 06:00 is for whoever is out now: "להוסיף בלילה"."""
    wet, seen = rain_hours(hours, day)
    parts = [(lab.split(" ו"), dict(w, layers=list(w["layers"]))) for lab, w in wear_parts(outlook, day, now, wet)]
    if not parts:
        return [("", wear_items(with_raincoat(whole) if wet else whole))]
    if any(x >= PARTS[0][1] for x in wet):
        whole = with_raincoat(whole)
    night = any(x < PARTS[0][1] for x in seen)
    if len(parts) == 1 and night:
        own = whole if keep_whole else parts[0][1]
        if with_raincoat(own) is not own:
            base = wear_items(whole) if keep_whole else layer_items(own) + foot_items(whole)
            if WEAR["coat"] in base:             # one coat a day: the raincoat instead
                return [("", [WEAR["raincoat"] if it == WEAR["coat"] else it for it in base])]
            return [("כל היום", base), ("להוסיף בלילה", [WEAR["raincoat"]])]
    if len(parts) == 1:
        return [("", wear_items(whole) if keep_whole else layer_items(parts[0][1]) + foot_items(whole))]
    best = next((c for c in COATS if any(c in w["layers"] for _l, w in parts)), None)
    if night and best in (None, "coat"):
        best = "raincoat"
    where = {}                                   # item -> the parts of the day that need it
    for labs, w in parts:
        w["layers"] = [best if x in COATS else x for x in w["layers"]]
        for it in layer_items(w):
            where.setdefault(it, set()).update(labs)
    order = ["בלילה"] + [lab for lab, _a, _b in PARTS]
    every = {lab for labs, _w in parts for lab in labs}
    pos = [WEAR[x] for x in ("thermal_top", "thermal_bottom", "tshirt", "sweatshirt", "coat", "raincoat", "warm_coat")]
    if night and where.get(WEAR[best]) != every:
        where.setdefault(WEAR[best], set()).add("בלילה")
    items = sorted(where, key=lambda it: pos.index(it) if it in pos else len(pos))     # stable: scarf, gloves last
    base = [it for it in items if where[it] == every] + foot_items(whole)
    adds = {}
    for it in items:
        if where[it] != every:
            adds.setdefault(tuple(x for x in order if x in where[it]), []).append(it)
    if not adds:
        return [("", wear_items(whole) if keep_whole else base)]
    rows = [("כל היום", base)]
    for labs in sorted(adds, key=lambda k: (order.index(k[0]), -len(k))):
        rows.append(("להוסיף " + " ו".join(filter(None, (", ".join(labs[:-1]), labs[-1]))), adds[labs]))
    return rows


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
