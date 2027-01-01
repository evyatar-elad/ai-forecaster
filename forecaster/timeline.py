"""ONE timeline per place, the single source of truth for every view
(web page, Telegram, bike windows):
  - hours covered by the radar nowcast (next ~2 h)  -> radar
  - later hours                                      -> the AI forecaster's hour
  - no AI for that hour                              -> model consensus
Each hour: rain key, on/off, chance (None for radar), temps, source."""
from datetime import datetime, timedelta

from . import config, render as R
from .analysis import _local


def _hour_key(t):
    return t.strftime("%Y-%m-%d %H:00")


def _radar_segments(rad_steps, now, until):
    """10-minute radar steps -> wet/dry segments. A dry gap shorter than 20 min
    inside rain is part of the rain ("with breaks"); strength = strongest step.
    28/12: a step marked "filled" (run.fill_near: the rain passes within 3 km, not at the point) is
    only a "may": a stretch made of such steps alone is maybe=True, and a filled step never raises the
    strength of rain seen at the point itself - it is named in "up" (may also be heavier)."""
    pts = [(max(ts, now.timestamp()), r, nr, bool(fl)) for ts, r, nr, fl in rad_steps if ts < until.timestamp()]
    runs = []
    for i, (ts, r, nr, fl) in enumerate(pts):
        nxt = pts[i + 1][0] if i + 1 < len(pts) else until.timestamp()
        # a break only when the 3 km around is dry too: in widespread light rain the
        # extrapolated field dips under the threshold at the point and fakes a break.
        # But rain only around (not yet here) never STARTS a wet stretch: "it rains now"
        # must mean at the point (the headline has "rain very close" for that case).
        wet = r >= 0.2 or (nr >= 0.5 and bool(runs) and runs[-1]["wet"])
        direct = wet and r >= 0.2 and not fl
        if wet:
            r = max(r, 0.2)
        mf = r if fl and wet else 0
        r = 0.2 if fl and wet else r
        if runs and runs[-1]["wet"] == wet:
            runs[-1]["b"] = nxt
            runs[-1]["max"] = max(runs[-1]["max"], r)
            runs[-1]["maxf"] = max(runs[-1]["maxf"], mf)
            runs[-1]["sure"] = runs[-1]["sure"] or direct
        else:
            runs.append({"a": ts, "b": nxt, "wet": wet, "max": r, "maxf": mf, "sure": direct, "gaps": False})
    merged = []
    for i, ru in enumerate(runs):
        short_gap = (not ru["wet"] and 0 < i < len(runs) - 1 and ru["b"] - ru["a"] < 20 * 60)
        if merged and (short_gap or (ru["wet"] and merged[-1]["wet"])):
            merged[-1]["b"] = ru["b"]
            merged[-1]["max"] = max(merged[-1]["max"], ru["max"])
            merged[-1]["maxf"] = max(merged[-1]["maxf"], ru["maxf"])
            merged[-1]["sure"] = merged[-1]["sure"] or ru["sure"]
            merged[-1]["gaps"] = merged[-1]["gaps"] or short_gap
        else:
            merged.append(dict(ru))
    out = []
    for m in merged:
        for a, b in _split_heavy(m, pts):
            inn = [p for p in pts if a <= p[0] < b]
            k = R.rate_key(max([m["max"]] if not inn else [max(r, 0.2) if not fl else 0.2 for _t, r, _n, fl in inn])) \
                if m["wet"] else "none"
            maxf = max([r for _t, r, _n, fl in inn if fl] + [0])
            kf = R.rate_key(maxf)
            sure = any(r >= 0.2 and not fl for _t, r, _n, fl in inn)
            maybe = m["wet"] and not sure and maxf >= 0.2
            out.append({"t": datetime.fromtimestamp(a, now.tzinfo), "end": datetime.fromtimestamp(b, now.tzinfo),
                        "rain": kf if maybe else k, "on_off": m["gaps"], "maybe": maybe,
                        "up": kf if sure and R.ORDER.index(kf) > max(R.ORDER.index(k), 1) else None})
    return out


def _split_heavy(m, pts):
    """28/12: one wet stretch took its strongest step for all of it ("heavy from 12:00" when 12:00 is
    light and 12:40 heavy). 20+ minutes of weaker rain before / after the heavy part stand alone."""
    hv = [i for i, p in enumerate(pts) if m["a"] <= p[0] < m["b"] and p[1] >= 8] if m["wet"] else []
    if not hv:
        return [(m["a"], m["b"])]
    a = pts[hv[0]][0]
    b = pts[hv[-1] + 1][0] if hv[-1] + 1 < len(pts) else m["b"]
    lead = 9 * 60 if m["a"] <= pts[0][0] else 20 * 60      # raining now: 10 weaker minutes matter (29/12)
    a = a if a - m["a"] >= lead else m["a"]
    b = b if m["b"] - b >= 20 * 60 else m["b"]
    return [(x, y) for x, y in ((m["a"], a), (a, b), (b, m["b"])) if y > x]


def build(an, fc, now, loc="home", region="dan", n=48):
    """-> rows [{t, end, src, rain, show, on_off, chance, note, temp, feels, gust, cloud}]
    radar rows have exact minutes; later rows are whole hours."""
    radar = an["locations"][loc].get("radar")
    outlook = {h["t"][:13]: h for h in an["locations"][loc]["outlook"]}
    ai_hours = {}
    src_fc = fc.get("hours") if region == "dan" else (fc.get("jlm") or {}).get("hours")
    for h in src_fc or []:
        ai_hours[h["t"][:13]] = h
    base = now.replace(minute=0, second=0, microsecond=0)
    rows = []
    first_hour = base
    rl = (an.get("_radar_loc") or {}).get(loc)
    if radar and rl:
        series = [rl["past"][-1]] + list(rl["future"])
        steps = [(f["t"], f["rate"] or 0, f.get("near") or 0, bool(f.get("filled")) and (f["rate"] or 0) >= 0.2)
                 for f in series if f["t"] >= radar.get("now_t", 0)]
        steps[0] = steps[0][:3] + (False,)      # "now" keeps its own words ("probably", summary)
        if radar.get("raining") and steps[0][1] < 0.2:      # the rain gauge says it rains
            steps[0] = (steps[0][0], max(radar["rate"], 0.2), steps[0][2], False)
        horizon = datetime.fromtimestamp(radar["horizon"] + 600, now.tzinfo)
        first_hour = (horizon - timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        # what the forecast says for the radar range (rain forming in place, which radar can't see):
        # only a separate warning line, never part of the radar timeline
        pre = 0
        t = base
        while t < first_hour:
            h = ai_hours.get(_hour_key(t)[:13])
            if t + timedelta(hours=1) > now and h and h["rain"] != "none":
                pre = max(pre, h.get("chance") or 0)
            t += timedelta(hours=1)
        for sg in _radar_segments(steps, now, first_hour):
            mo = outlook.get(sg["t"].strftime("%Y-%m-%dT%H"))
            rows.append({"t": sg["t"], "end": sg["end"], "src": "radar", "rain": sg["rain"], "show": sg["rain"],
                         "on_off": sg["on_off"], "chance": None, "pre": pre, "maybe": sg["maybe"], "up": sg["up"],
                         "note": ("עובר ממש ליד, לא בטוח שיגיע" if sg["maybe"]
                                  else f"ייתכן גם {R.RAIN[sg['up']][0]}, שעובר ממש ליד" if sg["up"] else ""),
                         "temp": mo and mo["temp"], "feels": mo and mo["feels"], "gust": mo and mo["gust"],
                         "cloud": mo and mo["cloud"]})
        # a dry radar stretch just before rain: say the rain may come early (same rule as the headline)
        for r0, r1 in zip(rows, rows[1:]):
            if r0["show"] == "none" and r1["show"] != "none":
                a, _b = start_range(r1["t"], now, radar)
                a = _round5(a)
                if (r1["t"] - a).total_seconds() >= 10 * 60 and a > r0["t"]:
                    r0["note"] = f"אולי {R.RAIN[r1['show']][0]} כבר מ-{a:%H:%M}"
    for i in range(n):
        t = base + timedelta(hours=i)
        if t < first_hour:
            continue
        mo = outlook.get(t.strftime("%Y-%m-%dT%H"))
        row = {"t": t, "end": t + timedelta(hours=1), "temp": mo and mo["temp"], "feels": mo and mo["feels"],
               "gust": mo and mo["gust"], "cloud": mo and mo["cloud"], "note": ""}
        if _hour_key(t)[:13] in ai_hours:
            h = ai_hours[_hour_key(t)[:13]]
            row.update(src="ai", rain=h["rain"], on_off=h["on_off"], chance=h["chance"], note=h.get("note", ""))
        elif mo:
            p = mo["p"]
            row.update(src="model", rain="none" if p < 0.3 else R.rate_key(max(mo["mm"] or 0, 0.2)),
                       on_off=0.3 <= p < 0.7, chance=round(p * 100))
        else:
            continue
        # a rain key with a small chance reads as "probably dry"
        row["show"] = "none" if (row["rain"] == "none" or (row["chance"] is not None and row["chance"] < 30)) else row["rain"]
        rows.append(row)
    if radar and radar.get("off") and rows:         # no radar: a gauge or the user may still tell about now
        rep = radar.get("report")
        if radar["raining"]:
            rows[0].update(rain=R.rate_key(radar["rate"]), show=R.rate_key(radar["rate"]), on_off=False, chance=100)
        elif rep and rep["kind"] == "dry":
            rows[0].update(rain="none", show="none", chance=0)
    return rows


def ride_ok(h):
    return h["show"] == "none" and (h["chance"] is None or h["chance"] < 35)


def sky_of(h):
    """dry hours on the page: 'sun' / 'part' (sun between clouds) / 'cloud' / 'night'."""
    if not R.is_day(h["t"] + timedelta(minutes=30)):
        return "night"
    c = h.get("cloud")
    return None if c is None else "sun" if c < 40 else "part" if c < 75 else "cloud"


SKY_WORDS = {"sun": "שמש", "part": "שמש בין עננים", "cloud": "מעונן"}


def segments(hours, day=None, now=None, sky=False):
    """merge consecutive hours with the same look. sky=True (the page's rows): dry hours are also
    split by sky, so the rows show when the sun is out, like the sun line above them (7/12)."""
    out = []
    for h in hours:
        if day is not None and (h["t"].date() - now.date()).days != day:
            continue
        key = (h["show"], h["on_off"] if h["show"] != "none" else False,
               h["src"] == "radar" and h["show"] != "none", bool(h.get("maybe")),
               sky_of(h) if sky and h["show"] == "none" else None)
        if out and out[-1]["key"] == key and out[-1]["end"] == h["t"]:
            s = out[-1]
            s["end"] = h["end"]
            if h.get("temp") is not None:
                s["tmin"] = h["temp"] if s.get("tmin") is None else min(s["tmin"], h["temp"])
                s["tmax"] = h["temp"] if s.get("tmax") is None else max(s["tmax"], h["temp"])
            if h["chance"] is not None:
                s["chance"] = max(s["chance"] or 0, h["chance"])
            if h["note"] and h["note"] not in s["notes"]:
                s["notes"].append(h["note"])
            s["clouds"].append((h["t"], h.get("cloud")))
        else:
            out.append({"key": key, "show": h["show"], "on_off": key[1], "radar": key[2], "maybe": key[3], "sky": key[4],
                        "start": h["t"], "end": h["end"],
                        "chance": h["chance"], "notes": [h["note"]] if h["note"] else [],
                        "tmin": h.get("temp"), "tmax": h.get("temp"), "clouds": [(h["t"], h.get("cloud"))]})
    return out


def ride_windows(hours, day, now, first=6, last=23):
    """[(start, end, ok)] for one day, 06-23, from the hourly timeline."""
    out = []
    for h in hours:
        if (h["t"].date() - now.date()).days != day or not first <= h["t"].hour < last:
            continue
        ok = ride_ok(h)
        end = min(h["end"], h["t"].replace(hour=last, minute=0))
        if out and out[-1][2] == ok and out[-1][1] == h["t"]:
            out[-1] = (out[-1][0], end, ok)
        else:
            out.append((h["t"], end, ok))
    if day == 0 and out:   # today: start from now, not from the top of the hour
        s, e, ok = out[0]
        out[0] = (max(s, now), e, ok)
    return out


def seg_text(s):
    if s["show"] == "none":
        return "יבש" if s["chance"] is None or s["chance"] < 15 else "כנראה יבש"
    return ("ייתכן " if s.get("maybe") else "") + R.rain_phrase(s["show"], s["on_off"])


def chance_text(chance):
    if chance is None:
        return ""
    return f"{R.chance_word(chance)} ({chance}%)"


def radar_until(rad, now):
    """the time the radar part of the timeline covers until (same rule as build)."""
    if not rad or not rad.get("horizon"):
        return None
    horizon = datetime.fromtimestamp(rad["horizon"] + 600, now.tzinfo)
    return (horizon - timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)


def start_range(t, now, rad=None):
    """rain the radar sees coming: arrival as a range, never one exact minute. Cells
    often arrive early (they grow, move faster than the extrapolation, the newest
    radar picture is already 5-20 min old). Early bound = t - (picture age + 30% of
    the lead time), at least 10 min. -> (early, late) datetimes; early >= now."""
    ts = t.timestamp() if hasattr(t, "timestamp") else t
    lead = max(0, ts - now.timestamp()) / 60
    age = (rad or {}).get("frame_age") or 10
    unc = max(10, age + 0.3 * lead)
    early = max(now.timestamp(), ts - unc * 60)
    return datetime.fromtimestamp(early, now.tzinfo), datetime.fromtimestamp(ts, now.tzinfo)


def start_when(t, now, rad=None):
    """the radar's time first (the same one the radar line and the hour cards show),
    then how early it may come: 'ב-15:10, ואולי כבר מ-14:50' / 'סביב 16:30' (over an hour)."""
    a, b = start_range(t, now, rad)
    if (b - now).total_seconds() > 60 * 60:
        return f"סביב {b:%H:%M}"
    if (a - now).total_seconds() < 8 * 60:
        return f"ב-{b:%H:%M}, ואולי כבר בדקות הקרובות"
    return f"ב-{b:%H:%M}, ואולי כבר מ-{_round5(a):%H:%M}"


def _round5(a):
    return a.replace(minute=a.minute // 5 * 5, second=0, microsecond=0)


def on_the_way(rad, now):
    """rain moving towards this place (radar, straight-line motion), as a time range:
    the user cares WHEN it could come, not how many km away it is. -> text or ''."""
    ap = (rad or {}).get("approach")
    if not ap or ap["b"] <= now.timestamp():
        return ""
    a = datetime.fromtimestamp(max(ap["a"], now.timestamp()), now.tzinfo)
    b = datetime.fromtimestamp(ap["b"], now.tzinfo)
    b = _round5(b + timedelta(minutes=4))
    if (a - now).total_seconds() < 8 * 60:
        return f"כבר בדקות הקרובות ועד {b:%H:%M}"
    return f"בין {_round5(a):%H:%M} ל-{b:%H:%M}"


def area_text(rad, now):
    """'גשם בדרך אלייך: אם יגיע, בין 16:10 ל-16:40' / 'יש גשם באזור, לא בכיוון שלך' / 'אין גשם באזור'."""
    w = on_the_way(rad, now)
    if w:
        return f"יש גשם שמתקדם לכיוון שלך: אם יגיע, {w}"
    km = (rad or {}).get("nearest_km")
    return "יש גשם באזור, אבל הוא לא מתקדם לכיוון שלך" if km is not None and km <= 60 else "אין גשם באזור"


def now_sentence(rad, now):
    """the headline sentence from the radar (next 2 hours)."""
    if not rad:
        return "אין כרגע נתוני מכ\"ם"
    if rad.get("off"):
        return "אין כרגע מכ\"ם עדכני, אז אין מידע מדויק על השעתיים הקרובות"
    s = _now_core(rad, now)
    strong = rad.get("max15", 0) >= 8 and (rad["raining"] or rad["start"] or (rad.get("nearest_km") or 99) < 15)
    if strong:
        s += ". ⚠️ יש גשם חזק בסביבה - הוא יכול להתחזק או להגיע מהר מהצפוי"
    return s


def _now_core(rad, now):
    hz = radar_until(rad, now)
    if rad["raining"]:
        w = R.RAIN[R.rate_key(max(rad["rate"], 0.2))][0]
        if rad["stop"]:
            if rad["stop"] - now.timestamp() < 12 * 60:
                end = "אמור להיחלש בדקות הקרובות"
            elif rad.get("stop_early"):
                end = f"אמור להיפסק בין {_local(rad['stop_early']):%H:%M} ל-{_local(rad['stop']):%H:%M}"
            else:
                end = f"אמור להיפסק סביב {_local(rad['stop']):%H:%M}"
        elif model_end(rad.get("stop_model"), now):
            end = f"כנראה ימשיך עד {model_end(rad['stop_model'], now)}"
        else:
            end = f"צפוי להימשך גם אחרי {hz:%H:%M}" if hz else "צפוי להימשך יותר משעתיים"
        return f"יורד עכשיו {w}. {end}"
    if rad["start"]:
        w = R.RAIN[R.rate_key(max(rad["peak"], 0.2))][0]
        when = start_when(rad["start"], now, rad)
        if rad["stop"]:
            tail = f", עד סביב {_local(rad['stop']):%H:%M}"
        elif model_end(rad.get("stop_model"), now):
            tail = f", כנראה עד {model_end(rad['stop_model'], now)}"
        else:
            tail = ""
        if rad.get("maybe"):
            return f"{w} צפוי לעבור ממש ליד סביב {_local(rad['start']):%H:%M}, וייתכן שיגיע גם לכאן"
        return f"{w} צפוי להתחיל {when}{tail}"
    w = on_the_way(rad, now)
    base = f"בלי גשם עד {hz:%H:%M}" if hz else "בלי גשם בשעתיים הקרובות"
    return f"כנראה {base}, אבל גשם שבדרך יכול להגיע {w}" if w else base


def next_change(hours, now, rad=None):
    """after the radar part: the next rain (if it ends dry) or when rain ends (if wet).
    These hours come from the forecast, not from the radar - say so."""
    radar = [h for h in hours if h["src"] == "radar"]
    rest = [h for h in hours if h["src"] != "radar"]
    if not rest:
        return ""
    wet_end = (radar[-1]["show"] != "none") if radar else (rest[0]["show"] != "none")
    for i, h in enumerate(rest):
        dd = (h["t"].date() - now.date()).days
        lab = "" if dd == 0 else ("מחר " if dd == 1 else R.day_label(h["t"], now).split(" · ")[0] + " ")
        if not wet_end and h["show"] != "none":
            run = [x for x in rest[i:i + 6] if x["show"] == h["show"]]
            ch = max(x["chance"] or 0 for x in run)
            unseen = (i == 0 and rad and (rad.get("nearest_km") or 99) > 30)
            return (f"אחר כך, לפי התחזית: {R.rain_phrase(h['show'], h['on_off'])} {lab}מ-{h['t']:%H}:00, "
                    f"{chance_text(ch)}" + (". המכ\"ם עוד לא רואה את הגשם הזה" if unseen else ""))
        if wet_end and h["show"] == "none":
            return f"אחר כך, לפי התחזית: הגשם צפוי להיגמר {lab}בערך ב-{h['t']:%H}:00"
    return "אחר כך, לפי התחזית: בלי גשם ב-36 השעות הקרובות" if not wet_end else ""


def gauge_text(obs, station):
    if not obs or not station or obs.get("rain10") is None:
        return ""
    r = obs["rain10"]
    when = (obs.get("time") or "")[11:16]
    try:
        age = (datetime.now(datetime.fromisoformat(obs["time"]).tzinfo) - datetime.fromisoformat(obs["time"])).total_seconds() / 60
    except (TypeError, ValueError):
        age = 999
    if age > 45:            # IMS "latest" can lag ~1 hour: too old to say anything about now
        return ""
    what = f"ירדו {r:.1f} מ\"מ ב-10 דקות" if r >= 0.1 else "לא ירד גשם"
    return f"מדידה בתחנת {station['name']} ({station['km']:.0f} ק\"מ) ב-{when}: {what}"


def now_temp(hours):
    if not hours or hours[0]["temp"] is None:
        return ""
    h = hours[0]
    s = f"{h['temp']:.0f}° · מרגיש {h['feels']:.0f}°"
    if h.get("gust") and h["gust"] >= 35:
        s += f" · 💨 רוח עד {h['gust']:.0f} קמ\"ש"
    return s


def fmt_window(a, b):
    return f"{a:%H:%M}-{'24:00' if b.hour == 0 and b.minute == 0 else f'{b:%H:%M}'}"


def windows_text(win):
    ok = [fmt_window(a, b) for a, b, k in win if k]
    no = [fmt_window(a, b) for a, b, k in win if not k]
    return ok, no



def _when(t, now):
    """'21:00' / 'חצות' / 'מחר ב-03:00'"""
    dd = (t.date() - now.date()).days
    if t.hour == 0 and t.minute == 0 and dd == 1:
        return "חצות"
    if dd == 0:
        return f"{t:%H:%M}"
    day = "מחר" if dd == 1 else R.day_label(t, now).split(" · ")[0]
    return f"{day} ב-{t:%H:%M}"


def model_end(iso, now, max_h=12):
    """when the forecast (not the radar) says the rain stops: 'סביב 21:00' / 'מחר סביב 03:00',
    or None when it is far away (6/12: an alert said "probably until 14:00" = 14:00 tomorrow)."""
    if not iso:
        return None
    t = datetime.fromisoformat(iso).replace(tzinfo=config.TZ)
    if (t - now).total_seconds() > max_h * 3600:
        return None
    w = _when(t, now)
    if " ב-" in w:
        d, hm = w.split(" ב-")
        return f"{d} סביב {hm}"
    return f"סביב {w}"


def _at(t, now):
    """'ב-21:00' / 'בחצות' / 'מחר ב-03:00'"""
    w = _when(t, now)
    return "בחצות" if w == "חצות" else (f"ב-{w}" if w[0].isdigit() else w)


def _from(t, now):
    """'מ-21:00' / 'מחצות' / 'מחר מ-03:00'"""
    w = _when(t, now)
    if w == "חצות":
        return "מחצות"
    if " ב-" in w:
        d, hm = w.split(" ב-")
        return f"{d} מ-{hm}"
    return f"מ-{w}"


def _horizon(now):
    """the headline talks only about the rest of today (after 20:00: the night until 08:00).
    -> (end time, words for "until then")"""
    if now.hour >= 20:
        return (now + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0), "הלילה"
    return (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0), "עד סוף היום"


def _fades(hours, now, after_h=3):
    """first forecast hour (3+ hours ahead) where rain drops to "maybe" (chance < 50%)
    and stays so for 3 hours: long on/off rain has no clear dry hour, but it does fade."""
    fc = [h for h in hours if h["src"] != "radar"]
    for i, h in enumerate(fc):
        if (h["t"] - now).total_seconds() < after_h * 3600:
            continue
        nxt = fc[i:i + 3]
        if len(nxt) == 3 and all(x["show"] == "none" or (x["chance"] or 0) < 50 for x in nxt) \
                and h["show"] != "none":
            return h
    return None


def all_dry(win):
    """a day's ride windows are all fine (no rain at all): the ride line says nothing."""
    return bool(win) and all(ok for _s, _e, ok in win)


def sky_sentence(hours, now):
    """21/12: a dry day's headline describes the day, like weather apps do ("בלי גשם" says
    nothing on a dry day, and nothing at all in summer). Day: sky + feel + high; night: low."""
    hz_end, hz_txt = _horizon(now)
    rows = [h for h in hours if h["t"] < hz_end and h.get("temp") is not None]
    if not rows:
        return f"בלי גשם {hz_txt}"
    day = [h for h in rows if R.is_day(h["t"] + timedelta(minutes=30))]
    gust = max((h.get("gust") or 0) for h in rows)
    wind = ", עם רוח חזקה" if gust >= 40 else ""
    cl = [h["cloud"] for h in (day or rows) if h.get("cloud") is not None]
    cloud = sum(cl) / len(cl) if cl else None
    if day and hz_txt != "הלילה":
        tmax = max(h["temp"] for h in day)
        adj = ("קר" if tmax < 12 else "קריר" if tmax < 18 else "נעים" if tmax <= 26
               else "חם" if tmax <= 31 else "חם מאוד")
        if tmax >= 27 and any((h.get("feels") or 0) - h["temp"] >= 2 for h in day):
            adj += " ולח"
        sky = ("יום שמשי" if cloud is None or cloud < 40 else "שמש בין עננים" if cloud < 75 else "יום מעונן")
        head = f"{sky} ו{adj}" if sky.startswith("יום") else f"{sky}, {adj}"
        return f"{head}, עד {tmax:.0f}°{wind}"
    night = [h for h in rows if not R.is_day(h["t"] + timedelta(minutes=30))] or rows
    tmin = min(h["temp"] for h in night)
    sky = ("לילה בהיר" if cloud is None or cloud < 40 else "לילה מעונן חלקית" if cloud < 75 else "לילה מעונן")
    adj = "קר" if tmin < 8 else "קריר" if tmin < 14 else "חם" if tmin >= 24 else ""
    return f"{sky}{(' ו' + adj) if adj else ''}, יורד ל-{tmin:.0f}°{wind}"


def next_rain(hours, now, days=None):
    """'הגשם הבא: ...' after today's horizon, from the timeline, else the 10-day outlook; '' if none."""
    hz_end, _t = _horizon(now)
    h = next((h for h in hours if h["t"] >= hz_end and h["show"] != "none"), None)
    if h is not None:
        return f"🌧️ הגשם הבא: לפי התחזית {_from(h['t'], now)}"
    last = hours[-1]["t"].date() if hours else now.date()
    for d in days or []:
        try:
            dd = datetime.fromisoformat(d["date"]).date()
        except (KeyError, ValueError):
            continue
        if dd > last and (d.get("p_wet") or 0) >= 0.5:
            return f"🌧️ הגשם הבא: כנראה ביום {R.DAYS_FULL[dd.weekday()]} ({dd.day}/{dd.month})"
    return ""


def next_rain_line(hours, now, days=None):
    """1/1: one line for the free-text answers: until when it stays dry. The hourly timeline ends after
    about two days; that end is where the data stops, not where rain starts ("בלי גשם עד סוף מחר" and
    then "הגשם הבא ביום חמישי"). Same day as the site's next_rain, plus an earlier 30-49% day as "אולי"."""
    if hours and hours[0]["show"] != "none":
        return ""                                   # raining now: the timeline itself says what comes
    h = next((h for h in hours if h["show"] != "none"), None)
    if h is not None:
        return f"הגשם הבא: לפי התחזית {_from(h['t'], now)}. עד אז יבש."
    last = hours[-1]["t"].date() if hours else now.date()
    name = lambda d: f"ביום {R.DAYS_FULL[d.weekday()]} ({d.day}/{d.month})"
    dry = lambda d: f"יבש עד יום {R.DAYS_FULL[(d - timedelta(days=1)).weekday()]} ({(d - timedelta(days=1)).day}/{(d - timedelta(days=1)).month}), כולל. "
    maybe, end = None, last
    for d in days or []:
        try:
            dd = datetime.fromisoformat(d["date"]).date()
        except (KeyError, ValueError):
            continue
        end, p = max(end, dd), d.get("p_wet") or 0
        if dd <= last or p < 0.3:
            continue
        if p >= 0.5:
            return dry(maybe or dd) + f"הגשם הבא: כנראה {name(dd)}" + (f", ואולי כבר {name(maybe)}" if maybe else "") + "."
        maybe = maybe or dd
    if maybe:
        return dry(maybe) + f"הגשם הבא: אולי {name(maybe)}."
    return f"לא צפוי גשם לפחות עד {name(end)}." if days else ""


NO_RADAR = "אין כרגע מכ\"ם. לפי התחזית: "


def rad_sees(rad):
    """without a live radar: does a rain gauge (or the user) say that it rains right now?"""
    return bool(rad and rad.get("raining"))


def summary(hours, rad, now, days=None):
    """The headline for central TA, from the whole timeline (radar first, then the
    forecaster), plus one line per source. -> {head, radar, fc, exp}"""
    out = {"head": "", "radar": "", "fc": "", "exp": 0}
    if not hours:
        out["head"] = now_sentence(rad, now)
        return out
    hz = radar_until(rad, now) if rad else None
    stale = not rad or rad.get("off")       # no radar, or an old picture: only the forecast speaks
    radar_rows = [h for h in hours if h["src"] == "radar"]
    fc_rows = [h for h in hours if h["src"] != "radar"]
    wet_now = hours[0]["show"] != "none"
    strong = rad and rad.get("max15", 0) >= 8 and (rad.get("nearest_km") or 99) < 15

    # --- radar line ---
    if stale:
        out["radar"] = "📡 בלי מכ\"ם אי אפשר לדעת בדיוק מתי יתחיל או ייפסק גשם. בודקים שוב כל כמה דקות"
    else:
        wet_r = [h for h in radar_rows if h["show"] != "none"]
        if not wet_r:
            out["radar"] = f"📡 מכ\"ם (עד {hz:%H:%M}): בלי גשם. {area_text(rad, now)}"
        else:
            parts = [f"{'עכשיו' if h['t'] <= now else format(h['t'], '%H:%M')}-{h['end']:%H:%M} "
                     f"{seg_text(h)}{' (עובר ממש ליד)' if h.get('maybe') else ''}" for h in wet_r[:3]]
            out["radar"] = f"📡 מכ\"ם (עד {hz:%H:%M}): " + ", ".join(parts)
        pre = max((h.get("pre") or 0 for h in radar_rows), default=0)
        if not wet_r and pre >= 40:
            out["radar"] += (f". ⚠️ לפי התחזית ייתכן גשם שמתפתח במקום, שהמכ\"ם עוד לא יכול לראות - "
                             f"{chance_text(pre)}")
            out["pre"] = pre
        if strong:
            out["radar"] += ". ⚠️ יש גשם חזק בסביבה - יכול להתחזק או להגיע מהר מהצפוי"

    rep = (rad or {}).get("report")
    if rep:
        word = {"heavy": "יורד גשם חזק", "light": "יורד קצת גשם", "dry": "יבש"}[rep["kind"]]
        out["radar"] = (f"👤 כתבת ב-{_local(rep['t']):%H:%M}: {word} · " + out["radar"])
    near_rain = (not wet_now and rad and not stale and not rep
                 and ((rad.get("near") or 0) >= 0.5 or (rad.get("nearest_km") or 99) <= 2))
    # --- headline + forecast line ---
    if near_rain:
        out["head"] = "יש גשם ממש קרוב (עד 3 ק\"מ) - ייתכן שיורד גם אצלך"
        out["near"] = True
    elif wet_now and stale and not rad_sees(rad):
        # 28/12: nobody saw this rain - never "it rains now" from a forecast alone
        h0 = hours[0]
        out["head"] = f"{NO_RADAR}{R.rain_phrase(h0['show'], h0['on_off'])}, {chance_text(h0['chance'])}"
    elif wet_now:
        w = R.RAIN[hours[0]["show"]][0]
        up = (rad or {}).get("stronger") if not rep else None
        if up:                                  # the strength of this moment, then when it changes
            w = R.RAIN[R.rate_key(max(rad["rate"], 0.2))][0]
        if rad and rad.get("filled") and not rep:     # point dry, strong rain right next to it
            w = f"{w} (כנראה - המכ\"ם רואה אותו ממש לידך)"
        if up:
            soon = up["t"] - now.timestamp() < 8 * 60
            w += (f", {'ועשוי' if up['maybe'] else 'וצפוי'} להתחזק "
                  + ("כבר בדקות הקרובות" if soon else f"סביב {_local(up['t']):%H:%M}"))
        hz_end, hz_txt = _horizon(now)
        cont = "כל הלילה" if hz_txt == "הלילה" else "עד סוף היום"
        dry = next((h for h in hours if h["show"] == "none"), None)
        fade = _fades(hours, now) if dry is None or dry["src"] != "radar" else None
        if fade and (fade["t"] >= hz_end or (dry is not None and fade["t"] >= dry["t"])):
            fade = None
        if not fade and (dry is None or dry["t"] >= hz_end):
            out["head"] = f"יורד עכשיו {w}{'. ימשיך' if up else ', וימשיך'} לסירוגין {cont}"
        elif fade:
            out["head"] = (f"יורד עכשיו {w}. לפי התחזית ימשיך לסירוגין עד בערך {_at(fade['t'], now)}, "
                           f"ואחר כך רק אולי גשם קל עם הפסקות")
        else:
            if dry["src"] == "radar":
                if (dry["t"] - now).total_seconds() < 12 * 60:
                    stop = "ייחלש בדקות הקרובות"
                else:
                    stop = f"ייפסק סביב {dry['t']:%H:%M}"
                out["exp"] = int(dry["t"].timestamp())
            else:
                stop = f"צפוי להיפסק בערך {_at(dry['t'], now)}"
            nxt = next((h for h in hours if h["t"] > dry["t"] and h["show"] != "none"), None)
            if nxt and nxt["t"] < hz_end:
                tail = f", ואז בלי גשם עד {'~' if nxt['src'] != 'radar' else ''}{_when(nxt['t'], now)}"
            else:
                tail = f", ואז בלי גשם {hz_txt}"
            out["head"] = f"יורד עכשיו {w}. {stop}{tail}"
    else:
        hz_end, hz_txt = _horizon(now)
        wet = next((h for h in hours if h["show"] != "none"), None)
        if wet is None or wet["t"] >= hz_end:
            out["head"] = f"בלי גשם {hz_txt}"
        elif wet["src"] == "radar":
            w = R.RAIN[wet["show"]][0]
            when = start_when(wet["t"], now, rad)
            out["head"] = f"{w} מתחיל {when}"
            if wet.get("maybe"):
                out["head"] = f"{w} צפוי לעבור ממש לידך סביב {wet['t']:%H:%M}, וייתכן שיגיע גם אליך"
            hv = next((h for h in radar_rows if h["t"] > wet["t"] and h["show"] in ("heavy", "violent")), None)
            if hv and wet["show"] not in ("heavy", "violent"):
                out["head"] += f". {'ייתכן ש' if hv.get('maybe') else ''}{'יתחזק' if hv.get('maybe') else 'צפוי להתחזק'} סביב {hv['t']:%H:%M}"
            out["exp"] = int(wet["t"].timestamp())
        else:
            out["head"] = f"בלי גשם עד ~{_when(wet['t'], now)}"
        way = on_the_way(rad, now) if rad and not stale else ""
        if way and (wet is None or wet["src"] != "radar"):
            out["head"] = f"כנראה בלי גשם, אבל גשם שבדרך יכול להגיע {way}"
        # 21/12: nothing about rain to say today -> describe the day, and only the next rain
        # rain somewhere around that is not coming our way is not news on a dry day
        dry_sure = not stale or max((h["chance"] or 0 for h in hours if h["t"] < hz_end), default=0) < 10
        if ((wet is None or wet["t"] >= hz_end) and not way and dry_sure and not rep and not strong
                and not out.get("pre")):
            out["head"] = sky_sentence(hours, now)
            out["quiet"] = True
        elif stale and not rep:
            out["head"] = NO_RADAR + out["head"]
    # forecast line: what the forecaster says after the radar part - also only today/tonight
    if fc_rows:
        hz_end, hz_txt = _horizon(now)
        cont = "כל הלילה" if hz_txt == "הלילה" else "עד סוף היום"
        wet_end = (radar_rows[-1]["show"] != "none") if radar_rows else (fc_rows[0]["show"] != "none")
        out["fc"] = f"🤖 תחזית: גשם לסירוגין {cont}" if wet_end else f"🤖 תחזית: בלי גשם {hz_txt}"
        for i, h in enumerate(fc_rows):
            if h["t"] >= hz_end:
                break
            if not wet_end and h["show"] != "none":
                ch = h["chance"] or 0
                for x in fc_rows[i + 1:i + 6]:        # the same rain continuing (contiguous only)
                    if x["show"] != h["show"]:
                        break
                    ch = max(ch, x["chance"] or 0)
                seen = ""
                if rad and not stale and i == 0:
                    seen = (" · המכ\"ם כבר רואה גשם בדרך" if on_the_way(rad, now)
                            else " · המכ\"ם עוד לא רואה אותו")
                out["fc"] = (f"🤖 תחזית: {R.rain_phrase(h['show'], h['on_off'])} {_from(h['t'], now)}, "
                             f"{chance_text(ch)}{seen}")
                break
            if wet_end and h["show"] == "none":
                out["fc"] = f"🤖 תחזית: הגשם צפוי להיגמר בערך {_at(h['t'], now)}"
                break
        if wet_end and out["fc"].endswith(cont):
            fade = _fades(fc_rows, now)
            if fade and fade["t"] < hz_end:
                out["fc"] = (f"🤖 תחזית: גשם לסירוגין עד בערך {_at(fade['t'], now)}, "
                             f"אחר כך רק אולי, עם הפסקות")
    if out.get("quiet"):
        d = (rad or {}).get("doubt")
        out["radar"] = (f"📡 רק מכ\"ם אחד מראה משהו קטן שאולי יגיע סביב {_round5(_local(d['t'])):%H:%M}. "
                        f"המכ\"ם השני והתחזית לא רואים גשם, אז כנראה לא יירד") if d else ""
        out["fc"] = next_rain(hours, now, days)
    return out
