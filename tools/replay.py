"""python tools/replay.py 2026-12-28 [--key katamon] [--all]
Runs TODAY'S code over the radar forecasts logged on a real day (data/log/radar-*, field "next",
kept since 28/12/2026) and prints, in order, every Telegram alert it would send, next to the site's
headline at that minute. READ THEM IN ORDER, as the person who gets them. Automatic checks at the end.
No network. --all prints the headline of every scan. Not covered: how the radar forecast itself is made
(motion, standing echoes): that needs the frames, see .github/workflows/nowcast-diag.yml."""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from forecaster import analysis, config, messages, timeline as T     # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("day")
ap.add_argument("--key", default="home", choices=["home", "katamon"])
ap.add_argument("--all", action="store_true")
a = ap.parse_args()
D0 = datetime.fromisoformat(a.day).replace(tzinfo=config.TZ)
t0, t1 = D0.timestamp(), (D0 + timedelta(days=1)).timestamp()


def rows(name):
    p = os.path.join(ROOT, "data", "log", f"{name}-{a.day[:7]}.jsonl")
    if not os.path.exists(p):
        return []
    return [r for r in (json.loads(x) for x in open(p, encoding="utf-8")) if t0 <= r["t"] < t1]


class Clock(datetime):
    cur = None

    @classmethod
    def now(cls, tz=None):
        return cls.cur


def hm(t):
    return datetime.fromtimestamp(t, config.TZ).strftime("%H:%M")


gauge = [(r["t"], r[a.key]) for r in rows("ims") if r.get(a.key)]
scans = [r for r in rows("radar") if (r.get("next") or {}).get(a.key)]
if not scans:
    sys.exit("no logged forecasts for this day (they are kept since 28/12/2026)")
wet = [r["t"] for r in scans if (r[a.key][0] or 0) >= 0.5]
wet += [datetime.fromisoformat(g[0]).timestamp() for _t, g in gauge if (g[1] or 0) >= 0.1]
reg = "dan" if a.key == "home" else "jlm"
st = {"alert_regions": [reg]}
sent, flags = [], []
for r in scans:
    now = datetime.fromtimestamp(r["t"] + 400, config.TZ)
    Clock.cur = now
    steps = r["next"][a.key]
    fut = [{"t": r["t"] + 600 * (i + 1), "rate": x[0], "near": x[1], **({"filled": True} if x[2] else {})}
           for i, x in enumerate(steps)]
    loc = {"past": [{"t": r["t"], "rate": r[a.key][0], "near": r[a.key][1]}], "future": fut,
           "nearest_km": None, "max15": 0, "approach": None}
    g = next((g for t, g in reversed(gauge) if t <= now.timestamp()), None)
    obs = {"time": g[0], "rain10": g[1]} if g else None
    ol = [{"t": (now.replace(minute=0) + timedelta(hours=i)).strftime("%Y-%m-%dT%H:00"), "p": .5, "mm": 1,
           "temp": 15, "feels": 15, "gust": 30, "cloud": 90} for i in range(40)]
    with mock.patch.object(analysis, "datetime", Clock):
        rad = analysis.radar_now(loc, ol, obs)
    an = {"locations": {a.key: {"radar": rad, "outlook": ol}}, "_radar_loc": {a.key: loc}}
    hours = T.build(an, {}, now, loc=a.key, region=reg)
    sm = T.summary(hours, rad, now)
    out = messages.check_alerts({"locations": {a.key: loc}}, an, st, now, {reg: [a.key]})
    if a.all or out:
        print(f"{now:%H:%M}  site: {sm['head']}")
        if a.all:
            print("       ", sm["radar"])
    if steps[0][1] >= 0.5 and all(x[:2] == steps[0][:2] for x in steps):
        flags.append(f"{now:%H:%M} frozen forecast: the same rain in all {len(steps)} steps")
    for text, sound in out:
        plain = re.sub(r"<[^>]+>", "", text)
        print("     " + ("🔔 " if sound else "🔕 ") + plain.replace("\n", " | "))
        sent.append((now.timestamp(), plain))
        said = re.findall(r"סביב (\d\d:\d\d)", plain)
        if sound and said:
            near = [f for f in fut if abs(f["t"] - D0.timestamp() - (int(said[0][:2]) * 60 + int(said[0][3:])) * 60) <= 600]
            top = max([f["rate"] or 0 for f in near] + [0])
            if re.search("גשם (חזק|עז)", plain) and top < 8:
                flags.append(f"{now:%H:%M} says heavy at {said[0]}, the forecast there is {top:.1f} mm/h")
            if re.search("גשם (חזק|עז)", plain) and not re.search("(חזק|עז|להתחזק)", sm["head"] + sm["radar"].split("⚠")[0]):
                flags.append(f"{now:%H:%M} heavy in Telegram, not on the site: {sm['head']}")
            t = D0.timestamp() + (int(said[0][:2]) * 60 + int(said[0][3:])) * 60
            ok = any(abs(w - t) <= 1500 for w in wet)
            print(f"        -> rain within 25 min of {said[0]}: {'YES' if ok else 'no'}")
for (x, p), (y, q) in zip(sent, sent[1:]):
    if y - x < 30 * 60:
        flags.append(f"{hm(x)} and {hm(y)}: two messages within 30 minutes")
print(f"\n{len(scans)} scans, {len(sent)} messages")
print("really sent that day (owner):" if a.key == "home" else "", *(
    [f"\n   {hm(r['t'])} {re.sub(r'<[^>]+>', '', r['text'])}" for r in rows("alerts")] if a.key == "home" else []))
print("CHECK THESE:" if flags else "automatic checks: nothing found", *("\n   " + f for f in flags))
