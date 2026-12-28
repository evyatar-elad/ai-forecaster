"""After a rainy day: did the 20-22/12 radar changes help or hurt? Reads data/log only, no network.
    python tools/rain_check.py 2026-12-28 [2026-12-30]      (local dates; the end is not included)
1. rain hidden by "only one radar sees it" (held / held_ap): did it come?
2. radar now / +30 / +60 vs the gauges, per station, against the rain before 20/12
3. above the home: IMS (blocked rays filled) vs RainViewer vs the coast gauge
4. temperature errors ahead, with and without the learned correction, in wet hours"""
import glob
import json
import os
import statistics as S
import sys
from datetime import datetime, timedelta, timezone

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "log")
TZ = timezone(timedelta(hours=2))
CHANGE = datetime(2026, 12, 20, 14, 30, tzinfo=TZ).timestamp()
GAUGES = {"178": "home", "22": "givat_shaul"}
WET_MM, WET_R = 0.1, 0.2


def rows(name):
    for p in sorted(glob.glob(os.path.join(DATA, name + "-*.jsonl"))):
        for line in open(p, encoding="utf-8"):
            try:
                yield json.loads(line)
            except ValueError:
                pass


def hm(t):
    return datetime.fromtimestamp(t, TZ).strftime("%d/%m %H:%M")


t0 = datetime.fromisoformat(sys.argv[1]).replace(tzinfo=TZ).timestamp()
t1 = datetime.fromisoformat(sys.argv[2]).replace(tzinfo=TZ).timestamp() if len(sys.argv) > 2 else t0 + 86400
mm, temp = {}, {}                       # (place, end of 10 minutes) -> value
for r in rows("ims"):
    for k, v in r.items():
        if isinstance(v, list) and v and v[0]:
            t = int(datetime.fromisoformat(v[0]).timestamp())
            if v[1] is not None:
                mm[(k, t)] = v[1]
            if len(v) > 2 and v[2] is not None:
                temp[(k, t)] = v[2]
R = list(rows("radar"))
W = [r for r in R if t0 <= r["t"] < t1]
print(f"{hm(t0)} - {hm(t1)}: {len(W)} radar scans;", "gauge mm:",
      {k: round(sum(v for (kk, t), v in mm.items() if kk == k and t0 <= t < t1), 1) for k in ("home", "or_yehuda", "givat_shaul")})

print("\n1. hidden rain")
for k in ("home", "katamon"):
    ok, bad, lost = 0, [], []
    for r in W:
        h = (r.get("held") or {}).get(k)
        if not h:
            continue
        near = [x for x in W if abs(x["t"] - h[0]) <= 1200 and x["t"] > r["t"]]
        came = max((x[k][0] or 0 for x in near if x.get(k)), default=0) >= WET_R
        gk = "home" if k == "home" else "givat_shaul"
        came = came or any(mm.get((gk, t), 0) >= WET_MM for t in range(int(h[0] - 1200) // 600 * 600, int(h[0]) + 1201, 600))
        if came:
            first = next((x["t"] for x in W if x["t"] > r["t"] and not (x.get("held") or {}).get(k)), None)
            bad.append(f"{hm(r['t'])} -> {hm(h[0])} {h[1]} mm/h")
            lost.append((first - r["t"]) / 60 if first else 0)
        else:
            ok += 1
    print(f"  {k}: hidden rightly {ok}, hidden but it rained {len(bad)}", bad[:12], f"minutes of warning lost, median {S.median(lost):.0f}" if lost else "")
print("  'on its way' notes hidden (held_ap):", sum(bool(r.get("held_ap")) for r in W))


def score(rs, field, sid, lead, lag):
    place, h = GAUGES[sid], dict(hit=0, miss=0, fa=0)
    for r in rs:
        if r["t"] % 600 >= 300:
            continue
        v = ((r.get(field) or {}).get(sid) if lead == 0 else ((r.get(field + "_fc") or {}).get(sid) or [None, None])[lead - 1])
        base = (r.get("rv_t") or r["t"]) if field.startswith("rv") else r["t"]
        g = mm.get((place, int(base // 600 * 600 + lag + lead * 1800)))
        if v is None or g is None:
            continue
        p, w = v >= WET_R, g >= WET_MM
        h["hit"] += p and w
        h["miss"] += w and not p
        h["fa"] += p and not w
    n = sum(h.values())
    return f"{100 * h['hit'] / n:.0f}% (hit {h['hit']} miss {h['miss']} false {h['fa']})" if n else "-"


print("\n2. radar vs gauge (share right out of all wet cases): before 20/12 | this rain")
before = [r for r in R if r.get("src") == "ims" and r["t"] < CHANGE]
for sid, he in (("178", "Tel Aviv coast"), ("22", "Jerusalem")):
    for field, lag, nm in (("gauges", 600, "IMS"), ("rv_gauges", 0, "RainViewer")):
        for lead, ln in enumerate(("now", "+30", "+60")):
            print(f"  {he:15} {nm:10} {ln:4} {score(before, field, sid, lead, lag):40} | {score(W, field, sid, lead, lag)}")
print("  scans with the high (1.5 deg) sweep:", sum(bool(r.get("upper")) for r in W), "of", len(W))

print("\n3. above the home, scans where RainViewer or IMS sees rain within 3 km")
for nm, rs in (("before", before), ("now", W)):
    q = [r for r in rs if r.get("ims_home") and r.get("rv_home") and max(r["ims_home"][1] or 0, r["rv_home"][1] or 0) >= 0.5]
    if q:
        z = sum((r["ims_home"][0] or 0) < 0.1 for r in q)
        print(f"  {nm}: {len(q)} scans, IMS dry above the home in {100 * z / len(q):.0f}%, mean IMS {S.mean(r['ims_home'][0] or 0 for r in q):.2f}, "
              f"RainViewer {S.mean(r['rv_home'][0] or 0 for r in q):.2f} mm/h")

print("\n4. temperature: mean error of what we showed | of the raw models")
for k in ("home", "katamon"):
    for h in ("3", "6", "12", "24"):
        a, b = [], []
        for r in rows("temp"):
            x = (r.get("loc") or {}).get(k) or {}
            t = (r["t"] + int(h) * 3600) // 3600 * 3600
            if not t0 <= t < t1 or h not in (x.get("ahead_model") or {}) or (k, t) not in temp:
                continue
            a.append(x["ahead"][h] - temp[(k, t)])
            b.append(x["ahead_model"][h] - temp[(k, t)])
        if a:
            print(f"  {k} +{h}h n{len(a)}: {S.mean(map(abs, a)):.1f} ({S.mean(a):+.1f}) | {S.mean(map(abs, b)):.1f} ({S.mean(b):+.1f})")

print("\n5. the forecast above the place, 10-60 minutes ahead: did rain come (point radar or gauge, +-20 min)?")
for k, gk in (("home", "home"), ("katamon", "givat_shaul")):
    truth = {}                              # rain at the point as radar saw it (fill_near = exactly half of "near": skipped)
    for r in W:
        v = r.get(k)
        if v and (v[0] or 0) >= WET_R and abs((v[0] or 0) - (v[1] or 0) / 2) > 0.02:
            truth[r["t"]] = v[0]
    res = {}
    for r in W:
        nx = (r.get("next") or {}).get(k)
        if not nx:
            continue
        for lo, hi, nm in ((1.0, 8.0, "light-moderate"), (8.0, 1e9, "heavy")):
            i = next((i for i, x in enumerate(nx[:6]) if lo <= (x[0] or 0) < hi), None)
            if i is None:
                continue
            t = r["t"] + 600 * (i + 1)
            pr = max([v for x, v in truth.items() if abs(x - t) <= 1200] + [0])
            gm = max([mm.get((gk, x), 0) * 6 for x in range(int(t - 1200) // 600 * 600, int(t) + 1801, 600)])
            q = res.setdefault((nm, "next to it only" if nx[i][2] else "over the place"), [0, 0, 0])
            q[0] += 1
            q[1] += max(pr, gm) >= WET_R
            q[2] += max(pr, gm) >= 4
    for a in sorted(res):
        n, any_, strong = res[a]
        print(f"  {k} {a[0]:15} {a[1]:16} {n:4} forecasts, some rain {100 * any_ / n:.0f}%, 4+ mm/h {100 * strong / n:.0f}%")
print("\n6. alerts sent to the owner")
for r in rows("alerts"):
    if t0 <= r["t"] < t1:
        print("  ", hm(r["t"]), r["text"])
