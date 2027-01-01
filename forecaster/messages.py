"""Telegram texts (morning, evening, /now) and the rain alert policy.
Short, scannable, same vocabulary as the web page (render.py)."""
import html

from datetime import datetime, timedelta

from . import config, render as R, timeline as T
from .analysis import _local

PAGE = "https://weather.evyatar-elad.com/"
e = html.escape
LINE = "┈┈┈┈┈┈┈┈┈┈"

COMMANDS = [  # shown in Telegram's "/" menu
    ("now", "מה קורה עכשיו ובשעות הקרובות"),
    ("makam", "תמונת מכ\"ם מעל הבית: עכשיו, בעוד חצי שעה ובעוד שעה"),
    ("alerts", "סוג ההתראות: חכמות / כל גשם / כבויות"),
    ("quiet", "בלי התראות עד מחר בבוקר"),
    ("tlv", "התראות גשם למרכז ת\"א: הפעלה/כיבוי"),
    ("jlm", "ירושלים בתחזיות ובהתראות: הפעלה/כיבוי"),
    ("more", "גבעתיים ואור יהודה בתחזיות: הפעלה/כיבוי"),
    ("site", "קישור אישי לאתר (עם צ'ט)"),
    ("ai", "ניתוח חדש עכשיו"),
    ("help", "עזרה"),
]
HELP = """שלום! אני החזאי של אביתר 🌦️

<b>מה אני שולח</b>
☀️ 06:30 - תחזית להיום (בלי צליל)
🌙 20:30 - תחזית למחר (בלי צליל)
🌧️ התראה כשגשם מתקרב למרכז ת"א (ראו /alerts)

<b>פקודות</b> - גם בכפתור התפריט ליד שורת הכתיבה
/now - מה קורה עכשיו
/makam - תמונת מכ"ם מעל הבית (עכשיו, +30, +60 דק')
/alerts - סוג ההתראות
/quiet - שקט עד הבוקר
/tlv - התראות למרכז ת"א
/jlm - ירושלים בתחזיות ובהתראות
/more - גבעתיים ואור יהודה בתחזיות
/ai - ניתוח חדש עכשיו
/site - קישור אישי לאתר (עם צ'ט)
/users - החברים בבוט

<b>אפשר לכתוב לי חופשי</b>, למשל:
• יוצא בעוד 20 דקות לגבעתיים באופניים, אירטב?
• מה ללבוש מחר בערב בירושלים?
• מתי הכי כדאי לחזור הביתה היום?"""

FRIEND_HELP = """זה החזאי האישי של אביתר 🌦️
☀️ 06:30 תחזית להיום ו-🌙 20:30 למחר (בשקט)
🌧️ התראה כשגשם מתקרב לבית שלך

/now - מה קורה עכשיו
/makam - תמונת מכ"ם מעל הבית (עכשיו, +30, +60 דק')
/alerts - התראות גשם: הפעלה/כיבוי
/quiet - שקט עד הבוקר
/place - לשנות את המיקום של הבית
/site - קישור אישי לאתר (עם צ'ט והגדרות)

אפשר גם לשאול אותי חופשי (עד 3 שאלות ביום), למשל: "מתי כדאי לצאת לטיול היום?\""""

MODE_HE = {
    "smart": "🧠 חכמות: רק כשגשם מתחיל אחרי שעה וחצי יבשה, כשגשם חזק מתקרב, וכשגשם ארוך נגמר. "
             "עד 6 ביום, אף פעם לא בלילה (22:30-06:30).",
    "all": "🔔 כל גשם: לפני כל גשם ובסופו (לפחות 45 דק' בין התראות). לא בלילה.",
    "off": "🔕 כבויות. אפשר תמיד /now או לשאול אותי.",
}


def _hm(iso):
    return iso[11:16]


def seg_line(sg, now):
    icon = R.RAIN[sg["show"]][1] if sg["show"] != "none" else R.RAIN["none"][1]
    a = "עכשיו" if sg["start"] <= now else f"{sg['start']:%H:%M}"
    b = "24:00" if sg["end"].hour == 0 and sg["end"].minute == 0 else f"{sg['end']:%H:%M}"
    extra = " · 📡" if sg["radar"] and sg["show"] != "none" else (
        f" · {T.chance_text(sg['chance'])}" + (f" · {R.umbrella_word(sg['chance'])}" if R.umbrella_word(sg['chance']) else "")
        if sg["show"] != "none" and sg["chance"] is not None else "")
    note = f"\n      <i>{e(' · '.join(sg['notes']))}</i>" if sg["notes"] else ""
    return f"<code>{a}-{b}</code> {icon} {e(T.seg_text(sg))}{extra}{note}"


def report_from_text(text):
    """'it rains hard here' / 'it is dry' in free text -> report kind, else None."""
    import re
    t = text.strip()
    if len(t) > 80 or "?" in t:
        return None
    if re.search(r"(לא יורד|הפסיק|נפסק|יבש (פה|אצלי|עכשיו)|אין גשם)", t):
        return "dry"
    if re.search(r"(גשם חזק|ברד|שוטף|מבול|יורד חזק|נשפך)", t):
        return "heavy"
    if re.search(r"(יורד גשם|מטפטף|טפטוף|יורד (פה|אצלי|עכשיו)|מתחיל לרדת)", t):
        return "light"
    return None


def now_box(an, fc, now, key="home"):
    """the hero's live lines for the site (fetched every minute, so the page is never
    staler than the bot): headline + radar line + forecast line, same as the page."""
    fc = fc or R.rule_forecast(an, now)
    region = config.LOCATIONS[key][3] if key in config.LOCATIONS else "dan"
    fc = R.region_fc(fc, region)
    hours = T.build(an, fc, now, loc=key, region=region)
    sm = T.summary(hours, an["locations"][key].get("radar"), now, days=(an.get("days") or {}).get(region))
    return {"t": int(now.timestamp()), "head": sm["head"], "radar": sm["radar"], "fc": sm["fc"],
            "exp": sm.get("exp", 0)}


def timeline_text(an, fc, now, key="home"):
    """plain-text official timeline (what the page shows), for the Q&A model: the person's place,
    then the other city too (a question about Jerusalem was answered from Tel Aviv's timeline)."""
    region = config.LOCATIONS[key][3] if key in config.LOCATIONS else "dan"
    out = [_timeline_text(an, fc, now, key, region)]
    for reg, k in config.REGION_REP.items():
        if reg != region and (an["locations"].get(k) or {}).get("outlook"):
            out.append(_timeline_text(an, fc, now, k, reg))
    return "\n\n".join(out)


def _timeline_text(an, fc, now, key, region):
    import re
    fc = R.region_fc(fc or R.rule_forecast(an, now), region)
    hours = T.build(an, fc, now, loc=key, region=region)
    days = (an.get("days") or {}).get(region)
    sm = T.summary(hours, an["locations"][key].get("radar"), now, days=days)
    nxt = T.next_rain_line(hours, now, days)
    lines = [f"עכשיו ({now:%H:%M}): {sm['head']}", sm["radar"], "" if nxt and "הגשם הבא" in sm["fc"] else sm["fc"], nxt]
    for sg in T.segments(hours):
        lines.append(re.sub(r"<[^>]+>", "", seg_line(sg, now)).replace("&quot;", '"'))
    ok, no = T.windows_text(T.ride_windows(hours, 0, now))
    lines.insert(0, f"המקום: {config.LOCATIONS[key][0].removeprefix('בית - ')}")
    lines.append(f"רכיבה היום: {', '.join(ok) or 'אין'}; אוטובוס: {', '.join(no) or '-'}")
    return "\n".join(x for x in lines if x)


def brief(an, fc, now, kind="morning", ims=None, show_jlm=False, show_more=False, ai_t=0,
          key="home", title="מרכז ת\"א", page=PAGE):
    """kind: morning | evening | now. Everything comes from timeline.build for place `key`."""
    fc = fc or R.rule_forecast(an, now)
    region = config.LOCATIONS[key][3] if key in config.LOCATIONS else "dan"
    fc = R.region_fc(fc, region)
    hours = T.build(an, fc, now, loc=key, region=region)
    loc = an["locations"][key]
    out = [f"<b>🌦️ {e(title)} · {R.day_short(now)} {now:%H:%M}</b>"]
    if fc.get("_rules"):
        out.append("<i>(בלי ניתוח AI כרגע - לפי המודלים והמכ\"ם)</i>")
    if kind != "evening":
        sm = T.summary(hours, loc.get("radar"), now, days=(an.get("days") or {}).get(region))
        out.append(f"<b>{e(sm['head'])}</b>")
        for line in (sm["radar"], sm["fc"]):
            if line:
                out.append(e(line))
    ai_fresh = not fc.get("_rules") and now.timestamp() - ai_t < 3 * 3600
    if kind == "morning" and ai_fresh and fc.get("today"):
        out.append(f"📋 {e(fc['today'])}")
    if kind == "evening" and ai_fresh and fc.get("tomorrow"):
        out.append(f"📋 <b>מחר:</b> {e(fc['tomorrow'])}")
    out.append(LINE)
    if kind == "evening":
        segs = T.segments(hours, day=1, now=now)
        out.append(f"<b>{R.day_label(now + timedelta(days=1), now)}</b>")
    else:
        segs = T.segments([h for h in hours if h["t"] < now + timedelta(hours=6 if kind == "now" else 14)])
        out.append("<b>השעות הקרובות</b>")
    out += [seg_line(sg, now) for sg in segs[:9]]
    out.append(LINE)
    day = 1 if kind == "evening" else 0
    win = T.ride_windows(hours, day, now)
    lab = "מחר " if day else ""
    if win and not T.all_dry(win):     # 21/12: on a dry day the ride line says nothing - skip it
        ok, no = T.windows_text(win)
        out.append(f"🚲 <b>לרכוב{(' ' + lab.strip()) if lab else ''}:</b> {', '.join(ok) if ok else 'אין זמן יבש'}")
        if no:
            out.append(f"🚌 <b>אוטובוס:</b> {', '.join(no)}")
    gg = [h.get("gust") or 0 for h in R.rest_of_day(loc["outlook"], now, day)]
    if gg and max(gg) >= 40:
        out.append(f"💨 <b>רוח חזקה {lab.strip()}</b> (משבים עד {max(gg):.0f} קמ\"ש) - רכיבה לא נוחה")
    if kind != "now":
        if kind == "evening":          # the evening message is about tomorrow: tomorrow's clothes
            day_s = (now + timedelta(days=1)).strftime("%Y-%m-%d")
            rows = R.wear_split(loc["outlook"], day_s, now, R.wear_tomorrow(an, key, now))
            head = "<b>ללבוש מחר:</b>"
        else:                          # the rest of today
            rows = R.wear_split(loc["outlook"], now.strftime("%Y-%m-%d"), now,
                                R.wear_for_day(fc.get("wear"), hours, now), keep_whole=not fc.get("_rules"), hours=hours)
            head = "<b>ללבוש:</b>" if len(rows) > 1 else ""
        if len(rows) == 1:
            out.append((head + " " if head else "") + " · ".join(f"{i} {e(t)}" for i, t in rows[0][1]))
        else:
            out.append(head)
            for lab, items in rows:
                out.append((f"<b>{e(lab)}:</b> " if lab else "") + " · ".join(f"{i} {e(t)}" for i, t in items))
        if kind != "evening" and ai_fresh and (fc.get("wear") or {}).get("tip"):
            out.append(f"💡 {e(fc['wear']['tip'])}")
    tl = R.temps_line(R.rest_of_day(loc["outlook"], now, 1 if kind == "evening" else 0), hours=24)
    if tl:
        out.append(tl)
    rel = R.rel_for(fc, "tomorrow" if kind == "evening" else "today")
    if rel and kind != "now":
        dots, word = R.REL[rel["level"]]
        out.append(f"🎯 כמה בטוחה התחזית ל{'מחר' if kind == 'evening' else 'היום'}: {word} {dots} - {e(rel['text'])}")
    if kind != "now":
        lau = R.sun_laundry(loc["outlook"], now, chances=R.rain_chances(hours))   # evening = tomorrow only
        if lau:
            out.append(e(lau))
    if show_more and kind != "evening":
        for k in ("givatayim", "or_yehuda"):
            out.append(f"📍 <b>{e(an['locations'][k]['name'])}:</b> {e(T.now_sentence(an['locations'][k].get('radar'), now))}")
    if show_jlm:
        jlm = fc.get("jlm") or {}
        jl = jlm.get("tomorrow") if kind == "evening" else jlm.get("today")
        jr = an["locations"]["katamon"].get("radar")
        out.append(LINE)
        if kind != "evening" and jr:
            out.append(f"⛰ <b>ירושלים עכשיו:</b> {e(T.now_sentence(jr, now))}")
        if jl:
            out.append(f"⛰ <b>ירושלים{' מחר' if kind == 'evening' else ''}:</b> {e(jl)}")
    out.append(f'\n<a href="{page}">📱 הדף המלא</a>')
    return "\n".join(out)


# ---------- alerts ----------
ALERT_POINTS = {"dan": ["home"], "jlm": ["givat_shaul", "katamon"]}
ALERT_NAME = {"dan": "במרכז ת\"א", "jlm": "בירושלים"}
TO_NEAR = {"במרכז ת\"א": ("למרכז ת\"א", "ליד מרכז ת\"א"), "בירושלים": ("לירושלים", "ליד ירושלים"),
           "בבית": ("לבית", "ליד הבית")}


def _starts(fut, lookahead_min, direct=False):
    """first time with real rain: 2 consecutive steps >=0.3 or one >=1. direct=True: only rain that
    the radar sees reaching the point itself, not rain within 3 km (run.fill_near)."""
    if direct:
        fut = [dict(f, rate=0) if f.get("filled") else f for f in fut]
    for i, f in enumerate(fut[: lookahead_min // 10]):
        r = f["rate"] or 0
        nxt = (fut[i + 1]["rate"] or 0) if i + 1 < len(fut) else 0
        if r >= 1.0 or (r >= 0.3 and nxt >= 0.3):
            # 28/12: strength only from steps inside the window. It used to look an hour past the
            # first drops, so "violent rain around 11:25" was drizzle at 11:25 and heavy at 12:15
            peak = max((g["rate"] or 0) for g in fut[i:lookahead_min // 10])
            return f["t"], peak
    return None, 0


def _heavy_t(fut, lookahead_min=120):
    return next((f["t"] for f in fut[: lookahead_min // 10] if (f["rate"] or 0) >= 8), None)


def _follow_up(st, state, fut, now_ts, where):
    """28/12: an alert that no longer holds gets one quiet correction, after two radar scans in a
    row without that rain; then the next alert may come at once (a false alert used to silence real
    ones for an hour). A correction never uses up the daily alert limit. -> text or None"""
    op = st.get("open")
    if not op:
        return None
    if now_ts > op["t"] + 45 * 60:
        st.pop("open")
        return None
    t, peak = _starts(fut, config.ALERT_LOOKAHEAD_MIN)
    if t and (peak >= 8 or not op["heavy"]):
        op["clear"], op["t"] = 0, t
        return None
    op["clear"] = op.get("clear", 0) + 1
    if op["clear"] < 2:
        return None
    st.pop("open")
    st["last_heavy"] = 0
    state["alert_count"] = max(0, state["alert_count"] - 1)
    t2, p2 = _starts(fut, 120)
    ht = _heavy_t(fut)
    if ht and op["heavy"]:                  # still coming, only later than we said
        return (f"🔄 <b>עדכון:</b> הגשם החזק מתעכב: עכשיו הוא צפוי {where} סביב {_local(ht):%H:%M}, "
                f"וזה עוד יכול להשתנות.")
    if t2:
        dt, _ = _starts(fut, 120, direct=True)
        i = next(i for i, f in enumerate(fut) if f["t"] == t2)
        p2 = max((f["rate"] or 0) for f in fut[i:i + 2])       # the strength at that time, not later
        nxt = f"{'' if dt else 'אולי '}{R.RAIN[R.rate_key(max(p2, 0.2))][0]} סביב {_local(t2):%H:%M}"
    else:
        st["last_start"] = 0
        nxt = "בינתיים לא נראה גשם אחר בשעתיים הקרובות"
    what = "גשם חזק" if op["heavy"] else "גשם"
    return f"🔄 <b>עדכון:</b> כרגע המכ\"ם כבר לא רואה {what} בדרך {where}, אבל זה יכול להשתנות.\n{nxt}"


MAX_ALERTS, MAX_HEAVY = 6, 8       # a day; light rain must not use up the place of a heavy-rain warning (29/12)


def _stronger(st, state, rad, fut, now_ts, mode, where):
    """29/12: once it rained nothing more was sent, so the heavy rain of 28/12 21:05 and 29/12 07:00,
    seen 10-20 minutes ahead, came without a word. It rains lightly now and the radar sees heavy rain
    within the hour -> one message (at most one heavy alert an hour), and one quiet correction if two
    scans in a row no longer have it. -> (text, sound) or None"""
    hv = next((f["t"] for f in fut[: config.ALERT_LOOKAHEAD_MIN // 10] if (f["rate"] or 0) >= 8), None)
    up = rad.get("stronger")            # analysis.radar_now, also in the site's headline
    op = st.get("open")
    if op and op.get("up"):
        if (rad.get("rate") or 0) >= 8 or now_ts > op["t"] + 20 * 60:      # it came, or its time is over
            st.pop("open")
        elif hv is not None:
            op["clear"], op["t"] = 0, hv
        else:
            op["clear"] = op.get("clear", 0) + 1
            if op["clear"] >= 2:
                st.pop("open")
                st["last_heavy"] = 0
                state["alert_count"] = max(0, state["alert_count"] - 1)
                return ("🔄 <b>עדכון:</b> המכ\"ם כבר לא רואה התחזקות של הגשם "
                        f"{where} בשעה הקרובה, אבל זה יכול להשתנות.", False)
        return None
    if not up or now_ts - st["last_heavy"] <= 60 * 60 \
            or (mode == "smart" and state["alert_count"] >= MAX_HEAVY):
        return None
    t, near = up["t"], up["maybe"]
    word, icon, expl = R.RAIN[R.rate_key(up["top"])]
    st["last_heavy"] = st["last_any"] = now_ts
    state["alert_count"] += 1
    st["open"] = {"t": t, "heavy": True, "maybe": near, "up": True}
    when = "כבר בדקות הקרובות" if t - now_ts < 8 * 60 else f"סביב {_local(t):%H:%M}"
    verb = "עשוי" if near else "צפוי"
    return (f"{icon} <b>הגשם {where} {verb} להתחזק {when}</b>\n{word} · {expl}", True)


def quiet_hours(now):
    hm = now.hour * 60 + now.minute
    return hm >= 22 * 60 + 30 or hm < 6 * 60 + 30


def check_alerts(radar_data, an, state, now, points=None, names=None):
    """-> list of (text, with_sound). state = the owner's state, or one friend's record."""
    if not radar_data:
        return []
    now_ts = int(now.timestamp())
    mode = state.get("alert_mode", "smart")
    if state.get("quiet_until", 0) > now_ts:
        mode = "off"
    today = now.strftime("%Y-%m-%d")
    if state.get("alert_day") != today:
        state["alert_day"], state["alert_count"] = today, 0
    points = points or ALERT_POINTS
    names = names or ALERT_NAME
    regs = set(state.get("alert_regions", list(points)[:1]))
    allst = state.setdefault("alerts_reg", {})
    out = []
    for reg, keys in points.items():
        st = allst.setdefault(reg, {"wet": False, "wet_since": 0, "last_wet": 0,
                                    "last_start": 0, "last_heavy": 0, "last_any": 0})
        wet_now, really, starts, futs, wets = False, False, [], [], []
        for k in keys:
            loc = radar_data["locations"][k]
            rad = an["locations"][k].get("radar") or {}
            if rad.get("off"):          # an old radar picture: nothing to announce and nothing to take back
                return []
            if rad.get("raining"):
                wet_now = True
                really = really or not rad.get("filled")
                wets.append((rad, [f for f in loc["future"] if f["t"] > rad.get("now_t", 0)]))
            else:   # nowcast steps after the real clock (the last image is 5-20 min old)
                fut = [f for f in loc["future"] if f["t"] > rad.get("now_t", 0)]
                futs.append(fut)
                t, peak = _starts(fut, config.ALERT_LOOKAHEAD_MIN)
                if t:
                    starts.append((t, peak, k))
        if wet_now:
            if not st["wet"]:
                st["wet"], st["wet_since"] = True, now_ts
            st["last_wet"] = now_ts
            if really and not (st.get("open") or {}).get("up"):      # it came: nothing to correct
                st.pop("open", None)
            if reg not in regs or mode == "off" or quiet_hours(now):
                st.pop("open", None)
            elif len(wets) == len(keys):
                msg = _stronger(st, state, *max(wets, key=lambda w: w[0].get("rate") or 0), now_ts, mode, names[reg])
                if msg:
                    out.append(msg)
            continue
        ended = st["wet"]
        st["wet"] = False
        if reg not in regs or mode == "off" or quiet_hours(now):
            st.pop("open", None)
            continue
        if len(futs) == len(keys):
            # several points: the correction only when none of them has it any more
            fut = max(futs, key=lambda f: _starts(f, config.ALERT_LOOKAHEAD_MIN)[1])
            fix = _follow_up(st, state, fut, now_ts, TO_NEAR[names[reg]][0])
            if fix:
                out.append((fix, False))
                continue
        capped = mode == "smart" and state["alert_count"] >= MAX_ALERTS
        where = names[reg]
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
        if not starts:
            continue
        t0, peak, k0 = min(starts)
        heavy = peak >= 8
        if capped and not (heavy and state["alert_count"] < MAX_HEAVY):
            continue
        rad0 = an["locations"][k0].get("radar") or {}
        fut0 = [f for f in radar_data["locations"][k0]["future"] if f["t"] > rad0.get("now_t", 0)]
        dt, dpeak = _starts(fut0, config.ALERT_LOOKAHEAD_MIN, direct=True)
        # the strength we announce passes only next to the place (within 3 km), not over it
        maybe = not dt or (heavy and dpeak < 8)
        up = bool(heavy and not maybe and (st.get("open") or {}).get("maybe"))     # "next to you" became "over you"
        gap = now_ts - st["last_wet"] if st["last_wet"] else 10 ** 9
        if mode == "all":
            send = now_ts - st["last_any"] > 45 * 60
        else:
            send = ((gap >= 90 * 60 and now_ts - st["last_start"] > 90 * 60)
                    or (heavy and now_ts - st["last_heavy"] > 60 * 60))
        if not (send or up):
            continue
        st["last_start"] = st["last_any"] = now_ts
        if heavy:
            st["last_heavy"] = now_ts
        if not up:
            state["alert_count"] += 1
        first = t0
        if heavy:                           # the time we announce is the heavy rain's own time
            t0 = _heavy_t([dict(f, rate=0) if f.get("filled") and not maybe else f for f in fut0]) or t0
        before = f" · לפני כן גשם חלש יותר, מ-{_local(first):%H:%M}" if t0 - first >= 20 * 60 else ""
        if heavy or not maybe:              # light rain that may pass nearby: not worth a correction
            st["open"] = {"t": t0, "heavy": heavy, "maybe": maybe}
        else:
            st.pop("open", None)
        key = R.rate_key(max(peak if maybe or heavy else dpeak, 0.2))
        word, icon, expl = R.RAIN[key]
        mins = max(5, round((t0 - now_ts) / 300) * 5)
        r = an["locations"][k0]["radar"] or {}
        end = (f", עד בערך {_local(r['stop']):%H:%M}" if r.get("stop")
               else (f", כנראה עד {T.model_end(r['stop_model'], now)}" if T.model_end(r.get("stop_model"), now) else ""))
        if maybe:
            out.append((f"{icon} <b>{word} צפוי לעבור ממש {TO_NEAR[names[reg]][1]} סביב {_local(t0):%H:%M}</b>\n"
                        f"ייתכן שיגיע גם אליך{before} · {expl}", True))
            continue
        ea, _ = T.start_range(t0, datetime.fromtimestamp(now_ts, config.TZ), r)
        soon = max(0, round((ea.timestamp() - now_ts) / 300) * 5)
        head = f"{word} {where} " + (f"כבר בדקות הקרובות" if soon < 8 else f"יכול להתחיל כבר בעוד כ-{soon} דק'")
        out.append((f"{icon} <b>{head}</b>\n"
                    f"לכל המאוחר סביב {_local(t0):%H:%M}{end}{before} · {expl}", True))
    return out
