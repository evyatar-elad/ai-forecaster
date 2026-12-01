"""Telegram texts (morning, evening, /now) and the rain alert policy.
Short, scannable, same vocabulary as the web page (render.py)."""
import html

from . import config, render as R
from .analysis import _local

PAGE = "https://evyatar-elad.github.io/ai-forecaster/"
e = html.escape
LINE = "┈┈┈┈┈┈┈┈┈┈"

COMMANDS = [  # shown in Telegram's "/" menu
    ("now", "מה קורה עכשיו ובשעות הקרובות"),
    ("alerts", "סוג ההתראות: חכמות / כל גשם / כבויות"),
    ("quiet", "בלי התראות עד מחר בבוקר"),
    ("tlv", "התראות לבית (תל אביב): הפעלה/כיבוי"),
    ("jlm", "התראות לירושלים: הפעלה/כיבוי"),
    ("ai", "ניתוח חדש עכשיו"),
    ("help", "עזרה"),
]
HELP = """שלום! אני החזאי של אביתר 🌦

<b>מה אני שולח</b>
☀️ 06:30 - תחזית להיום (בלי צליל)
🌙 20:30 - תחזית למחר (בלי צליל)
🌧 התראה כשגשם מתקרב לבית (ראו /alerts)

<b>פקודות</b> - גם בכפתור התפריט ליד שורת הכתיבה
/now - מה קורה עכשיו
/alerts - סוג ההתראות
/quiet - שקט עד הבוקר
/tlv, /jlm - התראות לבית / לירושלים
/ai - ניתוח חדש עכשיו

<b>אפשר לכתוב לי חופשי</b>, למשל:
• יוצא בעוד 20 דקות לגבעתיים באופניים, אירטב?
• מה ללבוש מחר בערב בירושלים?
• מתי הכי כדאי לחזור הביתה היום?"""

MODE_HE = {
    "smart": "🧠 חכמות: רק כשגשם מתחיל אחרי שעה וחצי יבשה, כשגשם חזק מתקרב, וכשגשם ארוך נגמר. "
             "עד 6 ביום, אף פעם לא בלילה (22:30-06:30).",
    "all": "🔔 כל גשם: לפני כל גשם ובסופו (לפחות 45 דק' בין התראות). לא בלילה.",
    "off": "🔕 כבויות. אפשר תמיד /now או לשאול אותי.",
}


def _hm(iso):
    return iso[11:16]


def radar_line(r):
    """one plain sentence from the radar view of a point (next 2 hours)."""
    if not r:
        return ""
    if r["raining"]:
        w = R.RAIN[R.rate_key(max(r["rate"], 0.2))][0]
        if r["stop"]:
            end = f", ייפסק בערך ב-{_local(r['stop']):%H:%M}"
        elif r.get("stop_model"):
            end = f", כנראה עד בערך {_hm(r['stop_model'])}"
        else:
            end = ", לפחות בשעתיים הקרובות"
        return f"יורד עכשיו {w}{end}"
    if r["start"]:
        w = R.RAIN[R.rate_key(max(r["peak"], 0.2))][0]
        end = (f", עד בערך {_local(r['stop']):%H:%M}" if r["stop"]
               else (f", כנראה עד {_hm(r['stop_model'])}" if r.get("stop_model") else ""))
        return f"{w} מתחיל סביב {_local(r['start']):%H:%M}{end}"
    return "יבש בשעתיים הקרובות"


def block_line(b):
    icon = R.RAIN.get(b["rain"], R.RAIN["none"])[1]
    if b["rain"] == "none":
        txt = "יבש"
        chance = ""
    else:
        txt = R.rain_phrase(b["rain"], b.get("on_off"))
        chance = f" · {R.chance_word(b['chance'])} ({b['chance']}%)"
    note = f"\n      <i>{e(b['note'])}</i>" if b.get("note") else ""
    return f"<code>{e(b['start'])}-{e(b['end'])}</code> {icon} {e(txt)}{chance}{note}"


def blocks_section(blocks, now, days):
    out = []
    cur = None
    for b in blocks:
        if b.get("day") not in days:
            continue
        if b["day"] != cur:
            cur = b["day"]
            out.append(f"\n<b>{R.day_label(R.block_day(b, now), now)}</b>")
        out.append(block_line(b))
    return out


def _ranges(lst, want):
    """['today 06:00-07:00','today 14:00-18:00','tomorrow 13:00-20:00'] ->
    'היום 06:00-07:00, 14:00-18:00 · מחר 13:00-20:00'"""
    by = {}
    for x in lst:
        p = x.split()
        if len(p) == 2 and p[0] in want:
            by.setdefault(p[0], []).append(p[1])
    lab = {"today": "היום", "tomorrow": "מחר", "after": "מחרתיים"}
    return " · ".join(f"{lab[d]} {', '.join(v[:4])}" for d, v in by.items())


def brief(an, fc, now, kind="morning"):
    """kind: morning | evening | now"""
    fc = fc or R.rule_forecast(an, now)
    home = an["locations"]["home"]
    out = [f"<b>🌦 החזאי של אביתר · {R.day_short(now)} {now:%H:%M}</b>"]
    if kind != "evening":
        out.append(f"🏠 <b>בבית:</b> {e(radar_line(home.get('radar')))}")
    if fc.get("_rules"):
        out.append("<i>(בלי ניתוח AI כרגע - לפי המודלים והמכ\"ם)</i>")
    days = {"morning": ("today", "tomorrow"), "now": ("today", "tomorrow"), "evening": ("tomorrow",)}[kind]
    summary = fc.get("tomorrow") if kind == "evening" else fc.get("today")
    if summary:
        out.append(f"📋 {e(summary)}")
    blocks = fc.get("blocks", [])
    if kind == "morning":
        blocks = [b for b in blocks if b.get("day") == "today"] or blocks[:4]
    elif kind == "now":
        blocks = blocks[:4]
    out += blocks_section(blocks, now, days)
    out.append(LINE)
    bike = fc.get("bike") or {}
    want = ("tomorrow",) if kind == "evening" else ("today", "tomorrow")
    ride = _ranges(bike.get("ride", []), want)
    bus = _ranges(bike.get("bus", []), want)
    out.append(f"🚲 <b>לרכוב:</b> {e(ride) if ride else 'אין זמן יבש'}")
    if bus:
        out.append(f"🚌 <b>אוטובוס:</b> {e(bus)}")
    if bike.get("tip"):
        out.append(f"💡 {e(bike['tip'])}")
    if kind != "now":
        items = R.wear_items(fc.get("wear") or {})
        out.append(" · ".join(f"{i} {e(t)}" for i, t in items))
        if (fc.get("wear") or {}).get("tip"):
            out.append(f"💡 {e(fc['wear']['tip'])}")
    tl = R.temps_line(an["regions"]["dan"]["outlook"][12:30] if kind == "evening"
                      else an["regions"]["dan"]["outlook"])
    if tl:
        out.append(tl)
    rel = fc.get("reliability")
    if rel:
        dots, word = R.REL[rel["level"]]
        out.append(f"🎯 אמינות {word} {dots} - {e(rel['text'])}")
    if fc.get("others") and kind != "evening":
        out.append(f"📍 {e(fc['others'])}")
    jlm = fc.get("jlm") or {}
    jl = jlm.get("tomorrow") if kind == "evening" else jlm.get("today")
    if jl:
        out.append(LINE)
        out.append(f"⛰ <b>ירושלים:</b> {e(jl)}")
    out.append(f'\n<a href="{PAGE}">📱 הדף המלא</a>')
    return "\n".join(out)


# ---------- alerts ----------
ALERT_POINTS = {"dan": ["home"], "jlm": ["givat_shaul", "katamon"]}
ALERT_NAME = {"dan": "בבית", "jlm": "בירושלים"}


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
    """-> list of (text, with_sound)."""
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
    for reg, keys in ALERT_POINTS.items():
        st = allst.setdefault(reg, {"wet": False, "wet_since": 0, "last_wet": 0,
                                    "last_start": 0, "last_heavy": 0, "last_any": 0})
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
        where = ALERT_NAME[reg]
        if ended:
            dur = (st["last_wet"] - st["wet_since"]) / 60
            soon = any(t - now_ts < 60 * 60 for t, _, _ in starts)
            if (mode == "all" or (dur >= 30 and not soon)) and not capped \
                    and now_ts - st["last_any"] > (45 * 60 if mode == "all" else 0):
                nxt = min((t for t, _, _ in starts), default=None)
                tail = (f"הגשם הבא סביב {_local(nxt):%H:%M}" if nxt else "יבש לפחות בשעה הקרובה")
                out.append((f"✅ הגשם נפסק {where} · {tail}", False))
                st["last_any"] = now_ts
                state["alert_count"] += 1
            continue
        if not starts or capped:
            continue
        t0, peak, k0 = min(starts)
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
        key = R.rate_key(max(peak, 0.2))
        word, icon, expl = R.RAIN[key]
        mins = max(5, round((t0 - now_ts) / 300) * 5)
        r = an["locations"][k0]["radar"] or {}
        end = (f", עד בערך {_local(r['stop']):%H:%M}" if r.get("stop")
               else (f", כנראה עד {_hm(r['stop_model'])}" if r.get("stop_model") else ""))
        out.append((f"{icon} <b>{word} {where} בעוד כ-{mins} דק'</b>\n"
                    f"סביב {_local(t0):%H:%M}{end} · {expl}", True))
    return out
