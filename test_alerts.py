"""Alerts and timeline for rain that passes next to the place (28/12). No network."""
import time
from datetime import datetime, timedelta
from unittest import mock

from forecaster import analysis, config, messages, timeline as T

BASE = datetime(2026, 12, 28, 9, 6, tzinfo=config.TZ)


class Clock(datetime):
    cur = BASE

    @classmethod
    def now(cls, tz=None):
        return cls.cur


def world(now, steps, cur=0.0):
    """steps: [(rate, near, filled)] every 10 minutes from the scan; cur = what falls now"""
    t0 = int(now.timestamp()) - 360
    fut = [{"t": t0 + 600 * (i + 1), "rate": r, "near": n, **({"filled": True} if f else {})} for i, (r, n, f) in enumerate(steps)]
    loc = {"past": [{"t": t0, "rate": cur, "near": cur}], "future": fut, "nearest_km": 9, "max15": 12, "approach": None}
    ol = [{"t": (now.replace(minute=0) + timedelta(hours=i)).strftime("%Y-%m-%dT%H:00"), "p": .8, "mm": 1, "temp": 15, "feels": 15,
           "gust": 40, "cloud": 90} for i in range(40)]
    Clock.cur = now
    with mock.patch.object(analysis, "datetime", Clock):
        rad = analysis.radar_now(loc, ol)
    an = {"locations": {"home": {"radar": rad, "outlook": ol}}, "_radar_loc": {"home": loc}}
    return {"locations": {"home": loc}}, an


def go(state, minute, steps, cur=0.0):
    now = BASE + timedelta(minutes=minute)
    rd, an = world(now, steps, cur)
    hours = T.build(an, {}, now)
    sm = T.summary(hours, an["locations"]["home"]["radar"], now)
    return messages.check_alerts(rd, an, state, now, {"dan": ["home"]}), hours, sm, an


DRY = [(0.0, 0.0, 0)] * 12
FAR = [(0, 0, 0)] * 2
near = FAR + [(12.0, 24.0, 1)] * 4 + [(0, 0, 0)] * 6
over = FAR + [(12.0, 24.0, 0)] * 4 + [(0, 0, 0)] * 6
mixed = FAR + [(1.0, 24.0, 0), (12.0, 24.0, 1), (1.0, 3.0, 0)] + [(0, 0, 0)] * 7
light = [(0, 0, 0)] * 4 + [(1.2, 1.5, 0)] * 2 + [(0, 0, 0)] * 6

st = {}
a, h, sm, an = go(st, 0, near)
print(a[0][0]); print(sm["head"]); print(sm["radar"])
assert len(a) == 1 and a[0][1] and "ייתכן שיגיע גם אליך" in a[0][0] and "ליד מרכז" in a[0][0]
assert "ייתכן" in sm["head"] and "ייתכן גשם חזק" in sm["radar"] and any(x.get("maybe") for x in h)
assert not go(st, 5, near)[0]                                       # same rain: no second message
a, *_ = go(st, 10, over); print(a[0][0])                            # now over the place itself: said at once
assert len(a) == 1 and a[0][1] and "יכול להתחיל" in a[0][0] and st["alert_count"] == 1
assert not go(st, 15, light)[0]                                     # one scan without it: wait
a, *_ = go(st, 20, light); print(a[0][0])
assert len(a) == 1 and not a[0][1] and "עדכון" in a[0][0] and "גשם קל" in a[0][0] and st["alert_count"] == 0
assert not go(st, 25, light)[0]                                     # one correction only
a, h, sm, _ = go(st, 30, over)                                      # and a real one right after is not silenced
assert len(a) == 1 and a[0][1] and "גשם חזק" in a[0][0] and "ייתכן" not in a[0][0]
assert sm["head"].startswith("גשם חזק מתחיל") and not any(x.get("maybe") for x in h)

st = {}                                                             # a flicker: heavy - none - heavy: no correction
go(st, 0, over)
assert not go(st, 5, DRY)[0] and not go(st, 10, over)[0] and not go(st, 15, DRY)[0]
a = go(st, 20, DRY)[0]; print(a[0][0]); assert "לא נראה גשם אחר" in a[0][0]

st = {}                                                             # it came: no correction afterwards
go(st, 0, over)
rain = [(12.0, 20.0, 0)] * 3 + [(0, 0, 0)] * 9
assert not go(st, 5, rain)[0] and "open" not in st["alerts_reg"]["dan"]

_, h, sm, an = go({}, 0, mixed)                                     # light over the place, heavy next to it
w = next(x for x in h if x["show"] != "none"); print(sm["radar"], "|", w["note"])
assert w["show"] == "light" and not w["maybe"] and w["up"] == "heavy" and an["locations"]["home"]["radar"]["peak"] < 2
late = FAR + [(1.1, 2.2, 1)] + [(0, 0, 0)] * 2 + [(14.0, 14.0, 0), (9.5, 19, 1), (36, 72, 1)] + [(0, 0, 0)] * 4
a, h, sm, _ = go({}, 0, late); print(a[0][0])                       # the real 10:32 case
assert "גשם עז" not in a[0][0] and "10:00" in a[0][0] and "לפני כן" in a[0][0]
soft = FAR + [(1.2, 2, 0)] * 3 + [(0.6, 1, 0), (10, 20, 0), (9, 20, 0)] + [(0, 0, 0)] * 4
_, h, sm, _ = go({}, 0, soft); print(sm["head"], "|", sm["radar"])
assert [x["show"] for x in h[:3]] == ["none", "light", "heavy"] and "להתחזק סביב 10:10" in sm["head"]
far = [(0, 0, 0)] * 5 + [(1.1, 2.2, 1)] + [(0, 0, 0)] * 3 + [(14.0, 20, 0)] * 2 + [(0, 0, 0)]
a = go({}, 0, far)[0]; assert "חזק" not in a[0][0]                   # heavy 95 min away: alerted when within an hour
st = {}
go(st, 0, over); go(st, 5, far); a = go(st, 10, far)[0]; print(a[0][0]); assert "מתעכב" in a[0][0]
st = {"quiet_until": time.time() + 10 ** 9}
assert not go(st, 0, near)[0]

# 29/12: it rains lightly and will get heavy (nothing was sent before 28/12 21:05 and 29/12 07:00)
wk = (1.0, 2.0, 0)
up = [wk, wk, wk, (24.0, 30, 0), (12.0, 20, 0)] + [wk] * 7
st = {}
a, h, sm, _ = go(st, 0, up, 1.0); print(a[0][0], "|", sm["head"])
assert len(a) == 1 and a[0][1] and "צפוי להתחזק סביב 09:40" in a[0][0] and st["alert_count"] == 1
assert not go(st, 5, up, 1.0)[0]                                    # said once
assert not go(st, 10, [wk] * 12, 1.0)[0] and not go(st, 15, up, 1.0)[0]      # a flicker: silent
go(st, 20, [wk] * 12, 1.0); a = go(st, 25, [wk] * 12, 1.0)[0]; print(a[0][0])
assert len(a) == 1 and not a[0][1] and "עדכון" in a[0][0] and st["alert_count"] == 0
assert not go(st, 30, [wk] * 12, 1.0)[0]
assert len(go(st, 35, up, 1.0)[0]) == 1                              # and a real one after it is not silenced
st = {}
go(st, 0, up, 1.0)
assert not go(st, 30, [(24, 30, 0)] * 12, 20.0)[0] and not go(st, 35, [wk] * 12, 1.0)[0]   # it came: no correction
assert not go({}, 0, [(6.0, 9, 0)] + up[1:], 6.0)[0]                                     # already nearly heavy: nothing new to say
assert not go({}, 0, [wk] * 8 + [(24, 30, 0)] * 4, 1.0)[0]            # more than an hour away
a = go({}, 0, [wk, wk, (12.0, 24, 1)] + [wk] * 9, 1.0)[0]; print(a[0][0]); assert "עשוי להתחזק" in a[0][0]
assert not go({"alert_mode": "off"}, 0, up, 1.0)[0]
full = lambda n: {"alert_count": n, "alert_day": "2026-12-28"}
assert go(full(6), 0, up, 1.0)[0] and not go(full(8), 0, up, 1.0)[0]    # light rain never uses up the heavy warnings
assert go(full(6), 0, over)[0] and not go(full(6), 0, light)[0] and not go(full(8), 0, over)[0]
assert "גשם קל, וצפוי להתחזק סביב 09:40" in sm["head"] and "09:40-" in sm["radar"], sm
print("alerts ok")
