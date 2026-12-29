"""python test_carry.py - Jerusalem keeps the last high scan when a new one is late (29/12). No network."""
import numpy as np
from forecaster import config, ims_radar, radar, run

J, H = "katamon", "home"


class G:
    km_per_px, h, w = 0.5, 400, 400
    def px(self, lat, lon): return (300, 300) if lon > 35 else (100, 100)


def blob(cy, cx, rad=16, k=3.0):
    y, x = np.mgrid[0:400, 0:400]
    d = np.hypot(y - cy, x - cx)
    return np.where(d < rad, k * (1.2 - d / rad), 0).astype(np.float32)


T0 = 1_800_000_000
Z = np.zeros((400, 400), np.float32)


def ims(t, cx, upper):
    """rain moving east 6 px a step over Jerusalem, seen only by the high scan"""
    n = 7
    r = radar.process(G(), [t - 600 * (n - 1 - i) for i in range(n)],
                      [blob(300, cx - 6 * (n - 1 - i)) if upper else Z for i in range(n)], src="ims", tail=ims_radar.CARRY_STEPS)
    r["upper"] = upper
    ims_radar.carry_upper(r)
    return r


def rv(t):
    return radar.process(G(), [t - 600 * (6 - i) for i in range(7)], [Z] * 7)


def cur(r): return r["locations"][J]["past"][-1]["rate"]
def at(r, t): return min(r["locations"][J]["past"] + r["locations"][J]["future"], key=lambda f: abs(f["t"] - t))["rate"]


a = ims(T0, 280, True)
assert len(a["locations"][J]["future"]) == 12 and len(a["locations"][J]["ext"]) == 4
want = {m: at(a, T0 + m * 60) for m in (0, 10, 20, 30, 60)}
run.merge_radars(a, rv(T0)); run.fill_near(a)                    # must not touch what is kept
assert want[20] > 1
for late in (5, 10, 20, 40):
    b = ims(T0 + late * 60, 0, False)
    assert b["carried_min"] == late and b["locations"][J]["upper"]
    home = [f["rate"] for f in b["locations"][H]["future"]]
    m = run.merge_radars(b, rv(T0 + late * 60))
    if late in want:
        assert abs(cur(b) - want[late]) < 0.02, (late, cur(b), want[late])
    if late in (10, 20):
        assert abs(at(b, T0 + 3600) - want[60]) < 0.02                 # the same moment, the same answer
    assert max(home) == 0 and not b["locations"][H].get("upper")    # Tel Aviv untouched
    pic = ims_radar.jlm_picture(b)
    if late in want:
        assert abs(pic["_rates"][-1][300, 300] - want[late]) < 0.02
    assert len(pic["_fc"]) == 12
    print(late, "min:", cur(b), [f["rate"] for f in b["locations"][J]["future"]][:6])
b = ims(T0 + 50 * 60, 0, False)                                    # too old: RainViewer alone, as before
assert "carried_min" not in b and cur(b) == 0 and ims_radar.jlm_picture(b) is b
c = ims(T0 + 60 * 60, 100, True)                                    # a new scan always wins: dry now
assert cur(c) == 0 and "carried_min" not in c
b = ims(T0 + 65 * 60, 0, False); assert cur(b) == 0
print("carry ok")
