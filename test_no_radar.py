"""python test_no_radar.py - an old or missing radar picture promises nothing (28/12). No network."""
from datetime import datetime, timedelta

from forecaster import analysis, config, messages, timeline as T

NOW = datetime.now(config.TZ)
BASE = NOW.replace(minute=0, second=0, microsecond=0)


def head(chance, wet, obs=None, report=None):
    rad = analysis.radar_off(obs, NOW)
    if report:
        rad.update(report={"t": NOW.timestamp(), "kind": report}, raining=report != "dry", rate=8.0 if report != "dry" else 0.0)
    ol = [{"t": (BASE + timedelta(hours=i)).strftime("%Y-%m-%dT%H:00"), "p": chance / 100, "mm": 1 if wet else 0,
           "temp": 15, "feels": 15, "gust": 10, "cloud": 90} for i in range(48)]
    an = {"locations": {"home": {"radar": rad, "outlook": ol}}, "_radar_loc": {}}
    return T.summary(T.build(an, {}, NOW), rad, NOW)


old = {"time": NOW.timestamp() - 55 * 60}
assert not analysis.radar_live(old, NOW) and not analysis.radar_live(None, NOW)
assert analysis.radar_live({"time": NOW.timestamp() - 20 * 60}, NOW)
s = head(60, True)
assert s["head"].startswith("אין כרגע מכ") and "60%" in s["head"] and "יורד עכשיו" not in s["head"], s
s = head(20, False)
assert s["head"].startswith("אין כרגע מכ") and "בלי גשם" in s["head"], s
assert "מכ" not in head(2, False)["head"]                 # a really dry day: just the day
gauge = {"time": (NOW - timedelta(minutes=10)).isoformat(), "rain10": 0.5}
assert head(60, True, gauge)["head"].startswith("יורד עכשיו")          # measured, not guessed
assert not analysis.radar_off(dict(gauge, time=(NOW - timedelta(minutes=50)).isoformat()), NOW)["raining"]
assert head(60, True, None, "heavy")["head"].startswith("יורד עכשיו")
assert "יורד" not in head(60, True, None, "dry")["head"]
an = {"locations": {"home": {"radar": analysis.radar_off(None, NOW)}}}
wet = {"locations": {"home": {"past": [], "future": [{"t": NOW.timestamp() + 600 * i, "rate": 20, "near": 20} for i in range(12)]}}}
assert messages.check_alerts(wet, an, {}, NOW.replace(hour=12), {"dan": ["home"]}) == []
print("no-radar tests ok")
