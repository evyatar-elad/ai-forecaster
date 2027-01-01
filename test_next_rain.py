"""python test_next_rain.py - what the free-text answers are told about the next rain (1/1). No network."""
from datetime import datetime, timedelta

from forecaster import ai, analysis, config, messages, timeline as T

NOW = datetime.now(config.TZ).replace(hour=9, minute=17, second=0, microsecond=0)
BASE = NOW.replace(minute=0)


def loc(wet=()):
    ol = [{"t": (BASE + timedelta(hours=i)).strftime("%Y-%m-%dT%H:00"), "p": 0.8 if i in wet else 0.0, "mm": 1 if i in wet else 0,
           "temp": 12, "feels": 12, "gust": 10, "cloud": 10} for i in range(39)]
    return {"radar": analysis.radar_off(None, NOW), "outlook": ol}


def table(ps):
    return [{"date": f"{NOW + timedelta(days=i):%Y-%m-%d}", "p_wet": p} for i, p in enumerate(ps)]


def d(i):
    x = NOW + timedelta(days=i)
    return f"({x.day}/{x.month})"


JLM, TLV = table([0, 0, 0, 0, 0, .09, .45, .75, .71, .44]), table([0, 0, 0, 0, 0, .46, .81, .93, .88, .56])
an = {"locations": {"home": loc(), "katamon": loc()}, "days": {"dan": TLV, "jlm": JLM}, "_radar_loc": {}}
txt = messages.timeline_text(an, None, NOW)                       # the answer of 1/1: a Jerusalem question from the owner
ta, jlm = txt.split("\n\n")
assert "ירושלים" in jlm.split("\n")[0] and "ירושלים" not in ta, txt
line = lambda s: [x for x in s.split("\n") if "הגשם הבא" in x]
assert len(line(jlm)) == 1 and d(7) in line(jlm)[0] and "אולי כבר" in line(jlm)[0] and d(6) in line(jlm)[0], jlm
assert len(line(ta)) == 1 and d(6) in line(ta)[0] and d(5) in line(ta)[0], ta
first = messages.timeline_text(an, None, NOW, key="katamon").split("\n\n")
assert "ירושלים" in first[0] and "ירושלים" not in first[1]
assert "יבש עד יום" in line(jlm)[0] and line(jlm)[0].index(d(5)) < line(jlm)[0].index(d(7))      # dry through the day before the first "maybe"
hrs = lambda wet=(): T.build({"locations": {"home": loc(wet)}, "_radar_loc": {}}, {}, NOW)
for reg in (JLM, TLV):                                            # never another day than the site
    site = T.next_rain(hrs(), NOW, reg)
    assert site.split("ביום ")[1] in T.next_rain_line(hrs(), NOW, reg), site
assert "מחר" in T.next_rain_line(hrs((30,)), NOW, JLM)           # rain inside the hours wins
assert T.next_rain_line(hrs((0, 1)), NOW, JLM) == "" or "הגשם הבא" in T.next_rain_line(hrs((0, 1)), NOW, JLM)
assert T.next_rain_line(hrs(), NOW, table([0] * 10)) == f"לא צפוי גשם לפחות עד ביום {T.R.DAYS_FULL[(NOW + timedelta(days=9)).weekday()]} {d(9)}."
assert T.next_rain_line(hrs(), NOW, table([0] * 6 + [.4] + [0] * 3)).startswith("יבש עד יום")
assert T.next_rain_line(hrs(), NOW, None) == ""
assert "סוף הנתונים" in ai.QA
print(txt)
print("next rain ok")
