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
print("wear ok", len(seen), "shapes")
