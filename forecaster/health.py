"""Automatic sanity check of our temperatures and data sources (21/12, asked by the owner).

Compares what we show with outside numbers: the IMS official city forecast (their open XML) and
the 02ws roof station and forecast in Jerusalem. For checking only - never an input to our own
forecast. 1-2 degrees between sites is normal, so only clear gaps count, and only when they show
in two checks in a row."""
import re
import time
from datetime import datetime, timedelta

import requests

from . import config, ims

HOURS = (8, 13, 18, 21)
NOW_GAP = 2.5            # degrees, against a thermometer
DAY_GAP = 4.0            # degrees, tomorrow's high / low against another forecast
XML = "https://ims.gov.il/sites/default/files/ims_data/xml_files/isr_cities.xml"
WS02 = "https://v2013.02ws.co.il/02wsjson.txt"
UA = {"User-Agent": "personal-forecaster (sanity check, 4 a day)"}
PLACES = {"home": ("תל אביב", "Tel Aviv - Yafo"), "katamon": ("ירושלים", "Jerusalem")}


def parse_ims(xml, day):
    """-> {city: (low, high)} for one date ("YYYY-MM-DD")."""
    out = {}
    for loc in re.findall(r"<Location>.*?</Location>", xml, re.S):
        name = re.search(r"<LocationNameEng>(.*?)<", loc)
        for u in re.findall(r"<TimeUnitData>.*?</TimeUnitData>", loc, re.S):
            if name and re.search(r"<Date>\s*" + day, u):
                v = dict(re.findall(r"<ElementName>(.*?)</ElementName>\s*<ElementValue>(.*?)<", u))
                try:
                    out[name.group(1).strip()] = (float(v["Minimum temperature"]), float(v["Maximum temperature"]))
                except (KeyError, ValueError):
                    pass
    return out


def parse_02ws(j, day):
    """-> (temperature now, (low, high) of that date or None)."""
    d = datetime.fromisoformat(day)
    row = next((x for x in j.get("forecastDays") or [] if x.get("date") == f"{d.day}/{d.month}"
                or x.get("date") == f"{d:%d/%m}"), None)
    return float(j["current"]["temp"]), (float(row["TempLow"]), float(row["TempHigh"])) if row else None


def ours(an, key, day):
    """-> (now, (low, high) of that date or None when we don't have the whole day)."""
    ol = an["locations"][key].get("outlook") or []
    t = [h["temp"] for h in ol if h["t"][:10] == day and h.get("temp") is not None]
    return (ol[0].get("temp") if ol else None), ((min(t), max(t)) if len(t) >= 20 else None)


def compare(mine, others, now_t=None):
    """mine/others = (low, high); -> list of (what, ours, theirs) where every other source
    disagrees with us in the same direction by DAY_GAP or more."""
    bad = []
    for i, what in enumerate(("הנמוכה", "הגבוהה")):
        gaps = [mine[i] - o[i] for o in others]
        if gaps and (all(g >= DAY_GAP for g in gaps) or all(g <= -DAY_GAP for g in gaps)):
            bad.append((what, mine[i], sum(o[i] for o in others) / len(others)))
    return bad


def check(an, ims_res, state, now):
    """-> ({problem id: text}, facts for the log)."""
    day = (now + timedelta(days=1)).strftime("%Y-%m-%d")
    found, facts = {}, {"errors": [], "places": {}}
    xml, ws = {}, None
    try:
        r = requests.get(XML, timeout=30, headers=UA)
        r.raise_for_status()
        xml = parse_ims(r.content.decode("iso-8859-8", "replace"), day)
        if not xml:
            facts["errors"].append("ims xml: no data for tomorrow")
    except Exception as ex:
        facts["errors"].append("ims xml: " + type(ex).__name__)
    try:
        ws = parse_02ws(requests.get(WS02, timeout=20, headers=UA).json()["jws"], day)
    except Exception as ex:
        facts["errors"].append("02ws: " + type(ex).__name__)
    for key, (he, city) in PLACES.items():
        t, mine = ours(an, key, day)
        others = [xml[city]] if city in xml else []
        f = facts["places"][key] = {"now": t, "tomorrow": mine, "ims": xml.get(city)}
        if key == "katamon" and ws:
            f["ws02_now"], f["ws02"] = ws
            if ws[1]:
                others.append(ws[1])
            if t is not None and abs(t - ws[0]) >= NOW_GAP:
                found["now:" + key] = f"הטמפ' עכשיו ב{he}: אצלנו {t:.0f}°, בתחנה של ירושמיים {ws[0]:.0f}°"
        for what, a, b in (compare(mine, others) if mine else []):
            found[f"day:{key}:{what}"] = f"הטמפ' {what} מחר ב{he}: אצלנו {a:.0f}°, באחרים {b:.0f}°"
        st, ob = ((ims_res or {}).get("map") or {}).get(key), ((ims_res or {}).get("obs") or {}).get(key)
        f["station"] = [(st or {}).get("name"), (ob or {}).get("time"), (ob or {}).get("temp")]
        if st and st.get("primary"):
            found["station:" + key] = (f"תחנת {st['primary_name']} לא מדווחת. ב{he} עברנו לבד לתחנת {st['name']}, "
                                       "ואין צורך לעשות כלום")
        elif not ims.fresh(ob, now) or ob.get("temp") is None:
            found["station:" + key] = f"אין מדידת טמפ' עדכנית ב{he} ואין תחנה חלופית קרובה. מוצג המודל, בלי תיקון"
    ai_t = (state.get("ai_meta") or {}).get("t", 0)
    if time.time() - ai_t > 14 * 3600:
        found["ai"] = "הניתוח של החזאי לא התעדכן יותר מ-14 שעות"
    if state.get("ims_radar_error"):
        found["radar"] = "מכ\"ם השירות המטאורולוגי לא מגיע. עובדים על RainViewer"
    return found, facts


def update(h, found):
    """h = saved state {"seen": {id: count}, "told": {id: text}}. -> message or ""."""
    seen = {k: h.get("seen", {}).get(k, 0) + 1 for k in found}
    told = dict(h.get("told", {}))
    new = [k for k in found if seen[k] >= 2 and k not in told]
    over = [k for k in told if k not in found]
    lines = []
    if new:
        lines += ["🩺 <b>בדיקת תקינות</b>"] + [f"⚠️ {found[k]}" for k in new]
    if over:
        lines += [f"✅ הסתדר: {told[k]}" for k in over]
    for k in new:
        told[k] = found[k]
    for k in over:
        del told[k]
    h["seen"], h["told"] = seen, told
    return "\n".join(lines)
