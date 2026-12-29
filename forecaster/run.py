"""Main loop. One GitHub Actions job runs this for ~5.5 hours, then the
workflow starts the next job. Every ~5 minutes: radar + alerts + Telegram
commands; every hour: models; 4 times a day (and on big changes): the AI
forecast; 06:30 morning brief, 20:30 outlook for tomorrow.

The web site goes to the gh-pages branch as a single force-pushed commit
(images every few minutes would bloat main's history); state and logs are
committed to main."""
import argparse
import html
import json
import secrets
import os
import shutil
import subprocess
import tempfile
import time
import traceback
from datetime import datetime, timedelta

import requests

from . import trip as TRIP
from . import ai, analysis, config, db, feed, health, ims, ims_radar, maps, messages, models, page, radar, rainbow, render, telegram, tempfix, timeline, verify

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
SITE = os.path.join(ROOT, "site")          # built here, pushed to gh-pages
STATE = os.path.join(DATA, "state.json")
USERS = os.path.join(DATA, "users.json")
MAKAM = ("/makam", "/macam", "/radar", "מכם", "מכ\"ם", "makam", "macam")
FRIEND_QA_PER_DAY = 3
FRIEND_QA_MONTH_USD = 15.0


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


PRIVATE_STATE = ("qa_hist", "trip")      # the repo is public: the owner's free-text questions stay in memory only


def public_state(st):
    return {k: v for k, v in st.items() if k not in PRIVATE_STATE}


NEAR_FILL = 2.0     # mm/h within 3 km while the point reads dry


def fill_near(radar_data):
    """Both radars have a blind strip over central Tel Aviv (RainViewer seems to get Israel from the
    same IMS radar): the point reads 0 while heavy rain shows 1-2 km away (6/12 evening: 0 at the
    point, 15-25 mm/h within 3 km, heavy rain outside). When the point is dry but there is
    >= NEAR_FILL mm/h within 3 km, assume it rains here too at half that strength, and mark it
    ("probably") - decided with the owner, 6/12."""
    for loc in (radar_data or {}).get("locations", {}).values():
        for f in loc["past"] + loc["future"]:
            if (f["rate"] or 0) < 0.2 and (f["near"] or 0) >= NEAR_FILL:
                f["rate"] = round(f["near"] * 0.5, 2)
                f["filled"] = True


def _rss_mb():
    try:
        with open("/proc/self/status") as f:
            return next(int(l.split()[1]) // 1024 for l in f if l.startswith("VmRSS"))
    except Exception:
        return 0


def scale_radar(r, f):
    """apply a learned intensity correction (gauge / radar) to one radar's places."""
    if not r or not f or f == 1:
        return
    for loc in r["locations"].values():
        for x in loc["past"] + loc["future"]:
            x["rate"] = round((x["rate"] or 0) * f, 2)
            x["near"] = round((x["near"] or 0) * f, 2)
        loc["max15"] = round((loc.get("max15") or 0) * f, 2)


def merge_radars(ims, rv, f_ims=1.0, f_rv=1.0):
    """Two radars, each with its own learned intensity correction (13/12 mid-check: IMS 1.46,
    RainViewer 2.28 - one factor for both under-read RainViewer's rain).
    - Tel Aviv area: per place and 10-minute step the wetter of the two (the IMS blind strip
      over central Tel Aviv reads 0 inside rain).
    - Jerusalem: RainViewer only - the IMS 0.3-degree scan is blocked by the Judean hills
      (0 hits out of 179 wet 10-minute spells at Givat Ram, 6-13/12).
    Steps are matched to the nearest RainViewer step in time (not by rounding), so the
    current moment is never left without RainViewer's value. Raw IMS stays in ims_rate/ims_near."""
    upper = bool(ims.get("upper"))
    for key, loc in ims["locations"].items():
        other = rv["locations"].get(key)
        if not other:
            continue
        # 20/12: with the 1.5-degree scan merged in, IMS sees over the hills -> the wetter of the two
        jlm = key in config.LOCATIONS and config.LOCATIONS[key][3] == "jlm" and not (upper or loc.get("upper"))
        osteps = other["past"] + other["future"]
        for f in loc["past"] + loc["future"]:
            f["ims_rate"], f["ims_near"] = f["rate"], f["near"]
            o = min(osteps, key=lambda x: abs(x["t"] - f["t"])) if osteps else None
            if o is not None and abs(o["t"] - f["t"]) > 420:
                o = None
            a, an = (f["rate"] or 0) * f_ims, (f["near"] or 0) * f_ims
            if o is None:
                f["rate"], f["near"] = (0.0, 0.0) if jlm else (round(a, 2), round(an, 2))
                continue
            b, bn = (o["rate"] or 0) * f_rv, (o["near"] or 0) * f_rv
            # one radar has rain here and the other is dry for 3 km around (analysis.hold_unconfirmed)
            f["one"] = (a < 0.2 and an < 0.2) != (b < 0.2 and bn < 0.2)
            f["rate"], f["near"] = (round(b, 2), round(bn, 2)) if jlm else (round(max(a, b), 2), round(max(an, bn), 2))
        loc["ap_one"] = other.get("nearest_km") is None        # the other radar is dry everywhere
        loc["max15"] = round(max((loc.get("max15") or 0) * f_ims, (other.get("max15") or 0) * f_rv), 2)
        if jlm:
            loc["nearest_km"], loc["approach"] = other.get("nearest_km"), other.get("approach")

def append_log(name, rec, now):
    path = os.path.join(DATA, "log", f"{name}-{now:%Y-%m}.jsonl")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")


def git(*args, cwd=ROOT, check=True):
    return subprocess.run(["git", *args], cwd=cwd, check=check, capture_output=True, text=True)


def commit_data(msg):
    git("add", "data")
    if git("diff", "--cached", "--quiet", check=False).returncode == 0:
        return
    git("commit", "-q", "-m", msg)
    for i in range(4):
        r = git("push", "-q", "origin", "HEAD:main", check=False)
        if r.returncode == 0:
            return
        git("pull", "-q", "--rebase", "-X", "ours", "origin", "main", check=False)
        time.sleep(3 * (i + 1))
    print("push failed:", r.stderr[-300:])


def publish_site():
    """force-push site/ as a single commit to gh-pages."""
    if not os.path.exists(os.path.join(SITE, "index.html")):
        print("site not built yet, not publishing")
        return
    url = git("remote", "get-url", "origin").stdout.strip()
    tok = os.environ.get("GITHUB_TOKEN")
    if tok and url.startswith("https://github.com/"):
        url = url.replace("https://", f"https://x-access-token:{tok}@")
    tmp = tempfile.mkdtemp()
    try:
        shutil.copytree(SITE, tmp, dirs_exist_ok=True)
        open(os.path.join(tmp, ".nojekyll"), "w").close()
        git("init", "-q", "-b", "gh-pages", cwd=tmp)
        git("add", "-A", cwd=tmp)
        git("-c", "user.name=forecaster", "-c", "user.email=forecaster@users.noreply.github.com",
            "commit", "-q", "-m", "site", cwd=tmp)
        r = git("push", "-q", "-f", url, "gh-pages", cwd=tmp, check=False)
        if r.returncode:
            print("site push failed:", r.stderr[-300:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class Bot:
    def __init__(self, dry=False):
        self.dry = dry
        self.s = requests.Session()
        self.state = load(STATE, {})
        ai.BLOCKED.update(self.state.get("ai_blocked") or {})      # a spent API limit survives restarts
        self.models = None
        self.radar = None
        self.radar_rv = None
        self.an = None
        self.fc = load(os.path.join(DATA, "forecast.json"), None)
        if self.fc and "hours" not in self.fc:    # old format -> redo
            self.fc = None
        self.syn_text = self.state.get("syn_text")
        self.outlook = load(os.path.join(DATA, "outlook.json"), None)
        self.outlook_fx = self.outlook           # with the learned temperature correction (attach_extras)
        self.ims = None
        self.verify = load(os.path.join(DATA, "verification.json"), None)
        self.users = {}                       # friends: chat id -> record (Supabase or local file)
        # the owner's trip abroad: private, memory + Supabase only (see trip.py)
        self.trip = {"plan": [], "plan_t": 0, "geo": {}, "fc": {}, "fc_t": 0, "radar": {}, "radar_t": 0,
                     "ai": None, "ai_t": 0, "texts": {}, "html_t": 0, "shown": False}
        self.sync_users()
        self.status = ""
        os.makedirs(SITE, exist_ok=True)

    # ---- steps ----
    def step_models(self, now):
        last = self.state.get("models_t", 0)
        if not self.models:                         # restart: reuse the saved data if still fresh
            self.models = load(os.path.join(DATA, "models.json"), None)
        models.alias_homes(self.models)             # homes use the nearest fixed point (new homes at once)
        missing = [k for k in config.BASE_KEYS if k not in ((self.models or {}).get("hours") or {})]
        fresh = time.time() - last < 55 * 60
        if self.models and fresh and not missing:
            return False
        if fresh and missing and time.time() - self.state.get("models_try_t", 0) < 4 * 60:
            return False                            # a new home: fetch soon, but not every loop
        self.state["models_try_t"] = int(time.time())
        if time.time() < self.state.get("models_backoff", 0):
            return False
        try:
            self.models = models.run(self.s)
            self.state["models_t"] = int(time.time())
            self.state.pop("models_error", None)
            save(os.path.join(DATA, "models.json"), self.models)
            models.alias_homes(self.models)
            self.status = ""
        except Exception as e:
            msg = f"{e.__class__.__name__}: {e}"[:300]
            print("models failed:", msg)
            self.state["models_error"] = {"t": int(time.time()), "err": msg}
            # rate limited: wait 30 minutes instead of hammering the API every tick
            self.state["models_backoff"] = int(time.time()) + (30 * 60 if "429" in msg else 10 * 60)
            if time.time() - last > 3 * 3600:
                self.status = "נתוני תוכנות החיזוי לא התעדכנו כבר כמה שעות; מוצג המידע האחרון. המכ\"ם מתעדכן כרגיל."
            return False
        return True

    def step_outlook(self):
        if isinstance(self.outlook, list):           # old format: Tel Aviv only
            self.outlook = None
        if self.outlook and "jlm" in self.outlook and time.time() - self.state.get("outlook_t", 0) < 3 * 3600:
            return
        if time.time() < self.state.get("outlook_backoff", 0):      # 28/12: 20 refused requests in 100 minutes
            return
        self.state["outlook_backoff"] = int(time.time()) + 30 * 60   # stays only when the next line fails
        self.outlook = models.fetch_outlooks(self.s)
        self.state.pop("outlook_backoff", None)
        self.state["outlook_t"] = int(time.time())
        save(os.path.join(DATA, "outlook.json"), self.outlook)

    def step_ims(self, now):
        if self.ims and time.time() - self.state.get("ims_t", 0) < 9 * 60:
            return
        self.state["ims_t"] = int(time.time())
        try:
            res = ims.run(self.s, os.path.join(DATA, "ims_stations.json"))
        except Exception as ex:
            res = {"ok": False, "error": f"{ex.__class__.__name__}: {ex}"[:300], "shape": ims.token_shape()}
        self.ims = res if res.get("ok") or not self.ims else self.ims
        self.state["ims"] = {"ok": res.get("ok"), "error": res.get("error"), "map": res.get("map"),
                             "n_stations": res.get("n_stations"), "shape": res.get("shape"),
                             "t": int(time.time())}
        if res.get("ok"):
            rec = {"t": res["t"]}
            for k, o in res["obs"].items():
                if o:
                    rec[k] = [o.get("time"), o.get("rain10"), o.get("temp"), o.get("wind")]
            append_log("ims", rec, now)

    def send_makam(self, chat, key):
        """/makam: a radar picture around this home (now, +30, +60 min). Free: no AI."""
        if not self.radar or "_grid" not in self.radar or key not in config.LOCATIONS:
            msg = "אין כרגע תמונת מכ\"ם, נסה/י שוב בעוד כמה דקות."
            telegram.send_to(chat, msg) if chat else telegram.send(self.state, msg)
            return
        _n, lat, lon, _r, _e = config.LOCATIONS[key]
        path = os.path.join(tempfile.gettempdir(), f"makam-{key}.png")
        pic = ims_radar.jlm_picture(self.radar) if _r == "jlm" else self.radar
        maps.home_radar_png(path, pic, lat, lon)
        age = int((time.time() - self.radar["time"]) / 60)
        cap = (f"📡 המכ\"ם מעל הבית (העיגול האדום). מימין: התמונה האחרונה (לפני {age} דק'), "
               "ואז התחזית שלנו לעוד חצי שעה ולעוד שעה.\n"
               "תכלת = טפטוף · כחול = גשם קל-בינוני · צהוב-כתום = חזק · אדום = עז")
        telegram.send_photo(self.state, path, cap, chat=chat)

    def step_rainbow(self, now):
        """owner-only trial: Rainbow.ai nowcast above the two verification gauges."""
        smap = (self.ims or {}).get("map") or (self.state.get("ims") or {}).get("map") or {}
        st = ims.gauge_points(smap)
        st["home"] = (config.LOCATIONS["home"][1], config.LOCATIONS["home"][2])
        rb = self.state.setdefault("rainbow", {})
        rec = rainbow.run(self.s, st, rb)
        if rec:
            append_log("rainbow", rec, now)

    def step_verify(self):
        if self.verify and time.time() - self.state.get("verify_t", 0) < 6 * 3600:
            # the radar trial is cheap: refresh it every 30 minutes
            if (self.state.get("rainbow") or {}).get("start") and (
                    "radars" not in self.verify or time.time() - self.state.get("radars_t", 0) > 1800):
                self.verify["radars"] = verify.radar_compare(DATA, self.state["rainbow"]["start"])
                self.state["radars_t"] = int(time.time())
            return
        self.verify = verify.run(DATA)
        self.verify["radars"] = verify.radar_compare(DATA, (self.state.get("rainbow") or {}).get("start"))
        self.state["verify_t"] = int(time.time())
        save(os.path.join(DATA, "verification.json"), self.verify)

    def step_radar(self):
        try:
            gauges = {}
            # right after a restart self.ims is still empty: use the saved station map
            smap = (self.ims or {}).get("map") or (self.state.get("ims") or {}).get("map") or {}
            gauges = ims.gauge_points(smap)
        except Exception as e:
            print("radar gauges failed:", e)
            gauges = {}
        # RainViewer: backup, the live-map overlay, and the radar comparison
        rv = None
        try:
            rv = radar.run(self.s, gauges)
        except Exception as e:
            print("rainviewer failed:", e)
        # the IMS radar (Bet Dagan, with their permission): the main source when it works
        r = None
        if ims_radar.enabled():
            try:
                r = ims_radar.run(extra=gauges)
                self.state.pop("ims_radar_error", None)
                from . import ims_pvol
                self.state["pvol"] = dict(ims_pvol.status, upper=bool(r.get("upper")))
            except Exception as e:
                msg = f"{e.__class__.__name__}: {e}"[:200]
                print("IMS radar failed:", msg)
                self.state["ims_radar_error"] = {"t": int(time.time()), "err": msg}
        f_ims, f_rv = self.radar_factors()
        if r is not None and rv is not None:
            merge_radars(r, rv, f_ims, f_rv)
        elif rv is not None:
            scale_radar(rv, f_rv)
        r = r or rv
        if r is None:
            return False
        fill_near(r)
        self.radar_rv = rv
        new = not self.radar or r["time"] != self.radar["time"] or r.get("src") != self.radar.get("src")
        self.radar = r
        return new

    def log_obs(self, now):
        rec = {"t": self.radar["time"], "src": self.radar.get("src", "rv")}
        if self.radar.get("upper"):
            rec["upper"] = True                         # IMS frames include the 1.5-degree scan
        elif "carried_min" in self.radar:
            rec["carried"] = self.radar["carried_min"]  # Jerusalem continues the scan from so many minutes ago
        for k, loc in self.radar["locations"].items():
            p = loc["past"][-1]
            rec[k] = [p["rate"], p["near"]]
        held = {k: [loc["doubt"]["t"], loc["doubt"]["peak"]]      # rain hidden by analysis.hold_unconfirmed:
                for k, loc in self.radar["locations"].items() if loc.get("doubt")}   # was it right?
        held_ap = [k for k, loc in self.radar["locations"].items() if loc.get("held_ap")]
        if held:
            rec["held"] = held
        if held_ap:
            rec["held_ap"] = held_ap
        # the whole forecast above the two main places, step by step: [rate, within 3 km, 1 = only next to it]
        rec["next"] = {k: [[f["rate"], f["near"], int(bool(f.get("filled") and (f["rate"] or 0) >= 0.2))]
                           for f in self.radar["locations"][k]["future"]]
                       for k in ("home", "katamon") if k in self.radar["locations"]}
        hp = self.radar["locations"].get("home", {}).get("past", [{}])[-1]
        if "ims_rate" in hp:                          # IMS alone above the home (blind-strip count)
            rec["ims_home"] = [hp["ims_rate"], hp.get("ims_near")]
        if self.radar.get("gauges"):
            rec["gauges"] = self.radar["gauges"]      # radar above each IMS station (station id -> mm/h)
            rec["gauges_fc"] = self.radar.get("gauges_fc")   # our nowcast there for +30/+60 min
        rv = getattr(self, "radar_rv", None)
        if rv and rv is not self.radar:               # RainViewer alongside, for the comparison
            rec["rv_t"] = rv["time"]
            rec["rv_gauges"], rec["rv_gauges_fc"] = rv.get("gauges"), rv.get("gauges_fc")
            p = rv["locations"]["home"]["past"][-1]
            rec["rv_home"] = [p["rate"], p["near"]]
        append_log("radar", rec, now)

    def log_fc(self, now):
        rec = {"t": int(time.time()), "regions": {}}
        for reg, r in self.an["regions"].items():
            rec["regions"][reg] = [[h["t"][5:13], h["p"], h["mm"], h["models"]] for h in r["outlook"][:36]]
        append_log("fc", rec, now)

    def attach_extras(self, now):
        """what analysis.build needs next to the hourly models: the learned temperature error
        (tempfix) and the 10-day table, already corrected. self.outlook itself stays raw (saved)."""
        hist = tempfix.load(DATA, now)
        self.outlook_fx = tempfix.days(self.outlook, hist, now)
        if self.models is not None:
            self.models["_tfix"], self.models["outlook"] = hist, self.outlook_fx

    def log_tmodel(self, now):
        """once an hour: the models' own temperature, clouds and rain chance (tempfix learns from it)."""
        hk = now.strftime("%Y-%m-%dT%H")
        if self.state.get("tmodel_log_h") == hk or not self.an:
            return
        self.state["tmodel_log_h"] = hk
        rec = {"t": int(now.replace(minute=0, second=0, microsecond=0).timestamp())}
        for k in tempfix.KEYS:
            ol = (self.an["locations"].get(k) or {}).get("outlook") or []
            if ol and ol[0]["t"][:13] == hk:
                rec[k] = [ol[0].get("temp_model", ol[0]["temp"]), ol[0]["cloud"], ol[0]["p"]]
        append_log("tmodel", rec, now)
        day = (now + timedelta(days=1)).strftime("%Y-%m-%d")
        if now.hour >= 20 and self.state.get("tdays_log") != day and isinstance(self.outlook, dict):
            self.state["tdays_log"] = day
            for reg, rows in self.outlook.items():
                r = next((x for x in rows if x["date"] == day and x.get("temperature_2m_min") is not None), None)
                if r:
                    append_log("tdays", {"date": day, "reg": reg, "min": r["temperature_2m_min"], "max": r["temperature_2m_max"],
                                         "cloud": r.get("cloud_cover_mean"), "p": r.get("p_wet")}, now)

    def log_temp(self, now):
        """18/12, once an hour: model vs station temperature and "feels like" (did the station fix
        help?), and the 02ws (Yerushamayim) Jerusalem roof station + their forecast, as a yardstick.
        Numbers only. Reviewed after a week (25/12)."""
        hk = now.strftime("%Y-%m-%dT%H")
        if self.state.get("temp_log_h") == hk or not self.an:
            return
        self.state["temp_log_h"] = hk
        rec = {"t": int(now.timestamp()), "loc": {}}
        for k in config.BASE_KEYS:
            loc = self.an["locations"].get(k) or {}
            ol, obs = loc.get("outlook") or [], loc.get("obs") or {}
            if not ol:
                continue
            r0 = ol[0]
            ahead = {str(n): ol[n]["temp"] for n in (3, 6, 12, 24, 36) if len(ol) > n}
            raw = {n: ol[int(n)].get("temp_model", ol[int(n)]["temp"]) for n in ahead}      # without any correction
            rec["loc"][k] = {"model": [r0.get("temp_model", r0["temp"]), r0.get("feels_model", r0.get("feels")), r0.get("wind")],
                             "shown": [r0["temp"], r0.get("feels")], "ahead": ahead, "ahead_model": raw,
                             "station": [obs.get("time"), obs.get("temp"), obs.get("wind"), obs.get("rh")]}
        try:
            j = requests.get("https://v2013.02ws.co.il/02wsjson.txt", timeout=20,
                             headers={"User-Agent": "personal-forecaster (comparison, hourly)"}).json()["jws"]
            c, fl = j.get("current") or {}, j.get("feelslike") or {}
            fh = {}
            for h in j.get("forecastHours") or []:
                dt = (int(h["currentDateTime"]) - now.timestamp()) / 3600
                for n in (3, 6, 12):
                    if abs(dt - n) < 0.5:
                        fh[str(n)] = float(h["temp"])
            rec["ws02"] = {"time": c.get("time"), "temp": float(c["temp"]), "feels": float(fl.get("value")),
                           "wind": float(c.get("windspd10min") or 0), "ahead": fh}
        except Exception as ex:
            rec["ws02_err"] = type(ex).__name__
        append_log("temp", rec, now)

    def step_health(self, now):
        """21/12 (the owner asked): a sanity check four times a day against outside numbers.
        Free (no AI). A problem is reported once it shows in two checks in a row, quietly, and
        again only when it is over."""
        slot = f"{now:%Y-%m-%d}-{now.hour}"
        if now.hour not in health.HOURS or self.state.get("health_slot") == slot or not self.an:
            return
        self.state["health_slot"] = slot
        found, facts = health.check(self.an, self.ims, self.state, now)
        for f in facts["errors"]:
            print("health source failed:", f)
        append_log("health", {"t": int(now.timestamp()), "found": found, "facts": facts}, now)
        h = self.state.setdefault("health", {})
        msg = health.update(h, found)
        h["t"] = int(now.timestamp())
        if msg:
            telegram.send(self.state, msg, silent=True)

    def want_ai(self, now):
        st = self.state
        today = now.strftime("%Y-%m-%d")
        if st.get("ai_day") != today:
            st["ai_day"], st["ai_count"] = today, 0
        if st.get("ai_count", 0) >= 8 or not self.an:
            return None
        if ai.blocked_text():          # the API account is out of money: don't knock every tick
            return None
        st.pop("ai_blocked", None)
        last = st.get("ai_t", 0)
        slot = f"{today}-{now.hour}"
        if now.hour in config.AI_HOURS and st.get("ai_slot") != slot:
            st["ai_slot"] = slot
            return "scheduled"
        if not self.fc:
            return "first"
        # the last good analysis is old (an outage, a spent API limit): try again, at most hourly
        if time.time() - (st.get("ai_meta") or {}).get("t", 0) > 6 * 3600 and time.time() - last > 3600:
            return "stale"
        # big change in the rain chance for the next 12 h since the last analysis
        p = max((h["p"] for h in self.an["regions"]["dan"]["outlook"][:12]), default=0)
        if abs(p - st.get("ai_p12", p)) >= 0.35 and time.time() - last > 2 * 3600:
            return "change"
        return None

    def step_ai(self, now, reason):
        print("AI:", reason)
        syn_path = os.path.join(SITE, "synoptic.png")
        if not os.path.exists(syn_path) or time.time() - self.state.get("syn_t", 0) > 5 * 3600:
            try:   # the synoptic grid is a heavy request: at most every 5 hours
                self.syn_text = maps.synoptic_png(syn_path, self.s, now)
                self.state["syn_text"] = self.syn_text
                self.state["syn_t"] = int(time.time())
            except Exception as e:
                print("synoptic failed:", e)
        rad_path = os.path.join(SITE, "radar.png")
        if self.radar:
            maps.radar_png(rad_path, self.radar)
        digest = analysis.ai_digest(self.an, self.models, self.radar, self.syn_text, ims_data=self.ims, verify_data=self.verify)
        fc, meta = ai.forecast(digest, [syn_path] + ([rad_path] if analysis.radar_live(self.radar, now) else []), now.strftime("%A %d/%m/%Y %H:%M"),
                               usage_path=os.path.join(DATA, "ai_usage.json"))
        st = self.state
        st["ai_t"] = int(time.time())
        st["ai_count"] = st.get("ai_count", 0) + 1
        st["ai_p12"] = max((h["p"] for h in self.an["regions"]["dan"]["outlook"][:12]), default=0)
        if fc:
            self.fc = fc
            st["ai_meta"] = meta
            save(os.path.join(DATA, "forecast.json"), fc)
            append_log("ai", {"t": meta["t"], "reason": reason, "fc": fc}, now)
        else:
            print("AI failed:", meta)
            st["ai_error"] = f"{now:%d/%m %H:%M}: {meta}"
            self.note_ai_block()

    def note_ai_block(self):
        """tell the owner once per block, and keep it across restarts."""
        txt = ai.blocked_text()
        if not txt:
            return
        st = self.state
        st["ai_blocked"] = dict(ai.BLOCKED)
        key = f'{ai.BLOCKED.get("why")}:{ai.BLOCKED.get("until")}'
        if st.get("ai_block_told") != key:
            st["ai_block_told"] = key
            telegram.send(st, "⚠️ " + txt + "\nאפשר להגדיל את התקרה ב-Console של Anthropic (Workspace של החזאי).")

    def setup_telegram(self):
        ver = 6
        if not self.state.get("tg_user"):
            me = telegram.call("getMe")
            if me:
                self.state["tg_user"] = me.get("username")
        if self.state.get("tg_cmds") != ver:
            if telegram.call("setMyCommands", commands=[{"command": c, "description": d}
                                                        for c, d in messages.COMMANDS]):
                self.state["tg_cmds"] = ver

    def handle_commands(self, now, wait=0):
        events = telegram.poll(self.state, wait)
        for ev in events:
            if ev["chat"] == self.state.get("tg_chat"):
                self.owner_event(ev, now)
            else:
                self.friend_event(ev, now)
        if events:
            save(STATE, public_state(self.state))

    def owner_event(self, ev, now):
        if ev.get("data"):                       # approve / reject a friend
            act, _, cid = ev["data"].partition(":")
            if act in ("ok", "no") and cid not in self.users:
                self.sync_users()                # signed up on the site a moment ago
            if act in ("ok", "no") and cid in self.users:
                self.decide_friend(cid, act == "ok", now)
            return
        if not ev["text"]:
            return
        if ev["text"].lower().startswith("/start link_"):
            self.link_telegram(ev["text"].split("link_", 1)[1].strip(), ev["chat"], ev.get("name"), now)
            return
        for raw in [ev["text"]]:
            c = raw.split("@")[0].strip().lower()
            st = self.state
            rep_kind = None
            if c.startswith("#btn:rep:"):
                rep_kind = c.split(":")[-1]
            elif not c.startswith("/"):
                rep_kind = messages.report_from_text(raw)
            if rep_kind:     # if he mentions it, use it quietly (no reporting duty, no buttons)
                self.record_report(rep_kind, now)
            if c.startswith("#btn:"):
                continue
            if c in ("/start", "/help", "עזרה"):
                telegram.send(st, messages.HELP + "\n\n<b>התראות עכשיו:</b> "
                              + messages.MODE_HE[st.get("alert_mode", "smart")])
            elif c in MAKAM:
                self.send_makam(None, "home")
            elif c in ("/trip", "טיול"):
                texts = self.trip.get("texts") or {}
                d = now.date().isoformat()
                pick = texts.get(d) or (texts[min(texts)] if texts else None)
                nxt = texts.get((now.date() + timedelta(days=1)).isoformat()) if texts.get(d) else None
                telegram.send(st, pick or "אין טיול פעיל. את התוכנית כותבים באתר: ⚙️ הגדרות -> ✈️ טיול.")
                if nxt:
                    telegram.send(st, nxt)
            elif c in ("/now", "עכשיו", "מה המצב"):
                if not self.an:
                    telegram.send(st, "רגע, אוסף נתונים (מכ\"ם ומודלים)... נסה שוב בעוד 2-3 דקות.")
                else:
                    telegram.send(st, self.brief(now, "now"))
            elif c == "/alerts":
                order = ["smart", "all", "off"]
                cur = st.get("alert_mode", "smart")
                st["alert_mode"] = order[(order.index(cur) + 1) % 3]
                st.pop("quiet_until", None)
                telegram.send(st, "התראות: " + messages.MODE_HE[st["alert_mode"]]
                              + "\n(שליחה נוספת של /alerts מחליפה לסוג הבא)")
            elif c == "/quiet":
                nxt = now.replace(hour=6, minute=30, second=0, microsecond=0)
                if nxt <= now:
                    nxt = nxt.fromtimestamp(nxt.timestamp() + 86400, config.TZ)
                st["quiet_until"] = int(nxt.timestamp())
                telegram.send(st, f"בסדר, בלי התראות עד {nxt:%H:%M} {render.day_short(nxt)}. "
                                  "תחזית הבוקר תגיע כרגיל, בשקט.")
            elif c in ("/tlv", "/jlm"):
                reg = "dan" if c == "/tlv" else "jlm"
                regs = set(st.get("alert_regions", ["dan"]))
                regs ^= {reg}
                st["alert_regions"] = sorted(regs)
                on = reg in regs
                if reg == "jlm":
                    telegram.send(st, "ירושלים: " + ("מופיעה בתחזיות ויש התראות גשם" if on
                                                    else "לא מופיעה בתחזיות ואין התראות (רק בדף, בהרחבה)"))
                else:
                    telegram.send(st, f"התראות גשם למרכז ת\"א: {'פעילות' if on else 'כבויות'}")
            elif c == "/more":
                st["show_more"] = not st.get("show_more")
                telegram.send(st, "גבעתיים ואור יהודה: " + ("מופיעות בתחזיות" if st["show_more"]
                                                             else "לא מופיעות בתחזיות (רק בדף, בהרחבה)"))
            elif c in ("/site", "/start site"):
                telegram.send(st, f"📱 הקישור האישי שלך לאתר (עם צ'ט): {self.site_link(str(st.get('tg_chat')), owner=True)}")
            elif c == "/users":
                telegram.send(st, self.users_text())
            elif c == "/ai":
                st["force_ai"] = True
                telegram.send(st, "מכין ניתוח חדש, זה לוקח כדקה...", silent=True)
            elif c.startswith("/"):
                telegram.send(st, "לא מכיר את הפקודה הזו. /help לרשימה.")
            else:
                self.answer_free_text(raw, now)

    # ---------------- friends ----------------
    def place_keyboard(self):
        rows = [[{"text": "📍 לשלוח את המיקום של הבית", "request_location": True}]]
        names = [config.PRESETS[k][0].replace("בית - ", "") for k in config.BASE_KEYS]
        rows += [[{"text": n} for n in names[i:i + 2]] for i in range(0, len(names), 2)]
        return {"keyboard": rows, "one_time_keyboard": True, "resize_keyboard": True}

    RT = ("alerts_reg", "alert_day", "alert_count", "alert_regions", "morning", "evening", "qa_day", "qa_count")

    def ukey(self, cid):
        u = self.users.get(cid) or {}
        return f"u{u.get('page') or cid}"

    def chat_of(self, pid):
        return (self.users.get(pid) or {}).get("chat")

    def by_chat(self, chat):
        return next((pid for pid, u in self.users.items() if str(u.get("chat")) == str(chat)), None)

    def sync_users(self):
        """reload people (the site may have added a sign-up, a home or alerts); keep runtime fields."""
        rt = self.state.setdefault("rt", {})
        if db.enabled():
            try:
                fresh = db.load_users()
            except Exception as ex:
                print("users sync failed:", ex)
                return
            for pid, u in fresh.items():
                u.update(rt.get(pid, {}))
            self.owner_pid = next((pid for pid, u in fresh.items() if u.get("owner")), None)
            self.users = {p: u for p, u in fresh.items() if not u.get("owner")}
            for pid, u in self.users.items():        # sign-ups from the site: ask the owner
                if u.get("status") == "pending" and not u.get("notified"):
                    self.ask_owner(pid)
        elif not self.users:
            self.users = load(USERS, {})
        config.set_user_places(self.users)

    def ask_owner(self, pid):
        u = self.users[pid]
        who = html.escape(u.get("name", "")) + (f" (@{html.escape(u['user'])})" if u.get("user") else "")
        via = f" · {html.escape(u['email'])}" if u.get("email") else ""
        if telegram.send_to(self.state.get("tg_chat"), f"👋 {who}{via} מבקש/ת להצטרף לחזאי. לאשר?",
                            markup={"inline_keyboard": [[{"text": "✅ לאשר", "callback_data": f"ok:{pid}"},
                                                         {"text": "❌ לא", "callback_data": f"no:{pid}"}]]}):
            self.update_user(pid, {"notified": True})

    def link_telegram(self, code, chat, name, now):
        """/start link_<code> from the site's settings: connect this Telegram chat to that person."""
        all_users = dict(self.users)
        pid = next((p for p, u in all_users.items() if u.get("tg_code") == code
                    and time.time() - u.get("tg_code_t", 0) < 86400), None)
        if db.enabled() and pid is None:
            try:
                fresh = db.load_users()
                pid = next((p for p, u in fresh.items() if u.get("tg_code") == code
                            and time.time() - u.get("tg_code_t", 0) < 86400), None)
            except Exception:
                pid = None
        if pid is None:
            telegram.send_to(chat, "הקישור לא בתוקף. אפשר ליצור חדש באתר (⚙️ הגדרות).")
            return
        owner = chat == self.state.get("tg_chat")
        dup = self.by_chat(chat)
        if db.enabled() and dup and dup != pid:      # wrote to the bot before linking: one person, one profile
            try:
                db.drop_duplicate(pid, dup)
                self.users.pop(dup, None)
            except Exception as ex:
                print("duplicate cleanup failed:", ex)
        if db.enabled():
            try:
                db.set_cols(pid, chat=int(chat))
                db.merge(pid, {"tg_code": None, **({"owner": True, "status": "ok"} if owner else {})})
            except Exception as ex:
                print("link failed:", ex)
        self.sync_users()
        telegram.send_to(chat, "✅ הטלגרם מחובר לחשבון באתר. מעכשיו תחזיות והתראות יגיעו גם לכאן."
                         + ("" if owner else "\n" + messages.FRIEND_HELP))

    def save_rt(self):
        """runtime fields (alert state, sent briefs) stay in our own state file."""
        rt = self.state.setdefault("rt", {})
        for cid, u in self.users.items():
            rt[cid] = {k: u[k] for k in self.RT if k in u}
        if not db.enabled():
            save(USERS, self.users)

    def update_user(self, cid, patch):
        """change profile fields (status, home, alerts...) - in Supabase if connected."""
        self.users.setdefault(cid, {}).update(patch)
        if db.enabled():
            try:
                db.merge(cid, patch)
            except Exception as ex:
                print("user update failed:", ex)
        self.save_rt()
        config.set_user_places(self.users)

    def save_users(self):
        self.save_rt()
        config.set_user_places(self.users)
        self.state["models_t"] = 0               # fetch model data for the new points

    def site_link(self, cid, owner=False):
        """a personal link to the site; the site remembers it and opens the person's page."""
        if not db.enabled():
            return messages.PAGE + ("" if owner else f"place-{self.ukey(cid)}.html")
        token = secrets.token_urlsafe(24)
        if owner:
            if not getattr(self, "owner_pid", None):
                self.owner_pid = db.create(chat=int(cid), rec={"owner": True, "status": "ok", "name": "אביתר"})
            cid = self.owner_pid
        db.web_token(cid, token)
        return f"{messages.PAGE}#t={token}"

    def users_text(self):
        if not self.users:
            return "אין עדיין חברים בבוט. מי שישלח /start לבוט יגיע אליך לאישור."
        today = datetime.now(config.TZ).strftime("%Y-%m-%d")
        lines = ["<b>החברים בבוט</b>"]
        for cid, u in self.users.items():
            st = {"ok": "✅", "pending": "⏳", "no": "❌"}.get(u.get("status"), "?")
            where = (u.get("addr") or u.get("label")) if u.get("lat") is not None else "בלי בית עדיין"
            qa = u.get("qa_count", 0) if u.get("qa_day") == today else 0
            lines.append(f"{st} {html.escape(u.get('name', ''))} - {html.escape(where or '')} · שאלות היום: {qa}")
        lines.append(f"\nהוצאה על שאלות של חברים החודש: ${self.friend_spend():.2f} מתוך ${float(db.get_cfg()["month_usd"]):.0f}")
        return "\n".join(lines)

    def friend_spend(self):
        if db.enabled():
            try:
                return db.friend_spend_month()
            except Exception as ex:
                print("spend failed:", ex)
        month = datetime.now(config.TZ).strftime("%Y-%m")
        try:
            hist = json.load(open(os.path.join(DATA, "ai_usage.json")))
        except (OSError, ValueError):
            return 0.0
        return sum(h.get("usd", 0) for h in hist if h.get("kind") == "qa_friend"
                   and datetime.fromtimestamp(h["t"], config.TZ).strftime("%Y-%m") == month)

    def decide_friend(self, cid, ok, now):
        u = self.users[cid]
        self.update_user(cid, {"status": "ok" if ok else "no"})
        if ok and not u.get("page"):
            u["page"] = secrets.token_hex(8)
            if db.enabled():
                try:
                    db.set_cols(cid, page=u["page"])
                except Exception as ex:
                    print("page key failed:", ex)
        self.save_users()
        name = html.escape(u.get("name", ""))
        if ok:
            telegram.send(self.state, f"✅ {name} אושר/ה.")
            telegram.send_to(self.chat_of(cid), f"🎉 {name}, אביתר אישר! ברוכ/ה הבא/ה לחזאי.\n\n"
                             "איפה הבית שלך? אפשר לשלוח מיקום (הכפתור למטה) או לבחור אזור קרוב.",
                             markup=self.place_keyboard())
        else:
            telegram.send(self.state, f"❌ {name} לא אושר/ה.")

    def set_friend_place(self, cid, lat, lon, label, now):
        u = self.users[cid]
        u.setdefault("alert_regions", ["x"])
        self.update_user(cid, {"lat": round(lat, 2), "lon": round(lon, 2), "label": label})
        self.save_users()
        self._safe("radar", self.step_radar)        # radar for the new point right away
        an = self._safe("analysis", analysis.build, self.models, self.radar, now, self.ims,
                        None, None)
        if an:
            self.an = an
        key = self.ukey(cid)
        telegram.send_to(self.chat_of(cid), f"👍 שמרתי: {html.escape(label)}. מעכשיו:\n"
                         "☀️ 06:30 תחזית להיום · 🌙 20:30 תחזית למחר (בשקט)\n🌧️ התראה כשגשם מתקרב לבית\n"
                         "/now בכל רגע, ואפשר לשאול אותי שאלות (עד 3 ביום).\n"
                         f'📱 הקישור האישי שלך לאתר (פותחים פעם אחת, והאתר זוכר): {self.site_link(cid)}',
                         markup={"remove_keyboard": True})
        if self.an and key in self.an["locations"]:
            telegram.send_to(self.chat_of(cid), self.brief(now, "now", key=key))

    def friend_event(self, ev, now):
        txt = (ev.get("text") or "").strip()
        if txt.lower().startswith("/start link_"):
            self.link_telegram(txt.split("link_", 1)[1].strip(), ev["chat"], ev.get("name"), now)
            return
        cid = self.by_chat(ev["chat"])
        u = self.users.get(cid) if cid else None
        if u is not None and (ev.get("data") or "").startswith("tg:"):
            telegram.send_to(ev["chat"], "את/ה כבר רשום/ה כאן 🙂 /now לתחזית.")
            return
        if u is None and ev.get("data") == "tg:site":   # already signed up on the site
            telegram.send_to(ev["chat"], "מעולה! כדי לחבר את הטלגרם לחשבון שלך באתר:\n"
                             "1. נכנסים לאתר ולוחצים ⚙️ הגדרות\n"
                             "2. לוחצים \"📲 לחבר את הטלגרם\"\n"
                             "3. טלגרם נפתח, ולוחצים כאן התחל (Start)\n"
                             "זהו - מאותו רגע תחזיות והתראות יגיעו גם לכאן.",
                             markup={"inline_keyboard": [[{"text": "🌦️ לאתר", "url": messages.PAGE}]]})
            return
        if u is None and ev.get("data") != "tg:new":    # first message: site user or new here?
            telegram.send_to(ev["chat"], f"היי {html.escape(ev.get('name', ''))}! זה החזאי האישי של אביתר. "
                             "כבר נרשמת באתר?",
                             markup={"inline_keyboard": [[{"text": "✅ כן, נרשמתי באתר", "callback_data": "tg:site"}],
                                                         [{"text": "🆕 לא, להירשם כאן", "callback_data": "tg:new"}]]})
            return
        if u is None:                               # a new person in Telegram: ask the owner
            rec = {"status": "pending", "name": ev.get("name") or "?", "user": ev.get("user", ""),
                   "t": int(time.time()), "chat": ev["chat"]}
            if db.enabled():
                try:
                    cid = db.create(chat=int(ev["chat"]), rec={k: v for k, v in rec.items() if k != "chat"})
                except Exception as ex:
                    print("create failed:", ex)
                    return
            else:
                cid = str(ev["chat"])
            self.users[cid] = rec
            self.save_rt()
            self.ask_owner(cid)
            telegram.send_to(ev["chat"], f"היי {html.escape(ev.get('name', ''))}! זה החזאי האישי של אביתר. "
                             "שלחתי לו בקשה לאשר אותך, ואעדכן כאן כשיאשר.")
            return
        if u.get("status") == "pending":
            telegram.send_to(self.chat_of(cid), "עוד ממתין לאישור של אביתר 🙂")
            return
        if u.get("status") != "ok":
            return
        if ev.get("loc"):
            self.set_friend_place(cid, ev["loc"][0], ev["loc"][1], f"הבית של {u.get('name', '')}", now)
            return
        for k in config.BASE_KEYS:                  # chose a preset area
            if txt == config.PRESETS[k][0].replace("בית - ", ""):
                self.set_friend_place(cid, config.PRESETS[k][1], config.PRESETS[k][2],
                                      f"{txt} ({u.get('name', '')})", now)
                return
        key = self.ukey(cid)
        c = txt.split("@")[0].lower()
        if u.get("lat") is None or c == "/place":
            telegram.send_to(self.chat_of(cid), "איפה הבית שלך? אפשר לשלוח מיקום או לבחור אזור קרוב.",
                             markup=self.place_keyboard())
            return
        if c.startswith("/start site"):
            telegram.send_to(self.chat_of(cid), f"📱 הקישור האישי שלך לאתר: {self.site_link(cid)}\n(פותחים פעם אחת, והאתר זוכר אותך)")
        elif c in ("/start", "/help", "עזרה"):
            telegram.send_to(self.chat_of(cid), messages.FRIEND_HELP)
        elif c in MAKAM:
            self.send_makam(self.chat_of(cid), key)
        elif c in ("/now", "עכשיו", "מה המצב"):
            if self.an and key in self.an["locations"]:
                telegram.send_to(self.chat_of(cid), self.brief(now, "now", key=key))
            else:
                telegram.send_to(self.chat_of(cid), "רגע, אוסף נתונים לבית שלך... נסה/י שוב בעוד כמה דקות.")
        elif c == "/alerts":
            self.update_user(cid, {"alert_mode": "off" if u.get("alert_mode", "smart") != "off" else "smart"})
            telegram.send_to(self.chat_of(cid), "התראות גשם: " + ("כבויות" if u["alert_mode"] == "off" else "פעילות"))
        elif c == "/quiet":
            nxt = now.replace(hour=6, minute=30, second=0, microsecond=0)
            if nxt <= now:
                nxt = nxt.fromtimestamp(nxt.timestamp() + 86400, config.TZ)
            self.update_user(cid, {"quiet_until": int(nxt.timestamp())})
            telegram.send_to(self.chat_of(cid), f"בסדר, בלי התראות עד {nxt:%H:%M}.")
        elif c == "/site":
            telegram.send_to(self.chat_of(cid), f"📱 הקישור האישי שלך לאתר: {self.site_link(cid)}\n(פותחים פעם אחת, והאתר זוכר אותך)")
        elif c.startswith("/"):
            telegram.send_to(self.chat_of(cid), messages.FRIEND_HELP)
        elif txt:
            self.answer_free_text(txt, now, cid=cid)

    def step_now_boxes(self, now):
        """every cycle: the live "now" lines of every page, for the site to fetch."""
        if not db.enabled() or not self.an:
            return
        keys = ["home", "katamon"] + [self.ukey(cid) for cid in self.users]
        items = {f"now:{k}": json.dumps(messages.now_box(self.an, self.fc, now, key=k), ensure_ascii=False)
                 for k in keys if k in self.an["locations"] and self.an["locations"][k].get("outlook")}
        if items:
            db.put_contexts(items)

    def step_contexts(self, now):
        """what the site's chat needs to answer like the bot (the server has no forecast of its own)."""
        if not db.enabled() or not self.an or not self.models:
            return
        if time.time() - self.state.get("ctx_t", 0) < 4 * 60:
            return
        fc_clean = {k: v for k, v in (self.fc or {}).items() if k not in ("tech", "_model", "days")}
        if isinstance(fc_clean.get("jlm"), dict):
            fc_clean["jlm"] = {k: v for k, v in fc_clean["jlm"].items() if k != "days"}
        items = {"qa_system": ai.QA, "fc": json.dumps(fc_clean, ensure_ascii=False),
                 "digest": analysis.ai_digest(self.an, self.models, self.radar, self.syn_text, short=True,
                                              ims_data=self.ims, verify_data=self.verify),
                 "tl:home": messages.timeline_text(self.an, self.fc, now, key="home")}
        for cid in self.users:
            k = self.ukey(cid)
            if k in self.an["locations"] and self.an["locations"][k].get("outlook"):
                items[f"tl:{k}"] = messages.timeline_text(self.an, self.fc, now, key=k)
        db.put_contexts(items)
        self.state["ctx_t"] = int(time.time())

    def trip_today(self, now):
        """the trip's Telegram text for that date, if the owner is on the trip then."""
        return (self.trip.get("texts") or {}).get(now.date().isoformat())

    def step_trip(self, now):
        """owner-only trip abroad: plan from Supabase, forecast + live radar + forecaster -> Supabase."""
        T_ = self.trip
        if not db.enabled():
            return
        t = time.time()
        if t - T_["plan_t"] > 10 * 60:
            body, _ = db.get_context("trip_plan")
            plan = TRIP.parse(body, now.date())
            if [(x["a"], x["b"], x["city"], x["side"]) for x in plan] != \
               [(x["a"], x["b"], x["city"], x["side"]) for x in T_["plan"]]:
                T_.update(plan=plan, fc_t=0, ai_t=0, html_t=0)
            T_["plan_t"] = t
        plan = T_["plan"]
        if not TRIP.active(plan, now.date()):
            T_["texts"] = {}
            if T_["shown"]:
                db.put_contexts({"trip_html": ""})
                T_["shown"] = False
            return
        s = self.s
        qs = {q for st in plan for q, _l in [st["city"]] + st["side"]}
        prev = None
        for st in sorted(plan, key=lambda x: x["a"]):        # each city near the previous one,
            for q, near in [(st["city"][0], prev)] + [(x[0], "base") for x in st["side"]]:   # day trips near their base
                anchor = prev if near is prev else T_["geo"].get(st["city"][0])
                anchor = (anchor["lat"], anchor["lon"]) if anchor else None
                try:
                    TRIP.geocode(s, q, T_["geo"], near=anchor, day_trip=near == "base")
                except Exception:
                    print("trip geocode failed")     # no place names: the Actions logs are public
            prev = T_["geo"].get(st["city"][0])
        changed = False
        if t - T_["fc_t"] > 3 * 3600:
            for q in qs:
                if q in T_["geo"]:
                    T_["fc"][q] = TRIP.forecast(s, T_["geo"][q])
            T_["fc_t"] = t
            changed = True
        today = now.date()
        if t - T_["radar_t"] > 10 * 60:
            pts = {q: (T_["geo"][q]["lat"], T_["geo"][q]["lon"]) for q, _l, _k in TRIP.places_on(plan, today)
                   if q in T_["geo"]}
            try:
                T_["radar"] = TRIP.radar_points(s, pts)
            except Exception as ex:
                print("trip radar failed:", type(ex).__name__)
            T_["radar_t"] = t
            changed = True
        if T_["ai"] is None:                        # after a restart: the last write-up, if any
            try:
                body, _ = db.get_context("trip_ai")
                T_["ai"] = {tuple(k.split("|", 1)): v for k, v in json.loads(body or "{}").items()}
            except Exception:
                T_["ai"] = {}
        if t - T_["ai_t"] > 6 * 3600 and T_["fc"]:
            a, b = TRIP.span(plan)
            days = []
            for i in range((b - max(a, today)).days + 1):
                d = max(a, today) + timedelta(days=i)
                for q, lab, _k in TRIP.places_on(plan, d):
                    f = TRIP.day_facts(T_["fc"][q], d) if q in T_["fc"] else None
                    if f:
                        days.append((d, lab, f))
            try:
                res = TRIP.ask_ai(days, os.path.join(DATA, "ai_usage.json"))
                if res:
                    T_["ai"] = res
                    db.put_contexts({"trip_ai": json.dumps({"|".join(k): v for k, v in res.items()}, ensure_ascii=False)})
            except Exception as ex:
                print("trip ai failed:", type(ex).__name__)
            T_["ai_t"] = t
            changed = True
        if changed or t - T_["html_t"] > 10 * 60:
            html_, texts = TRIP.build(plan, T_["fc"], T_["geo"], T_["radar"], T_["ai"] or {}, now)
            T_["texts"] = texts
            db.put_contexts({"trip_html": html_})
            T_["html_t"] = t
            T_["shown"] = True

    def radar_factors(self):
        """(IMS, RainViewer) learned corrections, each from its own gauge comparison (5+ wet hours, 1-4)."""
        v = self.verify or {}
        def ok(rb):
            r = (rb or {}).get("ratio")
            return max(1.0, min(4.0, r)) if r and (rb or {}).get("hours", 0) >= 5 else 1.0
        main = v.get("radar") or {}
        f_ims = ok(main) if main.get("src") == "ims" else 1.0
        f_rv = ok(v.get("radar_rv") or (main if main.get("src", "rv") == "rv" else None))
        return f_ims, f_rv

    def radar_factor(self):
        """learned radar correction (gauge / radar), used only with 5+ wet hours, kept in 1-4."""
        v = self.verify or {}
        src = (self.radar or {}).get("src", "rv")
        own = v.get("radar") or {}
        if own.get("src", "rv") != src:
            own = {}
        # until IMS has its own 5 wet hours, use RainViewer's: the merged value is never
        # below RainViewer, and without any factor everything read ~3x too weak (6/12)
        for rb in (own, v.get("radar_rv") or (v.get("radar") if (v.get("radar") or {}).get("src", "rv") == "rv" else None) or {}):
            r = rb.get("ratio")
            if r and rb.get("hours", 0) >= 5:
                return max(1.0, min(4.0, r))
        return None

    def record_report(self, kind, now):
        """the user says what is happening outside: ground truth for 30 minutes + learning."""
        st = self.state
        st["report"] = {"t": int(time.time()), "kind": kind}
        rad = ((self.an or {}).get("locations", {}).get("home") or {}).get("radar") or {}
        append_log("reports", {"t": int(time.time()), "kind": kind, "radar_rate": rad.get("rate"),
                               "radar_near": rad.get("near"), "radar_max15": rad.get("max15")}, now)
        # rebuild the analysis with the report, then answer with the corrected picture
        an = self._safe("analysis", analysis.build, self.models, self.radar, now, self.ims, st["report"],
                        None)
        if an:
            self.an = an

    def answer_free_text(self, text, now, cid=None):
        """owner: up to 40 a day. friends: 3 a day each, and a shared monthly budget."""
        st = self.state if cid is None else self.users[cid]
        chat = self.state.get("tg_chat") if cid is None else self.chat_of(cid)
        key = "home" if cid is None else self.ukey(cid)

        def reply_to(m):
            return telegram.send(self.state, m) if cid is None else telegram.send_to(chat, m)
        today = now.strftime("%Y-%m-%d")
        if st.get("qa_day") != today:
            st["qa_day"], st["qa_count"] = today, 0
        cfg = db.get_cfg()
        cap = 40 if cid is None else int(st.get("qa_per_day", cfg["qa_per_day"]))
        if cid is not None and db.enabled():          # questions from the site count too
            try:
                st["qa_count"] = db.count_today(cid)
            except Exception as ex:
                print("count failed:", ex)
        if cid is not None and self.friend_spend() >= float(cfg["month_usd"]):
            reply_to("השאלות החופשיות של כל המשתמשים נגמרו לחודש הזה, ויחזרו ב-1 בחודש. "
                     "התחזית וההתראות ממשיכות כרגיל, ואפשר /now בכל רגע 🙂")
            return
        if st["qa_count"] >= cap:
            reply_to(f"הגעת למכסת השאלות להיום ({cap}). מחר אפשר לשאול שוב, ו-/now עובד בכל רגע.")
            return
        if not self.an or not self.models or key not in self.an["locations"]:
            reply_to("עוד אין לי נתונים, נסה/י בעוד כמה דקות.")
            return
        if ai.blocked_text():          # the API account is out of money: say so, don't count it
            reply_to(html.escape(ai.blocked_text()) + " /now עובד בכל רגע.")
            return
        telegram.call("sendChatAction", chat_id=chat, action="typing")
        digest = analysis.ai_digest(self.an, self.models, self.radar, self.syn_text, short=True, ims_data=self.ims, verify_data=self.verify)
        hist = [h for h in st.get("qa_hist", []) if time.time() - h["t"] < 2 * 3600][-4:]
        reply = ai.answer(text, digest, self.fc, now.strftime("%A %d/%m/%Y %H:%M"),
                          usage_path=os.path.join(DATA, "ai_usage.json"), history=hist,
                          timeline_text=messages.timeline_text(self.an, self.fc, now, key=key),
                          kind="qa" if cid is None else "qa_friend",
                          asker=None if cid is None else st.get("name"),
                          radar_until=timeline.radar_until(self.an["locations"][key].get("radar"), now))
        if ai.blocked_text():
            self.note_ai_block()
            reply_to(html.escape(reply) + " /now עובד בכל רגע.")
            return
        st["qa_count"] += 1
        hist.append({"t": int(time.time()), "q": text[:500], "a": reply[:800]})
        st["qa_hist"] = hist[-4:]
        if db.enabled():
            try:
                last = json.load(open(os.path.join(DATA, "ai_usage.json")))[-1]
                pid = cid or getattr(self, "owner_pid", None)
                if pid:
                    db.add_usage(pid, last.get("usd", 0), "qa" if cid is None else "qa_friend")
            except Exception as ex:
                print("usage log failed:", ex)
        if cid is not None:
            self.update_user(cid, {"qa_hist": st["qa_hist"]})
        reply_to(html.escape(reply))

    def brief(self, now, kind, key="home"):
        ai_t = (self.state.get("ai_meta") or {}).get("t", 0)
        if key != "home":
            return messages.brief(self.an, self.fc, now, kind, ai_t=ai_t, key=key,
                                  title=config.LOCATIONS[key][0], page=f"{messages.PAGE}place-{key}.html")
        return messages.brief(self.an, self.fc, now, kind, ims=self.ims,
                              show_jlm="jlm" in self.state.get("alert_regions", ["dan"]),
                              show_more=bool(self.state.get("show_more")), ai_t=ai_t)

    def step_briefs(self, now):
        st = self.state
        today = now.strftime("%Y-%m-%d")
        hm = now.hour * 60 + now.minute
        if (st.get("morning") != today and config.MORNING_HOUR * 60 + config.MORNING_MINUTE <= hm < 10 * 60):
            if telegram.send(st, self.trip_today(now) or self.brief(now, "morning"), silent=True):
                st["morning"] = today
        if st.get("evening") != today and config.EVENING_HOUR * 60 + 30 <= hm < 23 * 60:
            tom = (self.trip.get("texts") or {}).get((now.date() + timedelta(days=1)).isoformat())
            if telegram.send(st, tom or self.brief(now, "evening"), silent=True):
                st["evening"] = today
        changed = False
        for cid, u in self.users.items():
            key = self.ukey(cid)
            if u.get("status") != "ok" or key not in (self.an or {}).get("locations", {}):
                continue
            for kind, ok in (("morning", config.MORNING_HOUR * 60 + config.MORNING_MINUTE <= hm < 10 * 60),
                             ("evening", config.EVENING_HOUR * 60 + 30 <= hm < 23 * 60)):
                if ok and u.get(kind) != today:
                    if telegram.send_to(self.chat_of(cid), self.brief(now, kind, key=key), silent=True):
                        u[kind] = today
                        changed = True
        if changed:
            self.save_rt()

    def build_page(self, now):
        if self.radar:
            maps.radar_png(os.path.join(SITE, "radar.png"), self.radar)
            ov = self.radar if getattr(self.radar.get("_grid"), "z", None) else getattr(self, "radar_rv", None)
            if ov:          # the live map's overlay needs the web-mercator (RainViewer) grid
                maps.nowcast_frames(ov, os.path.join(SITE, "nowcast"))
        static = os.path.join(ROOT, "static")
        if os.path.isdir(static):
            shutil.copytree(static, SITE, dirs_exist_ok=True)
        places = [("home", "מרכז ת\"א (אביתר)"), ("katamon", "ירושלים")] + [
            (k, config.LOCATIONS[k][0]) for k in config.LOCATIONS
            if k.startswith("u") and k in self.an["locations"] and self.an["locations"][k].get("outlook")]
        for key, _lbl in places:
            name = "index.html" if key == "home" else f"place-{key}.html"
            self._safe("page " + key, page.build, os.path.join(SITE, name), self.an, self.fc,
                       self.state.get("ai_meta"), self.radar, now, self.status, outlook_days=self.outlook_fx,
                       ims=self.ims, bot_user=self.state.get("tg_user"), verify_data=self.verify,
                       key=key, places=places, rb_state=self.state.get("rainbow"))
            self._safe("feed " + key, feed.build, os.path.join(SITE, "api", f"{key}.json"), self.an, self.fc,
                       now, key=key, outlook_days=self.outlook_fx)

    # ---- loop ----
    def _safe(self, name, fn, *a, **kw):
        """run one step; on error log it to state (committed) and go on."""
        t0 = time.time()
        try:
            return fn(*a, **kw)
        except Exception as ex:
            tb = traceback.format_exc()
            print(f"step {name} failed:\n{tb}")
            errs = self.state.setdefault("errors", [])
            errs.append({"t": int(time.time()), "step": name, "err": f"{ex.__class__.__name__}: {ex}",
                         "tb": tb[-1500:]})
            del errs[:-20]
            return None
        finally:          # 12/12: two runs died after ~14 min (runner shutdown) - find the step
            dt = time.time() - t0
            mb = _rss_mb()
            if dt > 20 or mb > 3000:
                print(f"step {name}: {dt:.0f}s, memory {mb} MB")

    def tick(self):
        now = datetime.now(config.TZ)
        print(f"tick {now:%H:%M}: memory {_rss_mb()} MB")
        new_models = self._safe("models", self.step_models, now)
        self._safe("outlook", self.step_outlook)
        self._safe("tempfix", self.attach_extras, now)
        new_radar = self._safe("radar", self.step_radar)
        self._safe("users", self.sync_users)
        self._safe("ims", self.step_ims, now)
        self._safe("rainbow", self.step_rainbow, now)
        t0 = time.time()
        try:                         # no traceback: it could hold the trip's coordinates (public logs/state)
            self.step_trip(now)
            print(f"step trip: {time.time() - t0:.0f}s, memory {_rss_mb()} MB")
        except Exception as ex:
            print("step trip failed:", type(ex).__name__)
            self.state["trip_error"] = {"t": int(time.time()), "err": type(ex).__name__}
        self._safe("verify", self.step_verify)
        an = self._safe("analysis", analysis.build, self.models, self.radar, now, self.ims, self.state.get("report"),
                        None)
        if an:
            self.an = an
        self._safe("commands", self.handle_commands, now)
        if new_radar:
            self._safe("log_obs", self.log_obs, now)
        if new_models and self.an:
            self._safe("log_fc", self.log_fc, now)
        self._safe("log_temp", self.log_temp, now)
        self._safe("log_tmodel", self.log_tmodel, now)
        self._safe("health", self.step_health, now)
        reason = "forced" if self.state.pop("force_ai", False) else self._safe("want_ai", self.want_ai, now)
        if reason:
            self._safe("ai", self.step_ai, now, reason)
        if new_radar and self.an:
            alerts = ([] if self.trip_today(now) else      # abroad: no Tel Aviv rain alerts
                      self._safe("alerts", messages.check_alerts, self.radar, self.an, self.state, now) or [])
            for text, sound in alerts:
                append_log("alerts", {"t": int(time.time()), "text": text.split("\n")[0]}, now)     # the owner's only
                telegram.send(self.state, text + f'\n<a href="{messages.PAGE}">מכ"ם ותחזית</a>',
                              silent=not sound)
            for cid, u in self.users.items():
                key = self.ukey(cid)
                if u.get("status") != "ok" or key not in self.an["locations"] or key not in self.radar["locations"]:
                    continue
                fa = self._safe("alerts", messages.check_alerts, self.radar, self.an, u, now,
                                {"x": [key]}, {"x": "בבית"}) or []
                for text, sound in fa:
                    telegram.send_to(self.chat_of(cid), text + f'\n<a href="{messages.PAGE}place-{key}.html">מכ"ם ותחזית</a>',
                                     silent=not sound)
            if self.users:
                self.save_rt()
        self._safe("now boxes", self.step_now_boxes, now)
        self._safe("contexts", self.step_contexts, now)
        if self.an:
            self._safe("briefs", self.step_briefs, now)
            self._safe("page", self.build_page, now)
        self.state["last_tick"] = int(time.time())
        save(STATE, public_state(self.state))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=330, help="how long to keep running")
    ap.add_argument("--interval", type=float, default=5, help="minutes between ticks")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--no-git", action="store_true")
    args = ap.parse_args()
    bot = Bot()
    bot.setup_telegram()
    # a cancelled run (a restart after a code change) must not lose the data since the
    # last commit: on SIGINT/SIGTERM save the state, commit and stop
    import signal

    def _stop(signum, _frame):
        print(f"signal {signum}: saving data before stopping")
        try:
            save(STATE, public_state(bot.state))
            if not args.no_git:
                commit_data(f"data {datetime.now(config.TZ):%d/%m %H:%M} (stop)")
        except Exception:
            traceback.print_exc()
        os._exit(0)
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    end = time.time() + args.minutes * 60
    last_site = last_data = 0
    while True:
        t0 = time.time()
        try:
            bot.tick()
        except Exception:
            traceback.print_exc()
        if not args.no_git:
            try:
                if time.time() - last_site > 6.5 * 60:
                    publish_site()
                    last_site = time.time()
                if time.time() - last_data > 29 * 60 or time.time() + args.interval * 60 > end:
                    commit_data(f"data {datetime.now(config.TZ):%d/%m %H:%M}")
                    last_data = time.time()
            except Exception:
                traceback.print_exc()
        if args.once or time.time() + args.interval * 60 > end:
            break
        # wait for the next tick, answering Telegram messages right away (long polling)
        last_sync = time.time()
        while time.time() - t0 < args.interval * 60:
            try:
                if time.time() - last_sync > 60:          # site sign-ups / new homes within a minute
                    bot._safe("users", bot.sync_users)
                    last_sync = time.time()
                bot.handle_commands(datetime.now(config.TZ), wait=25)
                if bot.state.get("force_ai"):
                    break
            except Exception:
                traceback.print_exc()
                time.sleep(20)
    if not args.no_git:
        publish_site()
        commit_data(f"data {datetime.now(config.TZ):%d/%m %H:%M}")


if __name__ == "__main__":
    main()
