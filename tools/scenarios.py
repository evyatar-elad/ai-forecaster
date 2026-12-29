"""python tools/scenarios.py OUTDIR [name ...]
Builds the real page, widget feed, Telegram /now and live box for awkward situations (from the saved
models + a made-up radar), checks that they all say the same thing, and lists the html files for
tools/shots.js. No network, sends nothing, never writes to site/ or data/."""
import copy
import html
import json
import os
import re
import shutil
import sys
import traceback
from datetime import datetime, timedelta
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
from forecaster import analysis, config, feed, messages, models, page     # noqa: E402

OUT = os.path.abspath(sys.argv[1])
shutil.copytree("static", OUT, dirs_exist_ok=True)
M = json.load(open("data/models.json", encoding="utf-8"))
models.alias_homes(M)
OL = json.load(open("data/outlook.json", encoding="utf-8"))
M["outlook"] = OL
FC = json.load(open("data/forecast.json", encoding="utf-8"))
NOW = datetime.fromtimestamp(M["fetched"], config.TZ).replace(second=0, microsecond=0) + timedelta(minutes=10)
D = (0, 0, 0)


class Clock(datetime):
    cur = None

    @classmethod
    def now(cls, tz=None):
        return cls.cur


def radar(now, cur=(0, 0), steps=(), age=6, km=None):
    t = int(now.timestamp()) - age * 60
    steps = list(steps) + [D] * (12 - len(steps))
    return {"time": t, "src": "ims", "frames": 9, "area_wet_km2": 100, "max_rate": 20,
            "motion": {"speed_kmh": 40, "from_deg": 270},
            "locations": {k: {"past": [{"t": t, "rate": cur[0], "near": cur[1]}],
                              "future": [{"t": t + 600 * (i + 1), "rate": r, "near": n, **({"filled": True} if f else {})}
                                         for i, (r, n, f) in enumerate(steps)],
                              "nearest_km": km, "max15": max([cur[1]] + [s[1] for s in steps]), "approach": None}
                          for k in config.LOCATIONS}}


day = NOW.replace(hour=12, minute=6)
if day < NOW - timedelta(hours=1):
    day += timedelta(days=1)
night = NOW.replace(hour=23, minute=52)
H, N, L = (14, 25, 0), (12, 24, 1), (1.2, 2, 0)
# name -> (now, radar kwargs or None, forecast, dry models, place)
CASES = {
    "after_midnight": (day.replace(hour=0, minute=30), dict(cur=(12, 20), steps=[(12, 20, 0), (1.2, 2, 0)], km=0), FC, False, "home"),
    "dry_day": (day, {}, None, True, "home"),
    "rain_now": (day, dict(cur=(2, 4), steps=[(2, 4, 0)] * 4, km=0), FC, False, "home"),
    "heavy_soon": (day, dict(steps=[D, H, H, H], km=8), FC, False, "home"),
    "heavy_nearby": (day, dict(steps=[D, D, N, N], km=8), FC, False, "home"),
    "light_then_heavy": (day, dict(steps=[D, L, L, L, H, H], km=8), FC, False, "home"),
    "rain_gets_heavy": (day, dict(cur=(1, 2), steps=[L, L, H, H, L], km=0), FC, False, "home"),
    "jerusalem_gets_heavy": (day, dict(cur=(1, 2), steps=[L, L, L, N, L], km=0), FC, False, "katamon"),
    "radar_stuck": (day, dict(steps=[H] * 3, age=55, km=3), FC, False, "home"),
    "no_radar": (day, None, FC, False, "home"),
    "radar_stuck_dry": (day, dict(steps=[H] * 3, age=55, km=3), None, True, "home"),
    "no_radar_gauge_wet": (day, None, FC, False, "home"),
    "no_radar_rain_later": (day, None, FC, False, "home"),
    "no_radar_night": (night, None, FC, False, "home"),
    "jerusalem_no_radar": (day, None, FC, False, "katamon"),
    "no_ai_no_radar": (day, None, None, False, "home"),
    "no_ai": (day, dict(steps=[D, L, L]), None, False, "home"),
    "midnight": (night, dict(cur=(1, 2), steps=[(1, 2, 0)] * 3, km=0), FC, False, "home"),
    "jerusalem": (day, dict(steps=[D, D, H, H], km=8), FC, False, "katamon"),
    "jerusalem_dry_night": (night, {}, None, True, "katamon"),
}
bad, made = [], []
real_outlook = analysis.hourly_outlook


def dry_outlook(*x, **kw):
    ol = real_outlook(*x, **kw)
    for h in ol:
        h.update(p=0.0, mm=0.0)
    return ol


for name in sys.argv[2:] or CASES:
    now, rk, fc, dry, key = CASES[name]
    fc = copy.deepcopy(fc)
    Clock.cur = now
    if name == "no_radar_rain_later":
        for h in fc["hours"]:
            if h["t"] < now.strftime("%Y-%m-%d 16"):
                h.update(rain="none", chance=20)
    try:
        rd = radar(now, **rk) if rk is not None else None
        with mock.patch.object(analysis, "datetime", Clock), \
                mock.patch.object(analysis, "hourly_outlook", dry_outlook if dry else real_outlook):
            m = dict(M)
            if dry:
                m["outlook"] = {r: [dict(d, p_wet=0.0, precipitation_sum=0.0) for d in v] for r, v in OL.items()}
            obs = {"obs": {key: {"time": (now - timedelta(minutes=12)).isoformat(), "rain10": 0.5}}} if "gauge_wet" in name else {}
            an = analysis.build(m, rd, now, obs)
            st = {"alert_regions": ["dan"]}
            al = messages.check_alerts(rd, an, st, now, {"dan": [key]}) if rd else []
            f = os.path.join(OUT, name + ".html")
            page.build(f, an, fc, {}, rd, now, {}, outlook_days=m["outlook"], key=key)
            j = os.path.join(OUT, name + ".json")
            feed.build(j, an, fc, now, key=key, outlook_days=m["outlook"])
            box = messages.now_box(an, fc, now, key)
            tg = messages.brief(an, fc, now, "now", key=key)
            ev = messages.brief(an, fc, now, "evening", key=key)
    except Exception:
        bad.append(f"{name}: CRASH\n{traceback.format_exc()}")
        continue
    made.append({"name": name, "file": f, "t": int(now.timestamp() * 1000)})
    raw = open(f, encoding="utf-8").read()
    seen = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"(?s)<(script|style)\b.*?</\1>", "", raw)))
    tgp = html.unescape(re.sub(r"<[^>]+>", "", tg))
    fd = json.load(open(j, encoding="utf-8"))
    head = box["head"]
    print(f"\n== {name} ({now:%d/%m %H:%M}, {key})\n   {head}\n   {box['radar']}\n   {box['fc']}")
    for where, txt in (("page", seen), ("telegram", tgp), ("widget", fd["now"]["head"])):
        if head not in txt:
            bad.append(f"{name}: the {where} does not carry the headline: {head}")
    for where, txt in (("page", seen), ("telegram", tgp), ("evening", ev), ("widget", json.dumps(fd["now"], ensure_ascii=False))):
        for w in (r"\bNone\b", r"\bnan\b", "undefined", "\u2014", r"\{[a-z_\[\]']+\}"):
            hit = re.search(w, txt)
            if hit:
                bad.append(f"{name}: '{hit.group()}' in the {where}: ...{txt[max(0, hit.start() - 40):hit.end() + 40]!r}")
    first = next((h for h in fd["hours"] if h["rain"] != "none"), None)
    if head.startswith("יורד עכשיו") and (not first or first is not fd["hours"][0]):
        bad.append(f"{name}: headline says it rains now, the hours don't")
    if rk and rk.get("age", 0) > 40 and al:
        bad.append(f"{name}: an alert from an old radar picture: {al}")
    if rk is None and "gauge_wet" not in name and head.startswith("יורד עכשיו"):
        bad.append(f"{name}: no radar at all, yet the headline states that it rains now (forecast only)")
    if rk and rk.get("age", 0) > 40 and head.startswith("בלי גשם"):
        ch = [h.get("chance") or 0 for h in (fc or {}).get("hours", []) if h["t"][:13] == now.strftime("%Y-%m-%d %H")]
        if ch and ch[0] >= 50:
            bad.append(f"{name}: an old radar picture promises dry, the forecast says {ch[0]}% this hour")
    if dry and ("🚲" in tgp or "רכיבה" in tgp and "רוח" not in tgp):
        bad.append(f"{name}: a dry day talks about riding")
json.dump(made, open(os.path.join(OUT, "pages.json"), "w"))
print("\n" + (f"PROBLEMS ({len(bad)}):\n - " + "\n - ".join(bad) if bad else "all places agree, no broken text"))
print("now:  node tools/shots.js", OUT)
sys.exit(1 if bad else 0)
