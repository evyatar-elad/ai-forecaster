"""Old vs new nowcast on real rain from the IMS radar archive (22/12, after the false "rain at 20:05").
For rainy times: 7 past frames -> +30/+60 forecast vs what the radar really saw then, on every pixel
within 60 km of the radar. Prints numbers only. OLD = the radar.py given as argv[1]."""
import importlib.util, json, os, sys
from datetime import datetime, timezone
import numpy as np
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from forecaster import ims_radar, radar
spec = importlib.util.spec_from_file_location("forecaster.radar_old", sys.argv[1])
old = importlib.util.module_from_spec(spec); spec.loader.exec_module(old)

wet = set()
for fn in os.listdir(f"{ROOT}/data/log"):
    if fn.startswith("ims-"):
        for line in open(f"{ROOT}/data/log/{fn}"):
            v = json.loads(line).get("home")
            if v and v[1] and v[1] >= 0.1:
                wet.add(int(datetime.fromisoformat(v[0]).timestamp()) // 600 * 600)
s = ims_radar._s()
files = sorted((datetime.strptime(ts, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc).timestamp(), p)
               for p, ts in ims_radar.NAME.findall(s.get(ims_radar.LIST, timeout=90).text))
T = np.array([f[0] for f in files])
wet = [t for t in sorted(wet) if t > T[0] + 7200]
cases = wet[::max(1, len(wet) // 30)][:30]
print("wet spells", len(wet), "cases", len(cases), flush=True)
cache, tot = {}, {}


def frame(t):
    i = int(np.abs(T - t).argmin())
    if abs(T[i] - t) > 200:
        return None
    p = files[i][1]
    if p not in cache:
        cache[p] = ims_radar._read(p)
    return cache[p]


for t in cases:
    try:
        fr = [frame(t + 600 * k) for k in (-6, -5, -4, -3, -2, -1, 0, 3, 6)]
    except Exception as ex:
        print("read failed", type(ex).__name__); continue
    if any(f is None for f in fr):
        continue
    g = ims_radar._grid
    past, truth = fr[:7], {3: fr[7], 6: fr[8]}
    yy, xx = np.mgrid[0:g.h, 0:g.w]
    area = np.hypot(yy - g.h / 2, xx - g.w / 2) * g.km_per_px <= 60
    a = old.nowcast(old.drop_static(g, [x.copy() for x in past]))[1]
    n = radar.process(g, [t + 600 * k for k in range(-6, 1)], [x.copy() for x in past])["_fc"]
    line = []
    for k in (3, 6):
        w = (truth[k] >= 0.2)[area]
        for nm, f in (("old", a), ("new", n)):
            q = (f[k - 1] >= 0.2)[area]
            v = np.array([(q & w).sum(), (~q & w).sum(), (q & ~w).sum()])
            tot[(k, nm)] = tot.get((k, nm), 0) + v
            line.append(f"+{k}0 {nm} {v[0] / max(1, v.sum()):.2f}")
    print(datetime.fromtimestamp(t, timezone.utc).strftime("%d/%m %H:%M"), *line, flush=True)
    if len(cache) > 40:
        cache.clear()
for (k, nm), v in tot.items():
    print(f"TOTAL +{k}0 {nm}: hit {v[0]} miss {v[1]} false {v[2]} CSI {v[0] / v.sum():.3f}")
