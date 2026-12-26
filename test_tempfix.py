"""tempfix without network: learned hour-of-day error, weather similarity, caps, table, yesterday."""
import json
import os
import tempfile
from datetime import datetime, timedelta

from forecaster import analysis, config, tempfix

now = datetime(2026, 12, 20, 18, 5, tzinfo=config.TZ)
d = tempfile.mkdtemp()
os.makedirs(os.path.join(d, "log"))
base = now.replace(minute=0)
with open(os.path.join(d, "log", "tmodel-2026-12.jsonl"), "w") as m, open(os.path.join(d, "log", "ims-2026-12.jsonl"), "w") as s:
    for i in range(1, 24 * 6):
        t = base - timedelta(hours=i)
        wet, night = i > 72, t.hour < 7 or t.hour >= 17         # rainy days first, then dry clear ones
        err = 0.5 if wet else (-3.0 if night else -1.0)
        m.write(json.dumps({"t": int(t.timestamp()), "katamon": [10 + err, 95 if wet else 5, 0.8 if wet else 0.0]}) + "\n")
        s.write(json.dumps({"t": 0, "katamon": [t.isoformat(), 0, 10, 1]}) + "\n")
h = tempfix.load(d, now)["katamon"]
ts = now.timestamp()
assert len(h) == 24 * 6 - 1
assert -3.0 <= tempfix.bias(h, ts, 2, 5, 0) < -2.3                # clear night: strong
assert -1.4 < tempfix.bias(h, ts, 12, 5, 0) < -0.6                # clear day: weak
assert abs(tempfix.bias(h, ts, 2, 95, 0.8)) < 0.8                 # rain after a dry spell: almost none
assert tempfix.bias(h[:10], ts, 2, 5, 0) == 0                     # too little history
assert tempfix.bias([dict(r, err=-9) for r in h], ts, 2, 5, 0) == -tempfix.CAP
ol = [{"t": (base + timedelta(hours=i)).strftime("%Y-%m-%dT%H:00"), "temp": 7.0, "feels": 5.0, "feels_at": 4.0,
       "wind": 5.0, "rh": 60, "cloud": 5, "p": 0.0} for i in range(48)]
tempfix.apply(ol, h, now)
fx = analysis.fix_with_station(ol, {"time": now.isoformat(), "temp": 11.0, "wind": 1.0}, now)
assert ol[0]["temp"] == 11.0 and ol[0]["temp_model"] == 7.0 and fx     # now = the station, the raw model kept
assert 9.3 < ol[10]["temp"] <= 10.0 and ol[10]["temp_model"] == 7.0    # 04:00: learned
raw = {"jlm": [{"date": "2026-12-22", "temperature_2m_min": 6.0, "temperature_2m_max": 14.0, "cloud_cover_mean": 5, "p_wet": 0}]}
dh = [{"day": (now - timedelta(days=i)).date(), "cloud": 5, "p": 0, "err": (-3.0, -1.0)} for i in range(1, 9)]
fxd = tempfix.days(raw, {"days": {"jlm": dh}}, now)
wet = {"jlm": [dict(raw["jlm"][0], p_wet=0.8)]}
assert tempfix.days(wet, {"days": {"jlm": dh}}, now) == wet             # a rainy day is left alone
assert tempfix.days(raw, {"days": {"jlm": dh[:2]}}, now) == raw         # too few days
assert raw["jlm"][0]["temperature_2m_min"] == 6.0 and 8.3 < fxd["jlm"][0]["temperature_2m_min"] <= 9.0
assert tempfix.yesterday(h, now) == 10 and tempfix.days(None, {}, now) is None
assert tempfix.key_of("or_yehuda") is None and tempfix.key_of("home") == "home"
print("tempfix ok")
