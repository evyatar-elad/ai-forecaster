"""Learning from reality: compare what each model forecast (3-24 h ahead)
with what the IMS rain gauge measured, hour by hour, over the last N days.
The summary goes to the AI forecaster as each model's recent track record."""
import glob
import json
import os
from collections import defaultdict
from datetime import datetime, timedelta

from . import config

WET_MM = 0.3      # an hour counts as wet from 0.3 mm


def observed_hours(data_dir, loc="home", days=21):
    """{'YYYY-MM-DDTHH': mm in that hour} from the IMS log (10-minute sums)."""
    seen, out = set(), defaultdict(float)
    cutoff = datetime.now(config.TZ) - timedelta(days=days)
    for path in sorted(glob.glob(os.path.join(data_dir, "log", "ims-*.jsonl"))):
        for line in open(path, encoding="utf-8"):
            try:
                rec = json.loads(line)
                t, mm = rec[loc][0], rec[loc][1]
            except (ValueError, KeyError, TypeError, IndexError):
                continue
            if t in seen or mm is None:
                continue
            seen.add(t)
            dt = datetime.fromisoformat(t)
            if dt < cutoff:
                continue
            # a 10-minute value stamped HH:MM covers the 10 minutes before it
            h = (dt - timedelta(minutes=1)).strftime("%Y-%m-%dT%H")
            out[h] += mm
    return out


def _radar_src(data_dir):
    """the radar the bot uses now (the last log record)."""
    paths = sorted(glob.glob(os.path.join(data_dir, "log", "radar-*.jsonl")))
    try:
        return json.loads(open(paths[-1], encoding="utf-8").read().strip().splitlines()[-1]).get("src", "rv")
    except (IndexError, ValueError, OSError):
        return "rv"


def radar_bias(data_dir, days=21, station="178", src=None):
    """How much rain the radar shows above the Tel Aviv coast gauge, vs what the gauge
    measured, over hours where either saw rain. -> {"ratio": gauge/radar, "hours": n}"""
    src = src or _radar_src(data_dir)
    cutoff = datetime.now(config.TZ) - timedelta(days=days)
    rad = defaultdict(float)
    for path in sorted(glob.glob(os.path.join(data_dir, "log", "radar-*.jsonl"))):
        seen = set()
        for line in open(path, encoding="utf-8"):
            try:
                rec = json.loads(line)
                rs = rec.get("src", "rv")
                if rs == src:
                    mmh = rec["gauges"][station]
                elif src == "rv" and rec.get("rv_gauges"):
                    mmh = rec["rv_gauges"][station]     # RainViewer kept running next to IMS
                else:
                    continue
            except (ValueError, KeyError, TypeError):
                continue
            if rec["t"] in seen or mmh is None:
                continue
            seen.add(rec["t"])
            dt = datetime.fromtimestamp(rec["t"], config.TZ)
            if dt < cutoff:
                continue
            rad[(dt - timedelta(minutes=1)).strftime("%Y-%m-%dT%H")] += mmh / 6     # 10-minute frame
    obs = observed_hours(data_dir, days=days)
    hours = [h for h in rad if h in obs and (rad[h] >= 0.3 or obs[h] >= 0.3)]
    r_sum = sum(rad[h] for h in hours)
    g_sum = sum(obs[h] for h in hours)
    if len(hours) < 5 or r_sum < 0.5:
        return {"src": src, "hours": len(hours), "ratio": None, "radar_mm": round(r_sum, 1), "gauge_mm": round(g_sum, 1)}
    return {"src": src, "hours": len(hours), "ratio": round(g_sum / r_sum, 2), "radar_mm": round(r_sum, 1), "gauge_mm": round(g_sum, 1)}


GAUGE_POINT = {"dan": "home", "jlm": "givat_shaul"}


def run(data_dir, days=21):
    """Tel Aviv results at the top level (as before) + the same for Jerusalem under "jlm"."""
    res = _run(data_dir, days, "dan")
    res["jlm"] = _run(data_dir, days, "jlm")
    return res


def _run(data_dir, days, region):
    obs = observed_hours(data_dir, loc=GAUGE_POINT[region], days=days)
    if not obs:
        return {"n_hours": 0}
    stats = defaultdict(lambda: {"hit": 0, "miss": 0, "false": 0, "ok": 0})
    used = set()
    for path in sorted(glob.glob(os.path.join(data_dir, "log", "fc-*.jsonl"))):
        for line in open(path, encoding="utf-8"):
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            made = datetime.fromtimestamp(rec["t"], config.TZ)
            for row in rec.get("regions", {}).get(region, []):
                stamp, p, _mm, models = row
                hour = datetime.strptime(f"{made.year}-{stamp}", "%Y-%m-%dT%H").replace(tzinfo=config.TZ)
                lead = (hour - made).total_seconds() / 3600
                key = hour.strftime("%Y-%m-%dT%H")
                if not 3 <= lead <= 24 or key not in obs:
                    continue
                wet = obs[key] >= WET_MM
                used.add(key)
                preds = dict(models)
                preds["ensemble(p>=50%)"] = 1.0 if p >= 0.5 else 0.0
                for m, v in preds.items():
                    if v is None:
                        continue
                    f = v >= WET_MM if m != "ensemble(p>=50%)" else v > 0
                    s = stats[m]
                    s["hit" if f and wet else "miss" if wet else "false" if f else "ok"] += 1
    # the AI forecaster itself (hourly forecasts, 3-24 h ahead): wet = rain and chance >= 50%
    week = {"this": {"hit": 0, "miss": 0, "false": 0, "ok": 0}, "prev": {"hit": 0, "miss": 0, "false": 0, "ok": 0}}
    now = datetime.now(config.TZ)
    for path in sorted(glob.glob(os.path.join(data_dir, "log", "ai-*.jsonl"))):
        for line in open(path, encoding="utf-8"):
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            made = datetime.fromtimestamp(rec["t"], config.TZ)
            fc_ = rec.get("fc") or {}
            for h in (fc_.get("hours", []) if region == "dan" else (fc_.get("jlm") or {}).get("hours", [])):
                try:
                    hour = datetime.strptime(h["t"][:13], "%Y-%m-%d %H").replace(tzinfo=config.TZ)
                except (KeyError, ValueError):
                    continue
                lead = (hour - made).total_seconds() / 3600
                key = hour.strftime("%Y-%m-%dT%H")
                if not 3 <= lead <= 24 or key not in obs:
                    continue
                wet = obs[key] >= WET_MM
                used.add(key)
                f = h.get("rain") != "none" and (h.get("chance") or 0) >= 50
                k = "hit" if f and wet else "miss" if wet else "false" if f else "ok"
                stats["החזאי (Claude)"][k] += 1
                age = (now - hour).days
                if age < 7:
                    week["this"][k] += 1
                elif age < 14:
                    week["prev"][k] += 1
    res = {"n_hours": len(used), "wet_hours": sum(1 for k in used if obs[k] >= WET_MM),
           "days": days, "models": {}}
    for m, s in stats.items():
        wet = s["hit"] + s["miss"]
        fc_wet = s["hit"] + s["false"]
        res["models"][m] = {**s,
                            "caught": round(s["hit"] / wet, 2) if wet else None,          # of real rain hours
                            "false_alarm": round(s["false"] / fc_wet, 2) if fc_wet else None}
    def score(x):
        wet = x["hit"] + x["miss"]
        return round(x["hit"] / wet, 2) if wet else None
    res["ai_week"] = {"this": score(week["this"]), "prev": score(week["prev"])}
    if region == "dan":
        res["radar"] = radar_bias(data_dir, days)
        if res["radar"]["src"] != "rv":
            res["radar_rv"] = radar_bias(data_dir, days, src="rv")
    return res


def digest_lines(v, place="Tel Aviv"):
    if not v:
        return []
    jl = digest_lines(v.get("jlm"), "Jerusalem") if place == "Tel Aviv" else []
    if v.get("wet_hours", 0) < 5:
        return jl
    lines = [f"\n## Track record at {place} (IMS gauge, last {v['days']} days, forecasts 3-24h ahead, "
             f"{v['n_hours']} hours checked, {v['wet_hours']} wet)",
             "model | caught (share of real rain hours forecast wet) | false alarm (share of wet forecasts that stayed dry)"]
    for m, s in sorted(v["models"].items()):
        lines.append(f"{m} | {s['caught']} | {s['false_alarm']}")
    rb = v.get("radar") or {}
    if rb.get("ratio"):
        lines.append(f"Radar vs gauge at Tel Aviv coast: the gauge measured {rb['ratio']}x what the radar showed "
                     f"({rb['hours']} wet hours). Read radar intensities with this in mind.")
    return lines + jl


# ---------- two radar nowcasts against the gauges (owner-only trial) ----------
GAUGE_KEYS = {"178": "home", "22": "givat_shaul"}     # station id -> key in log/ims-*.jsonl
NOW_WET = 0.3          # mm/h: the nowcast says "rain"
GAUGE_WET = 0.1        # mm in 10 minutes: the gauge says "rain"


def _jsonl(data_dir, name):
    for path in sorted(glob.glob(os.path.join(data_dir, "log", f"{name}-*.jsonl"))):
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    yield json.loads(line)
                except ValueError:
                    pass


def radar_compare(data_dir, start=None):
    """RainViewer (ours) vs Rainbow.ai, now / +30 / +60 min, against 10-minute gauge rain.
    -> {"start", "end", "n_rainbow", "sources": {src: {lead: {hit, miss, fa, n, csi}}},
        "disagree": {"n", "rv", "rb"}, "wet": n}"""
    if not start:
        return None
    # every source scored over the same period: from the first IMS record (6/12), else RainViewer
    # and Rainbow carry extra days and look better than they are (13/12 mid-check)
    first_ims = next((r["t"] for r in _jsonl(data_dir, "radar") if r.get("src") == "ims"), None)
    if first_ims:
        start = max(start, first_ims)
    gauge = {}                         # (sid, end-of-interval ts) -> mm
    for r in _jsonl(data_dir, "ims"):
        for sid, k in GAUGE_KEYS.items():
            v = r.get(k)
            if v and v[1] is not None:
                try:
                    gauge[(sid, int(datetime.fromisoformat(v[0]).timestamp()))] = v[1]
                except ValueError:
                    pass
    rv, ims = {}, {}                   # (sid, frame ts) -> [now, +30, +60]
    for r in _jsonl(data_dir, "radar"):
        if r["t"] < start - 3600:
            continue
        g, gf = r.get("gauges") or {}, r.get("gauges_fc") or {}
        is_ims = r.get("src") == "ims"
        # IMS scans every 5 min: keep the :x0 scans only (a :x5 scan used to overwrite the bucket)
        if not is_ims or r["t"] % 600 < 300:
            main = ims if is_ims else rv
            for sid in GAUGE_KEYS:
                if sid in g:
                    main[(sid, r["t"] // 600 * 600)] = [g[sid]] + list(gf.get(sid) or [None, None])
        g2, gf2 = r.get("rv_gauges") or {}, r.get("rv_gauges_fc") or {}
        for sid in GAUGE_KEYS:
            if sid in g2:
                rv[(sid, r.get("rv_t", r["t"]) // 600 * 600)] = [g2[sid]] + list(gf2.get(sid) or [None, None])
    rb = {}                            # (sid, fetch ts rounded to 10 min) -> [now, +30, +60]
    for r in _jsonl(data_dir, "rainbow"):
        for sid, v in (r.get("pts") or {}).items():
            rb[(sid, (r["t"] + 300) // 600 * 600)] = v
    leads = {"now": 0, "30": 1, "60": 2}
    score = {src: {ld: {"hit": 0, "miss": 0, "fa": 0, "n": 0} for ld in leads} for src in ("ims", "rv", "rb")}
    per = {sid: {src: {"hit": 0, "miss": 0, "fa": 0, "n": 0} for src in score} for sid in GAUGE_KEYS}   # "now", by station
    dis = {"n": 0, "rv": 0, "rb": 0}
    wet = 0
    for (sid, T), mm in gauge.items():
        if T < start:
            continue
        truth = mm >= GAUGE_WET
        both = {}
        for ld, i in leads.items():
            mins = 30 * i
            # RainViewer frame labelled T matches the gauge interval ending at T;
            # Rainbow fetched at T-10 gives the minutes [T-10, T)
            p_rv = rv.get((sid, T - mins * 60))
            # an IMS scan is stamped at its start: the scan at T-10 matches the gauge's [T-10, T)
            # (checked 18/12 over 12 days at Tel Aviv coast: CSI 65% at T-10 vs 53% at T)
            p_ims = ims.get((sid, T - 600 - mins * 60))
            p_rb = rb.get((sid, T - 600 - mins * 60))
            for src, p in (("ims", p_ims), ("rv", p_rv), ("rb", p_rb)):
                val = p[i] if p and len(p) > i else None
                if val is None:
                    continue
                pred = val >= NOW_WET
                c = score[src][ld]
                c["n"] += 1
                c["hit"] += pred and truth
                c["miss"] += truth and not pred
                c["fa"] += pred and not truth
                if ld == "now":
                    q = per[sid][src]
                    q["n"] += 1
                    q["hit"] += pred and truth
                    q["miss"] += truth and not pred
                    q["fa"] += pred and not truth
                    both[src] = pred
        if truth:
            wet += 1
        if "rv" in both and "rb" in both and both["rv"] != both["rb"]:
            dis["n"] += 1
            dis["rv" if both["rv"] == truth else "rb"] += 1
    for src in list(score.values()) + list(per.values()):
        for c in src.values():
            d = c["hit"] + c["miss"] + c["fa"]
            c["csi"] = round(100 * c["hit"] / d) if d else None
    # at the owner's home: what each radar said, side by side, with his own reports
    home_rv, home_ims = {}, {}
    for r in _jsonl(data_dir, "radar"):
        if r["t"] < start - 3600 or not r.get("home"):
            continue
        if r.get("src") == "ims":
            if r["t"] % 600 < 300:
                home_ims[r["t"] // 600 * 600 + 600] = (r.get("ims_home") or r["home"])[0]   # raw IMS, start-stamped
            if r.get("rv_home"):
                home_rv[r.get("rv_t", r["t"]) // 600 * 600] = r["rv_home"][0]
        else:
            home_rv[r["t"] // 600 * 600] = r["home"][0]
    reps = [r for r in _jsonl(data_dir, "reports") if r.get("t", 0) >= start]
    home = []
    for r in _jsonl(data_dir, "rainbow"):
        v = (r.get("pts") or {}).get("home")
        if not v:
            continue
        t10 = r["t"] // 600 * 600
        rv_now = home_rv.get(t10, home_rv.get(t10 - 600))
        rep = next((x["kind"] for x in reps if abs(x["t"] - r["t"]) <= 900), None)
        ims_now = home_ims.get(t10, home_ims.get(t10 - 600))
        home.append({"t": r["t"], "rb": v, "rv": rv_now, "ims": ims_now, "rep": rep})
    out_home = home[-12:]
    return {"home": out_home, "start": int(start), "end": int(start) + 30 * 86400, "wet": wet,
            "n_rainbow": len(rb), "sources": score, "stations": per, "disagree": dis}
