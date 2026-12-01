"""Telegram texts (morning brief, evening outlook, /now) and the rain alert policy."""
import html

from . import config
from .analysis import _local, episodes

PAGE = "https://evyatar-elad.github.io/ai-forecaster/"
DAYS = ["ב'", "ג'", "ד'", "ה'", "ו'", "שבת", "א'"]
RAIN_EMOJI = {"none": "☀️", "drizzle": "🌂", "light": "🌦", "moderate": "🌧", "heavy": "⛈",
              "torrential": "⛈", "showers": "🌦"}
RAIN_HE = {"none": "יבש", "drizzle": "טפטוף", "light": "גשם קל", "moderate": "גשם",
           "heavy": "גשם חזק", "torrential": "גשם עז", "showers": "ממטרים לסירוגין"}
CONF_HE = {"high": "גבוהה", "medium": "בינונית", "low": "נמוכה"}
e = html.escape

COMMANDS = [  # shown in Telegram's "/" menu
    ("now", "מצב ותחזית עכשיו"),
    ("alerts", "סוג ההתראות: חכמות / כל ממטר / כבויות"),
    ("quiet", "בלי התראות עד מחר בבוקר"),
    ("tlv", "התראות לגוש דן: הפעלה/כיבוי"),
    ("jlm", "התראות לירושלים: הפעלה/כיבוי"),
    ("ai", "ניתוח חדש עכשיו"),
    ("help", "עזרה"),
]
HELP = """שלום! אני החזאי האישי שלך.

<b>מה אני שולח:</b>
☀️ 06:30 תחזית להיום (בלי צליל)
🌙 20:30 תחזית למחר (בלי צליל)
🌧 התראות גשם לפי המכ"ם (ראו /alerts)

<b>פקודות</b> (גם בכפתור "/" או בתפריט ליד שורת הכתיבה):
/now - מצב ותחזית עכשיו
/alerts - סוג ההתראות
/quiet - בלי התראות עד מחר בבוקר
/tlv, /jlm - התראות לגוש דן / ירושלים
/ai - ניתוח חדש עכשיו

<b>אפשר גם לכתוב לי חופשי</b>, למשל:
"אני יוצא בעוד 20 דקות לגבעתיים באופניים, אירטב?"
"מה ללבוש מחר בערב בירושלים?"
"מתי הכי כדאי לחזור הביתה היום?\""""

MODE_HE = {
    "smart": "חכמות: רק כשגשם מתחיל אחרי הפסקה של שעה וחצי לפחות, כשמגיע גשם חזק, "
             "וכשגשם ארוך נגמר. עד 6 ביום, בלי התראות בלילה (22:30-06:30).",
    "all": "כל ממטר: התראה לפני כל ממטר ובסוף כל גשם (בהפרש של 45 דק' לפחות). בלי התראות בלילה.",
    "off": "כבויות. אפשר תמיד לשאול /now או לכתוב לי שאלה.",
}


def day_name(dt):
    return f"יום {DAYS[dt.weekday()]} {dt.day}/{dt.month}"


def _hm(iso):
    return iso[11:16]


def _temps(outlook, hours=16):
    t = [h["temp"] for h in outlook[:hours] if h["temp"] is not None]
    f = [h["feels"] for h in outlook[:hours] if h["feels"] is not None]
    if not t:
        return ""
    return f"🌡 {min(t):.0f}-{max(t):.0f}° (מרגיש כמו {min(f):.0f}-{max(f):.0f}°)"


def radar_line(r):
    """plain line from the radar view of a point."""
    if not r:
        return ""
    if r["raining"]:
        if r["stop"]:
            end = f"צפוי להיפסק בסביבות {_local(r['stop']):%H:%M}"
        elif r.get("stop_model"):
            end = f"כנראה נמשך עד בסביבות {_hm(r['stop_model'])}"
        else:
            end = "נמשך לפחות שעתיים"
        return f"יורד עכשיו {r['cls']}, {end}"
    if r["start"]:
        end = (f" עד {_local(r['stop']):%H:%M}" if r["stop"]
               else (f", כנראה עד {_hm(r['stop_model'])}" if r.get("stop_model") else ""))
        return f"{r['peak_cls'] or 'גשם'} מתחיל בסביבות {_local(r['start']):%H:%M}{end}"
    return "יבש בשעתיים הקרובות"


def _episodes_lines(outlook, hours):
    out = []
    for ep in episodes(outlook, hours)[:6]:
        kind = "ממטרים לסירוגין" if ep["showery"] else ep["cls"]
        strong = " (לפעמים חזק)" if ep["heavy"] >= 0.15 else ""
        out.append(f"🌧 {_hm(ep['start'])}-{(int(ep['end'][11:13]) + 1) % 24:02d}:00 "
                   f"{kind}{strong}, {round(ep['p'] * 100)}%")
    return out or ["☀️ בלי גשם צפוי"]


def region_block(reg, an, fc, kind):
    lines = [f"<b>{e(config.REGIONS[reg])}</b>"]
    ai = next((r for r in (fc or {}).get("regions", []) if r["region"] == reg), None)
    rep = next(k for k, v in config.LOCATIONS.items() if v[3] == reg)
    loc = an["locations"][rep]
    rl = radar_line(loc.get("radar"))
    if rl and kind != "evening":
        lines.append(f"📡 {e(rl)}")
    if ai:
        if kind == "evening":
            lines.append(e(ai["tomorrow"]))
        elif kind == "now":
            lines.append(e(ai["now"]))
        else:
            lines.append(e(ai["today"]))
        for p in ai["periods"][:7]:
            pct = f" ({p['prob']}%)" if p["rain"] != "none" else ""
            lines.append(f"{RAIN_EMOJI.get(p['rain'], '')} <b>{e(p['start'])}-{e(p['end'])}</b>{pct} {e(p['text'])}")
        lines.append(f"🚲 {e(ai['bike'])}")
        lines.append(f"☂️ {e(ai['walk'])}")
        lines.append(f"👕 {e(ai['clothing'])}")
    else:
        lines += _episodes_lines(an["regions"][reg]["outlook"], 36 if kind == "evening" else 24)
        adv = loc.get("advice") or {}
        for icon, key in (("🚲", "bike"), ("☂️", "walk"), ("👕", "clothing")):
            if adv.get(key):
                lines.append(f"{icon} {e(adv[key])}")
    tl = _temps(an["regions"][reg]["outlook"])
    if tl:
        lines.append(tl)
    return "\n".join(lines)


def brief(an, fc, now, kind="morning", regions=("dan", "jlm")):
    title = {"morning": "☀️ תחזית להיום", "evening": "🌙 תחזית למחר", "now": "🔎 עכשיו"}[kind]
    out = [f"<b>{title} - {day_name(now)} {now:%H:%M}</b>"]
    if fc:
        out.append(f"<b>{e(fc['headline'])}</b>")
        if kind != "now":
            out.append(e(fc["why"]))
    else:
        out.append("(בלי ניתוח AI כרגע - לפי המודלים והמכ\"ם בלבד)")
    for reg in regions:
        out.append("")
        out.append(region_block(reg, an, fc, kind))
    if fc and kind != "now":
        out.append(f"\n<b>הימים הבאים:</b> {e(fc['next_days'])}")
        out.append(f"ודאות {CONF_HE.get(fc['confidence'], '')}: {e(fc['confidence_text'])}")
    out.append(f'\n<a href="{PAGE}">הדף המלא עם מכ"ם</a>')
    return "\n".join(out)


# ---------- alerts ----------
def _starts(fut, lookahead_min):
    """first time with real rain: 2 consecutive steps >=0.3 or one >=1."""
    for i, f in enumerate(fut[: lookahead_min // 10]):
        r = f["rate"] or 0
        nxt = (fut[i + 1]["rate"] or 0) if i + 1 < len(fut) else 0
        if r >= 1.0 or (r >= 0.3 and nxt >= 0.3):
            peak = max((g["rate"] or 0) for g in fut[i:i + 6])
            return f["t"], peak
    return None, 0


def quiet_hours(now):
    hm = now.hour * 60 + now.minute
    return hm >= 22 * 60 + 30 or hm < 6 * 60 + 30


def check_alerts(radar_data, an, state, now):
    """Region-level rain alerts. -> list of (text, with_sound)."""
    if not radar_data:
        return []
    now_ts = int(now.timestamp())
    mode = state.get("alert_mode", "smart")
    if state.get("quiet_until", 0) > now_ts:
        mode = "off"
    today = now.strftime("%Y-%m-%d")
    if state.get("alert_day") != today:
        state["alert_day"], state["alert_count"] = today, 0
    regs = set(state.get("alert_regions", ["dan"]))
    allst = state.setdefault("alerts_reg", {})
    out = []
    for reg in config.REGIONS:
        st = allst.setdefault(reg, {"wet": False, "wet_since": 0, "last_wet": 0,
                                    "last_start": 0, "last_heavy": 0, "last_any": 0})
        keys = [k for k, v in config.LOCATIONS.items() if v[3] == reg]
        wet_now, starts = False, []
        for k in keys:
            loc = radar_data["locations"][k]
            r0 = loc["past"][-1]["rate"] or 0
            r1 = (loc["past"][-2]["rate"] or 0) if len(loc["past"]) > 1 else 0
            if r0 >= 0.3 or (r0 >= 0.2 and r1 >= 0.2):
                wet_now = True
            else:
                t, peak = _starts(loc["future"], config.ALERT_LOOKAHEAD_MIN)
                if t:
                    starts.append((t, peak, k))
        # state machine (always updated, even when alerts are off)
        if wet_now:
            if not st["wet"]:
                st["wet"], st["wet_since"] = True, now_ts
            st["last_wet"] = now_ts
            continue
        ended = st["wet"]
        st["wet"] = False
        if reg not in regs or mode == "off" or quiet_hours(now):
            continue
        capped = mode == "smart" and state["alert_count"] >= 6
        if ended:
            dur = (st["last_wet"] - st["wet_since"]) / 60
            soon = any(t - now_ts < 60 * 60 for t, _, _ in starts)
            if (mode == "all" or (dur >= 30 and not soon)) and not capped \
                    and now_ts - st["last_any"] > (45 * 60 if mode == "all" else 0):
                nxt = min((t for t, _, _ in starts), default=None)
                tail = (f"הגשם הבא בסביבות {_local(nxt):%H:%M}" if nxt
                        else "לפי המכ\"ם יבש לפחות בשעה-שעתיים הקרובות")
                out.append((f"✅ <b>{e(config.REGIONS[reg])}</b>: הגשם נפסק. {tail}", False))
                st["last_any"] = now_ts
                state["alert_count"] += 1
            continue
        if not starts or capped:
            continue
        t0 = min(t for t, _, _ in starts)
        peak = max(p for _, p, _ in starts)
        heavy = peak >= 8
        gap = now_ts - st["last_wet"] if st["last_wet"] else 10 ** 9
        if mode == "all":
            send = now_ts - st["last_any"] > 45 * 60
        else:
            send = ((gap >= 90 * 60 and now_ts - st["last_start"] > 90 * 60)
                    or (heavy and now_ts - st["last_heavy"] > 60 * 60))
        if not send:
            continue
        st["last_start"] = st["last_any"] = now_ts
        if heavy:
            st["last_heavy"] = now_ts
        state["alert_count"] += 1
        parts = []
        for t, p, k in sorted(starts):
            r = an["locations"][k]["radar"] or {}
            end = (f"-{_local(r['stop']):%H:%M}" if r.get("stop")
                   else (f", כנראה עד {_hm(r['stop_model'])}" if r.get("stop_model") else ""))
            parts.append(f"{e(config.LOCATIONS[k][0])}: {_local(t):%H:%M}{end}")
        mins = max(5, round((t0 - now_ts) / 300) * 5)
        kind = "⛈ גשם חזק" if heavy else "🌧 " + ("גשם" if peak >= 2.5 else "גשם קל" if peak >= 0.7 else "טפטוף")
        out.append((f"{kind} בעוד כ-{mins} דק' - <b>{e(config.REGIONS[reg])}</b>\n" + "\n".join(parts), True))
    return out
