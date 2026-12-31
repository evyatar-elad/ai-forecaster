"""python test_wear.py - the clothes list: every item once, nothing lost, for every kind of day. No network."""
import itertools
from datetime import datetime
from forecaster import config, render as R

DAY = "2026-12-30"
KINDS = [(t, p, g) for t in (3, 7, 10, 14, 18, 23, 28) for p in (0.0, 0.5) for g in (10, 45)]


def outlook(kinds):
    out = []
    for (_l, a, b), (t, p, g) in zip(R.PARTS, kinds):
        out += [{"t": f"{DAY}T{h:02d}:00", "temp": t, "feels": t, "wind": 10, "gust": g, "p": p} for h in range(a, b)]
    return out


def rows(kinds, hour=0, keep=False, whole=None):
    now = datetime(2026, 12, 30, hour, 30, tzinfo=config.TZ)
    ol = outlook(kinds)
    return R.wear_split(ol, DAY, now, whole or {"layers": ["tshirt"], "shoes": "rain", "umbrella": "yes"}, keep), \
        R.wear_parts(ol, DAY, now)


coat = {R.WEAR[c] for c in R.COATS}
seen = {}
for hour in (0, 12, 17):
    for kinds in itertools.product(KINDS, repeat=3):
        rs, parts = rows(kinds, hour)
        flat = [it for _l, its in rs for it in its]
        assert len(flat) == len(set(flat)), (kinds, rs)                    # nothing is written twice
        assert len(coat & set(flat)) <= 1 and all(its for _l, its in rs), (kinds, rs)
        assert (len(rs) == 1) == (rs[0][0] == ""), rs
        for lab, w in parts:                                               # each part still gets all it needs
            for one in lab.split(" ו"):
                got = {it for l, its in rs if l in ("", "כל היום") or one in l for it in its}
                need = set(R.layer_items(w))
                assert need - coat <= got and bool(need & coat) == bool(got & coat), (kinds, one, need, rs)
        shape = tuple(l for l, _i in rs)
        seen.setdefault(shape, (hour, kinds, rs))
for shape, (hour, kinds, rs) in seen.items():
    print(f"{hour:02d}:30", " || ".join((l + ": " if l else "") + ", ".join(t for _i, t in its) for l, its in rs))

rs, _ = rows([(13, .9, 20), (17.5, .1, 20), (13, .1, 20)])                    # the user's screenshot, 30/12 00:30
print("screenshot:", rs)
assert [l for l, _i in rs] == ["כל היום", "להוסיף בבוקר ובערב"] and rs[1][1] == [R.WEAR["raincoat"]]
ai = {"layers": ["tshirt", "coat"], "shoes": "regular", "umbrella": "no"}
assert rows([(18, 0, 10)] * 3, keep=True, whole=ai)[0] == [("", R.wear_items(ai))]    # same all day: the forecaster's own list

# 31/12: rain in the timeline (radar: chance None) and a low chance in the models -> a raincoat too
def seg(a, b, chance=None, show="light"):
    t = lambda x: datetime(2026, 12, 30, int(x), int(x % 1 * 60), tzinfo=config.TZ)
    return {"t": t(a), "end": t(b), "show": show, "chance": chance}


RC, CO = R.WEAR["raincoat"], R.WEAR["coat"]
flat = lambda rs: [it for _l, its in rs for it in its]
for temps in itertools.product((3, 7, 10, 14, 18, 23, 28), repeat=3):
    for hour, s in ((0, seg(.5, 1.5)), (4, seg(4.5, 6.5)), (8, seg(8.5, 9)), (10, seg(10.7, 12.3)), (13, seg(14, 15)),
                    (17, seg(17.5, 19)), (22, seg(22.5, 23.5)), (23, seg(23.5, 23.9)), (9, seg(18, 20, 60)), (0, seg(2, 4, 85))):
        for keep, w in ((False, None), (True, ai), (True, {"layers": ["tshirt"], "shoes": "rain", "umbrella": "yes"}),
                        (True, {"layers": ["tshirt", "warm_coat"], "shoes": "rain", "umbrella": "yes"})):
            now, ol = datetime(2026, 12, 30, hour, 30, tzinfo=config.TZ), outlook([(t, 0.1, 10) for t in temps])
            whole = R.wear_for_day(w or {"layers": ["tshirt"]}, [s], now)
            rs = R.wear_split(ol, DAY, now, whole, keep, hours=[s])
            f = flat(rs)
            assert len(f) == len(set(f)) and len(coat & set(f)) <= 1 and all(i for _l, i in rs), (temps, s, rs)
            if not (s["chance"] and s["t"].hour < 6):                      # a night forecast is not for the day's clothes
                assert {RC, R.WEAR["warm_coat"]} & set(f), (temps, hour, keep, rs)
            else:
                assert RC not in f, (temps, rs)
            for no in (seg(9, 10, 40), seg(9, 10, None, "none")):          # low chance or dry: nothing changes
                assert R.wear_split(ol, DAY, now, whole, keep, hours=[no]) == R.wear_split(ol, DAY, now, whole, keep)
for temps, hour, s in (((18, 18, 18), 8, seg(8.5, 9)), ((14, 18, 14), 8, seg(8.5, 9)), ((18, 18, 18), 0, seg(.5, 1)),
                       ((13, 17.5, 13), 0, seg(.5, 1)), ((18, 18, 14), 0, seg(.5, 1)), ((7, 10, 7), 13, seg(14, 15))):
    now = datetime(2026, 12, 30, hour, 30, tzinfo=config.TZ)
    rs = R.wear_split(outlook([(t, 0.1, 10) for t in temps]), DAY, now, R.wear_for_day({"layers": ["tshirt"]}, [s], now), hours=[s])
    print("radar rain", temps, f"{hour}:30", " || ".join(l + ": " + ", ".join(t for _i, t in its) for l, its in rs))
print("wear ok", len(seen), "shapes")
