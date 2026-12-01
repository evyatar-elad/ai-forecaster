"""Telegram texts: morning brief, evening outlook, rain alerts, /now."""
import html
from datetime import datetime

from . import config
from .analysis import _local

PAGE = "https://evyatar-elad.github.io/ai-forecaster/"
DAYS = ["ב'", "ג'", "ד'", "ה'", "ו'", "שבת", "א'"]
RAIN_EMOJI = {"none": "☀️", "drizzle": "🌂", "light": "🌦", "moderate": "🌧", "heavy": "⛈",
              "torrential": "⛈", "showers": "🌦"}
RAIN_HE = {"none": "יבש", "drizzle": "טפטוף", "light": "גשם קל", "moderate": "גשם",
           "heavy": "גשם חזק", "torrential": "גשם עז", "showers": "מקלחות"}
CONF_HE = {"high": "גבוהה", "medium": "בינונית", "low": "נמוכה"}
e = html.escape


def day_name(dt):
    return f"יום {DAYS[dt.weekday()]} {dt.day}/{dt.month}"


def segments(outlook, hours=24):
    """rule-based rain timeline: merge consecutive hours with the same label."""
    segs = []
    for h in outlook[:hours]:
        p = h["p"]
        if p < 0.2:
            key, lab = "none", "יבש"
        elif p < 0.5:
            key, lab = "showers", "אולי מקלחות"
        else:
            key = h.get("cls") or "light"
            key = "light" if key == "none" else key
            lab = RAIN_HE[key]
        t = datetime.fromisoformat(h["t"])
        if segs and segs[-1]["key"] == key:
            segs[-1]["end"] = t
            segs[-1]["p"] = max(segs[-1]["p"], p)
        else:
            segs.append({"key": key, "lab": lab, "start": t, "end": t, "p": p})
    return segs


def _seg_line(s):
    end = s["end"].hour + 1
    rng = f"{s['start']:%H}-{end % 24:02d}"
    pct = f" ({round(s['p'] * 100)}%)" if s["key"] != "none" else ""
    return f"{RAIN_EMOJI.get(s['key'], '')} {rng} {s['lab']}{pct}"


def _temps(outlook, hours=16):
    t = [h["temp"] for h in outlook[:hours] if h["temp"] is not None]
    f = [h["feels"] for h in outlook[:hours] if h["feels"] is not None]
    if not t:
        return ""
    return f"🌡 {min(t):.0f}-{max(t):.0f}° (מורגש {min(f):.0f}-{max(f):.0f}°)"


def region_block(reg, an, fc, short=False):
    name = config.REGIONS[reg]
    lines = [f"<b>{e(name)}</b>"]
    ai = None
    if fc:
        ai = next((r for r in fc.get("regions", []) if r["region"] == reg), None)
    rep = next(k for k, v in config.LOCATIONS.items() if v[3] == reg)
    loc = an["locations"][rep]
    rad = loc.get("radar")
    if rad and rad["raining"]:
        lines.append(f"📡 עכשיו: {e(rad['cls'])} לפי המכ\"ם")
    elif rad and rad["start"]:
        lines.append(f"📡 המכ\"ם: גשם מתקרב, צפוי בסביבות {_local(rad['start']):%H:%M}")
    if ai:
        if not short:
            lines.append(f"<b>עכשיו:</b> {e(ai['now'])}")
            lines.append(f"<b>היום:</b> {e(ai['today'])}")
            lines.append(f"<b>בלילה:</b> {e(ai['tonight'])}")
        else:
            lines.append(f"<b>מחר:</b> {e(ai['tomorrow'])}")
        for p in ai["periods"][:8]:
            pct = f" ({p['prob']}%)" if p["rain"] != "none" else ""
            lines.append(f"{RAIN_EMOJI.get(p['rain'], '')} {e(p['start'])}-{e(p['end'])} "
                         f"{e(RAIN_HE.get(p['rain'], p['rain']))}{pct} - {e(p['text'])}")
        lines.append(f"🚲 {e(ai['bike'])}")
        lines.append(f"☂️ {e(ai['walk'])}")
        lines.append(f"👕 {e(ai['clothing'])}")
    else:
        roll = an["regions"][reg]["outlook"]
        for s in segments(roll, 24 if not short else 36)[:8]:
            lines.append(_seg_line(s))
        adv = loc.get("advice") or {}
        if adv:
            lines.append(f"🚲 {e(adv['bike'])}")
            lines.append(f"☂️ {e(adv['walk'])}")
            if adv.get("clothing"):
                lines.append(f"👕 {e(adv['clothing'])}")
    tl = _temps(an["regions"][reg]["outlook"])
    if tl:
        lines.append(tl)
    return "\n".join(lines)


def brief(an, fc, now, kind="morning", regions=("dan", "jlm")):
    title = {"morning": "☀️ תחזית בוקר", "evening": "🌙 תחזית למחר", "now": "🔎 מצב עכשיו"}[kind]
    out = [f"<b>{title} - {day_name(now)}</b>"]
    if fc:
        out.append(f"<b>{e(fc['headline'])}</b>")
        if kind != "now":
            out.append(e(fc["synoptic"]))
    else:
        out.append("(בלי ניתוח AI כרגע - לפי המודלים והמכ\"ם בלבד)")
    for reg in regions:
        out.append("")
        out.append(region_block(reg, an, fc, short=(kind == "evening")))
    if fc and kind == "morning":
        out.append(f"\n<b>הימים הבאים:</b> {e(fc['next_days'])}")
        out.append(f"ודאות: {CONF_HE.get(fc['confidence'], fc['confidence'])}")
    out.append(f'\n<a href="{PAGE}">הדף המלא</a>')
    return "\n".join(out)


# ---------- alerts from radar ----------
def _starts(fut, lookahead_min):
    """first time with real rain: 2 consecutive steps >=0.3 or one >=1."""
    for i, f in enumerate(fut[: lookahead_min // 10]):
        r = f["rate"] or 0
        nxt = (fut[i + 1]["rate"] or 0) if i + 1 < len(fut) else 0
        if r >= 1.0 or (r >= 0.3 and nxt >= 0.3):
            peak = max((g["rate"] or 0) for g in fut[i:i + 6])
            return f["t"], peak
    return None, 0


def check_alerts(radar_data, state, now_ts):
    """-> list of alert lines; updates state['alerts']."""
    if not radar_data:
        return []
    regs = set(state.get("alert_regions", ["dan"]))
    st = state.setdefault("alerts", {})
    out = []
    cool = config.ALERT_COOLDOWN_MIN * 60
    for k, (name, _la, _lo, reg, _el) in config.LOCATIONS.items():
        if reg not in regs:
            continue
        loc = radar_data["locations"][k]
        s = st.setdefault(k, {"phase": "dry", "t": 0, "last_start_alert": 0, "rain_since": 0})
        now_rate = loc["past"][-1]["rate"] or 0
        prev_rate = (loc["past"][-2]["rate"] or 0) if len(loc["past"]) > 1 else 0
        raining = now_rate >= 0.3 or (now_rate >= 0.2 and prev_rate >= 0.2)
        if raining:
            if s["phase"] != "raining":
                s["phase"], s["rain_since"] = "raining", now_ts
            continue
        if s["phase"] == "raining":
            dur = (now_ts - s["rain_since"]) / 60
            s["phase"] = "dry"
            if dur >= 20:
                nxt, _ = _starts(loc["future"], 120)
                tail = (f"הגשם הבא לפי המכ\"ם בסביבות {_local(nxt):%H:%M}" if nxt
                        else "לפי המכ\"ם אין גשם בשעתיים הקרובות")
                out.append(f"✅ <b>{e(name)}</b>: הגשם נפסק. {tail}")
            continue
        t, peak = _starts(loc["future"], config.ALERT_LOOKAHEAD_MIN)
        if t and now_ts - s["last_start_alert"] > cool:
            s["last_start_alert"] = now_ts
            mins = max(5, round((t - now_ts) / 60 / 5) * 5)
            kind = RAIN_HE[_cls_key(peak)]
            out.append(f"🌧 <b>{e(name)}</b>: {kind} צפוי בעוד כ-{mins} דק' "
                       f"(בסביבות {_local(t):%H:%M})")
    return out


def _cls_key(rate):
    key = "none"
    for thr, k, _ in config.RAIN_CLASSES:
        if rate >= thr:
            key = k
    return "drizzle" if key == "none" else key
