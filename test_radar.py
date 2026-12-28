"""python test_radar.py - broken frames, standing echoes, moving rain, single-radar rain. No network."""
import time
from datetime import datetime, timedelta
import numpy as np
from forecaster import analysis, config, radar, run


class G:
    km_per_px, h, w = 0.5, 400, 400
    def px(self, lat, lon): return 120, 120


rng = np.random.default_rng(1)


def blob(cy, cx, rad, k=3.0):
    y, x = np.mgrid[0:400, 0:400]
    d = np.hypot(y - cy, x - cx)
    return np.where(d < rad, k * (1.2 - d / rad), 0).astype(np.float32)


def series(frames):
    g, now = G(), int(time.time())
    r = radar.process(g, [now - 600 * (len(frames) - 1 - i) for i in range(len(frames))], frames)
    loc = r["locations"]["home"]
    return r, max(f["rate"] for f in loc["future"]), loc


Z = np.zeros((400, 400), np.float32)
# a real cell, 36 km/h towards the point: must still arrive (at about +60 min)
cell = [blob(120, 280 - 12 * i, 14) for i in range(9)]
r, mx, loc = series(cell)
assert mx > 0.5, mx
t0 = next(f["t"] for f in loc["future"] if f["rate"] >= 0.2)
assert 20 * 60 <= t0 - r["time"] <= 70 * 60, (t0 - r["time"]) / 60
# the same, small and slow (12 km/h), right next to the point: still arrives
_, mx, _ = series([blob(120, 170 - 4 * i, 8) for i in range(9)])
assert mx > 0.3, mx
# 22/12: standing echo + broken frames -> nothing travels to the point, the echo stays on the map
rs = [Z] * 9
for i in range(5, 9):
    rs[i] = blob(200, 200, 5)
rs[3] = blob(20, 330, 25)
r, mx, loc = series(rs)
assert mx < 0.05 and loc["approach"] is None, (mx, loc["approach"])
assert r["_rates"][3].max() == 0 and r["_rates"][-1].max() > 1 and r["_fc"][5].max() > 1
# 28/12: showers one after the other over the same spot, on a rainy day: not a standing echo
train = [blob(120, 120 + (3 if i % 2 else -3), 8, 20) + blob(160 + 2 * i, 170 + 2 * i, 25) for i in range(9)]
r, _, loc = series(train)
assert not radar.split_standing(train, 0.5).any() and r["_rates"][-1][120, 120] > 1
assert radar.split_standing([blob(120, 120, 8, 20)] * 9, 0.5).any()      # the same alone: an echo
# rain that is brand new in the newest frame is never dropped
r, _, _ = series([Z] * 8 + [blob(120, 120, 15)])
assert r["locations"]["home"]["past"][-1]["rate"] > 1

# single-radar rain far ahead, models dry -> held; near, confirmed or likely -> shown
now = datetime.now(config.TZ)
ol = lambda p: [{"t": (now + timedelta(hours=h)).strftime("%Y-%m-%dT%H:00"), "p": p} for h in range(-1, 6)]
def mk(first, one=True, near=0.0):
    ts = int(now.timestamp())
    return {"past": [{"t": ts, "rate": 0.0, "near": near}], "approach": None,
            "future": [{"t": ts + 600 * i, "rate": 1.0 if first <= i < first + 3 else 0.0,
                        "near": 2.0 if first <= i < first + 3 else 0.0, "one": one} for i in range(1, 13)]}
def shown(l, p):
    analysis.hold_unconfirmed(l, ol(p), now)
    return max(f["rate"] for f in l["future"])
l = mk(6); assert shown(l, 0.0) == 0 and l["doubt"]["peak"] == 1.0
assert shown(l, 0.5) == 1.0 and "doubt" not in l          # restored when the models change their mind
assert shown(mk(6, one=False), 0.0) == 1.0
assert shown(mk(1), 0.0) == 1.0
assert shown(mk(6, near=1.0), 0.0) == 1.0
print("ok")
