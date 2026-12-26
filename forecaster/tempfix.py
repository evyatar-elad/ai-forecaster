"""Learned temperature correction (26/12, the owner approved): the models' error at each hour of the
day, learned from the last weeks against the IMS stations, applied to every forecast hour. The
10-day table learns from its own past highs and lows (`days`). No AI, no extra downloads.

The error depends on the weather, not only on the hour: on clear nights the models run 2-3 degrees
too cold in Jerusalem, in rain they run slightly warm there. A plain "average of the last days"
would add 2.5 degrees on the first rainy day after a dry week. So every past hour is weighted by how
similar it is: hour of day, clouds, rain chance, and how recent.

Backtest on the model runs of 2-26/12 (6-48 h ahead, mean absolute error, before -> after):
Tel Aviv dry 1.30 -> 0.99, rain 1.03 -> 0.96; Jerusalem dry 1.97 -> 1.34, rain 0.87 -> 0.65.

History: data/log/tmodel-YYYY-MM.jsonl, one row per hour {t, key: [model temp, cloud %, rain chance]};
the station's temperature comes from data/log/ims-*.jsonl. data/log/tdays-*.jsonl: the table's
forecast for tomorrow, one row per region each evening.
or_yehuda is left out: its station (Bet Dagan) is a cold open field at night, not the town."""
import json
import os
from datetime import datetime, timedelta

from . import config

KEYS = ("home", "givatayim", "givat_shaul", "katamon")
KEEP_DAYS = 21
HALF_LIFE = 4.0          # days
CLOUD, RAIN = 30.0, 0.2  # how fast similarity falls with the difference in clouds / rain chance
SHRINK = 0.2             # little similar history -> little correction
CAP = 3.5                # degrees
MIN_ROWS = 24            # hours of history before correcting anything
WET_DAY = 0.5            # chance of rain in the day from which the 10-day table is left alone
DAY_HALF_LIFE, DAY_SHRINK = 7.0, 0.5
_cache = {}


def _rows(data, name, now):
    out = []
    for m in sorted({f"{now - timedelta(days=KEEP_DAYS):%Y-%m}", f"{now:%Y-%m}"}):
        try:
            with open(os.path.join(data, "log", f"{name}-{m}.jsonl"), encoding="utf-8") as f:
                for line in f:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        pass
        except FileNotFoundError:
            pass
    return out


def _day_errors(data, obs, now):
    """-> {region: [{day, cloud, p, err: (low, high)}]}: the table as it was the evening before,
    minus the station's lowest and highest reading of that day (only days measured almost fully)."""
    ext = {}
    for reg, k in config.REGION_REP.items():
        for t, v in obs.get(k, {}).items():
            ext.setdefault((reg, datetime.fromtimestamp(t, config.TZ).strftime("%Y-%m-%d")), []).append(v)
    out = {reg: {} for reg in config.REGION_REP}
    for r in _rows(data, "tdays", now):
        v = ext.get((r["reg"], r["date"])) or []
        if len(v) >= 80 and r["reg"] in out:
            out[r["reg"]][r["date"]] = {"day": datetime.fromisoformat(r["date"]).date(), "cloud": 50 if r["cloud"] is None else r["cloud"],
                                        "p": r["p"] or 0, "err": (r["min"] - min(v), r["max"] - max(v))}
    return {reg: list(v.values()) for reg, v in out.items()}


def load(data, now):
    """-> {key: [{t, h, err, cloud, p, obs}], "days": ...}, re-read once in 10 minutes."""
    slot = int(now.timestamp()) // 600
    if _cache.get("slot") == slot:
        return _cache["hist"]
    since = now.timestamp() - KEEP_DAYS * 86400
    obs = {k: {} for k in KEYS}
    for r in _rows(data, "ims", now):
        for k in KEYS:
            v = r.get(k)
            if v and v[0] and len(v) > 2 and v[2] is not None:
                obs[k][int(datetime.fromisoformat(v[0]).timestamp())] = v[2]
    hist = {k: {} for k in KEYS}
    for r in _rows(data, "tmodel", now):
        if r["t"] < since:
            continue
        for k in KEYS:
            v = r.get(k)
            if not v or v[0] is None:
                continue
            o = next((obs[k][r["t"] + s] for s in (0, -600, 600) if r["t"] + s in obs[k]), None)
            if o is not None:
                hist[k][r["t"]] = {"t": r["t"], "h": datetime.fromtimestamp(r["t"], config.TZ).hour,
                                   "err": v[0] - o, "cloud": v[1], "p": v[2], "obs": o}
    hist = {k: list(v.values()) for k, v in hist.items()}
    hist["days"] = _day_errors(data, obs, now)
    _cache.update(slot=slot, hist=hist)
    return hist


def bias(rows, now_ts, hour, cloud, p):
    """the models' expected error (model minus station) at this hour of the day in this weather."""
    if len(rows) < MIN_ROWS:
        return 0.0
    cloud, a, b = 50 if cloud is None else cloud, 0.0, SHRINK
    for r in rows:
        dh = min((r["h"] - hour) % 24, (hour - r["h"]) % 24)
        if dh > 2 or r["t"] > now_ts:
            continue
        w = ((1.0, 0.7, 0.3)[dh] * 0.5 ** ((now_ts - r["t"]) / 86400 / HALF_LIFE)
             / (1 + (((50 if r["cloud"] is None else r["cloud"]) - cloud) / CLOUD) ** 2 + ((r["p"] - (p or 0)) / RAIN) ** 2))
        a += w * r["err"]
        b += w
    return max(-CAP, min(CAP, a / b))


def key_of(k):
    """the base point whose history fits this place (friends' homes: the nearest one), or None."""
    from . import models
    b = k if k in config.BASE_KEYS else models.nearest_base(k)
    if b == "or_yehuda" and k != b:      # a home near there: the city's correction, not the field station's
        b = "home"
    return b if b in KEYS else None


def apply(ol, rows, now):
    """correct the hourly rows in place; temp_model/feels_model keep the models' own values."""
    from .analysis import feels_like
    for row in ol:
        if row.get("temp") is None:
            continue
        b = bias(rows, now.timestamp(), int(row["t"][11:13]), row.get("cloud"), row.get("p"))
        row["temp_model"], row["feels_model"], row["learned"] = row["temp"], row.get("feels"), round(-b, 1)
        row["temp"] = round(row["temp"] - b, 1)
        if row.get("feels_at") is not None:
            row["feels_at"] = round(row["feels_at"] - b, 1)
        row["feels"] = feels_like(row["temp"], row.get("rh"), row["wind"])


def day_bias(rows, today, cloud, i):
    """the 10-day table's own error, from past dry days: i = 0 low, 1 high."""
    a, b = 0.0, DAY_SHRINK
    n_used = 0
    for r in rows:
        n = (today - r["day"]).days
        if n < 1 or r["p"] >= WET_DAY:
            continue
        w = 0.5 ** (n / DAY_HALF_LIFE) / (1 + ((r["cloud"] - (50 if cloud is None else cloud)) / 40) ** 2)
        a, b, n_used = a + w * r["err"][i], b + w, n_used + 1
    return max(-CAP, min(CAP, a / b)) if n_used >= 3 else 0.0


def days(outlook, hist, now):
    """the 10-day table with corrected lows and highs. -> a copy. It has its own error (another
    mix of models, and a day's extreme is not an hour), so the hourly correction does not fit it.
    Rainy days stay as they are: correcting them made them worse (backtest 26/12)."""
    if not isinstance(outlook, dict):
        return outlook
    out = {}
    for reg, rows in outlook.items():
        h = (hist.get("days") or {}).get(reg) or []
        out[reg] = [dict(r) for r in rows]
        for r in out[reg]:
            if (r.get("p_wet") or 0) >= WET_DAY:
                continue
            for i, part in enumerate(("min", "max")):
                b = day_bias(h, now.date(), r.get("cloud_cover_mean"), i)
                for v in (f"temperature_2m_{part}", f"apparent_temperature_{part}"):
                    if r.get(v) is not None:
                        r[v] = round(r[v] - b, 1)
    return out


def yesterday(rows, now):
    """what the station measured at this hour yesterday, or None."""
    t = int((now - timedelta(days=1)).replace(minute=0, second=0, microsecond=0).timestamp())
    return next((r["obs"] for r in rows if r["t"] == t), None)
