"""python test_health.py - station fallback and the sanity check, no network."""
from datetime import datetime, timedelta
from forecaster import config, health, ims

now = datetime(2026, 12, 21, 23, 0, tzinfo=config.TZ)
ts = lambda m: (now - timedelta(minutes=m)).isoformat()
st = {"id": 22, "name": "A", "km": 1.7, "lat": 31.77, "lon": 35.2}
c = [(2.5, {"id": 23, "name": "JERUSALEM CENTRE", "lat": 31.78, "lon": 35.22, "rain": True, "temp": True})]
good = {"time": ts(30), "temp": 11.3, "rain10": 0.2, "wind": 3.5, "gust": 5, "rh": 39}
get = lambda o: (lambda sid: o)
s, o = ims.with_backup(st, {"time": ts(830), "temp": 11.2, "rain10": 0.0}, c, get(good), now)
assert (s["id"], s["primary"], o["temp"]) == (23, 22, 11.3)
s, o = ims.with_backup(st, None, c, get(good), now); assert s["id"] == 23
s, o = ims.with_backup(st, {"time": ts(20), "temp": None, "rain10": 0.5}, c, get(good), now)
assert s["id"] == 22 and o["rain10"] == 0.5 and o["temp"] == 11.3 and o["time"] == ts(20)
s, o = ims.with_backup(st, {"time": ts(20), "temp": 9.0}, c, get(good), now); assert o["temp"] == 9.0
s, o = ims.with_backup(st, {"time": ts(830), "temp": 1}, c, get({"time": ts(200), "temp": 3}), now); assert s["id"] == 22
assert health.compare((10, 21), [(10, 20)]) == []
assert health.compare((3, 16), [(8, 16), (7, 17)])[0][0] == "הנמוכה"
assert health.compare((3, 16), [(8, 16), (4, 17)]) == []
h = {}
assert health.update(h, {"x": "בעיה"}) == ""
assert "בעיה" in health.update(h, {"x": "בעיה"})
assert health.update(h, {"x": "בעיה"}) == ""
assert "הסתדר" in health.update(h, {})
assert health.update(h, {}) == ""
print("ok")
