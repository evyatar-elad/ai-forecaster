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
import os
import shutil
import subprocess
import tempfile
import time
import traceback
from datetime import datetime

import requests

from . import ai, analysis, config, ims, maps, messages, models, page, radar, render, telegram, verify

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
SITE = os.path.join(ROOT, "site")          # built here, pushed to gh-pages
STATE = os.path.join(DATA, "state.json")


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
        self.models = None
        self.radar = None
        self.an = None
        self.fc = load(os.path.join(DATA, "forecast.json"), None)
        if self.fc and "hours" not in self.fc:    # old format -> redo
            self.fc = None
        self.syn_text = self.state.get("syn_text")
        self.outlook = load(os.path.join(DATA, "outlook.json"), None)
        self.ims = None
        self.verify = load(os.path.join(DATA, "verification.json"), None)
        self.status = ""
        os.makedirs(SITE, exist_ok=True)

    # ---- steps ----
    def step_models(self, now):
        last = self.state.get("models_t", 0)
        if not self.models:                         # restart: reuse the saved data if still fresh
            self.models = load(os.path.join(DATA, "models.json"), None)
        if self.models and time.time() - last < 55 * 60:
            return False
        if time.time() < self.state.get("models_backoff", 0):
            return False
        try:
            self.models = models.run(self.s)
            self.state["models_t"] = int(time.time())
            self.state.pop("models_error", None)
            save(os.path.join(DATA, "models.json"), self.models)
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
        if self.outlook and time.time() - self.state.get("outlook_t", 0) < 3 * 3600:
            return
        self.outlook = models.fetch_outlook(self.s)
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

    def step_verify(self):
        if self.verify and time.time() - self.state.get("verify_t", 0) < 6 * 3600:
            return
        self.verify = verify.run(DATA)
        self.state["verify_t"] = int(time.time())
        save(os.path.join(DATA, "verification.json"), self.verify)

    def step_radar(self):
        try:
            gauges = {}
            for k, st in (((self.ims or {}).get("map") or {}).items()):
                if st.get("lat") is not None:
                    gauges[str(st["id"])] = (st["lat"], st["lon"])
            r = radar.run(self.s, gauges)
        except Exception as e:
            print("radar failed:", e)
            return False
        new = not self.radar or r["time"] != self.radar["time"]
        self.radar = r
        return new

    def log_obs(self, now):
        rec = {"t": self.radar["time"]}
        for k, loc in self.radar["locations"].items():
            p = loc["past"][-1]
            rec[k] = [p["rate"], p["near"]]
        if self.radar.get("gauges"):
            rec["gauges"] = self.radar["gauges"]      # radar above each IMS station (station id -> mm/h)
        append_log("radar", rec, now)

    def log_fc(self, now):
        rec = {"t": int(time.time()), "regions": {}}
        for reg, r in self.an["regions"].items():
            rec["regions"][reg] = [[h["t"][5:13], h["p"], h["mm"], h["models"]] for h in r["outlook"][:36]]
        append_log("fc", rec, now)

    def want_ai(self, now):
        st = self.state
        today = now.strftime("%Y-%m-%d")
        if st.get("ai_day") != today:
            st["ai_day"], st["ai_count"] = today, 0
        if st.get("ai_count", 0) >= 8 or not self.an:
            return None
        last = st.get("ai_t", 0)
        slot = f"{today}-{now.hour}"
        if now.hour in config.AI_HOURS and st.get("ai_slot") != slot:
            st["ai_slot"] = slot
            return "scheduled"
        if not self.fc:
            return "first"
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
        fc, meta = ai.forecast(digest, [syn_path, rad_path], now.strftime("%A %d/%m/%Y %H:%M"),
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

    def setup_telegram(self):
        ver = 4
        if not self.state.get("tg_user"):
            me = telegram.call("getMe")
            if me:
                self.state["tg_user"] = me.get("username")
        if self.state.get("tg_cmds") != ver:
            if telegram.call("setMyCommands", commands=[{"command": c, "description": d}
                                                        for c, d in messages.COMMANDS]):
                self.state["tg_cmds"] = ver

    def handle_commands(self, now, wait=0):
        msgs = telegram.poll(self.state, wait)
        for raw in msgs:
            c = raw.split("@")[0].strip().lower()
            st = self.state
            rep_kind = None
            if c.startswith("#btn:rep:"):
                rep_kind = c.split(":")[-1]
            elif not c.startswith("/"):
                rep_kind = messages.report_from_text(raw)
            if rep_kind:
                self.record_report(rep_kind, now)
                if c.startswith("#btn:") or len(raw) < 40:   # a plain report needs no AI answer
                    continue
            if c.startswith("#btn:"):
                continue
            if c in ("/start", "/help", "עזרה"):
                telegram.send(st, messages.HELP + "\n\n<b>התראות עכשיו:</b> "
                              + messages.MODE_HE[st.get("alert_mode", "smart")])
            elif c in ("/now", "עכשיו", "מה המצב"):
                if not self.an:
                    telegram.send(st, "רגע, אוסף נתונים (מכ\"ם ומודלים)... נסה שוב בעוד 2-3 דקות.")
                else:
                    telegram.send(st, self.brief(now, "now"), buttons=True)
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
            elif c == "/ai":
                st["force_ai"] = True
                telegram.send(st, "מכין ניתוח חדש, זה לוקח כדקה...", silent=True)
            elif c.startswith("/"):
                telegram.send(st, "לא מכיר את הפקודה הזו. /help לרשימה.")
            else:
                self.answer_free_text(raw, now)
        if msgs:
            save(STATE, self.state)

    def radar_factor(self):
        """learned radar correction (gauge / radar), used only with 5+ wet hours, kept in 1-4."""
        rb = (self.verify or {}).get("radar") or {}
        r = rb.get("ratio")
        return max(1.0, min(4.0, r)) if r and rb.get("hours", 0) >= 5 else None

    def record_report(self, kind, now):
        """the user says what is happening outside: ground truth for 30 minutes + learning."""
        st = self.state
        st["report"] = {"t": int(time.time()), "kind": kind}
        rad = ((self.an or {}).get("locations", {}).get("home") or {}).get("radar") or {}
        append_log("reports", {"t": int(time.time()), "kind": kind, "radar_rate": rad.get("rate"),
                               "radar_near": rad.get("near"), "radar_max15": rad.get("max15")}, now)
        # rebuild the analysis with the report, then answer with the corrected picture
        an = self._safe("analysis", analysis.build, self.models, self.radar, now, self.ims, st["report"],
                        self.radar_factor())
        if an:
            self.an = an
        word = {"heavy": "יורד גשם חזק", "light": "יורד קצת גשם", "dry": "יבש"}[kind]
        radar_saw = (f"המכ\"ם ראה מעל מרכז ת\"א {render.RAIN[render.rate_key(rad.get('rate') or 0)][0]}"
                     f" ובסביבה עד {render.RAIN[render.rate_key(rad.get('near') or 0)][0]}") if rad else ""
        telegram.send(st, f"✅ תודה, רשמתי ש{word} אצלך ({now:%H:%M}). {radar_saw}.\n"
                          "בחצי השעה הקרובה הבוט יסמוך על הדיווח שלך, והוא נשמר כדי ללמוד כמה המכ\"ם טועה.\n\n"
                      + self.brief(now, "now"), buttons=True)

    def answer_free_text(self, text, now):
        st = self.state
        today = now.strftime("%Y-%m-%d")
        if st.get("qa_day") != today:
            st["qa_day"], st["qa_count"] = today, 0
        if st["qa_count"] >= 40:
            telegram.send(st, "הגעתי למכסת השאלות להיום (40). אפשר /now.")
            return
        if not self.an or not self.models:
            telegram.send(st, "עוד אין לי נתונים, נסה בעוד כמה דקות.")
            return
        telegram.call("sendChatAction", chat_id=st.get("tg_chat"), action="typing")
        digest = analysis.ai_digest(self.an, self.models, self.radar, self.syn_text, short=True, ims_data=self.ims, verify_data=self.verify)
        # short memory: the last exchanges of the past 2 hours, for follow-up questions
        hist = [h for h in st.get("qa_hist", []) if time.time() - h["t"] < 2 * 3600][-4:]
        reply = ai.answer(text, digest, self.fc, now.strftime("%A %d/%m/%Y %H:%M"),
                          usage_path=os.path.join(DATA, "ai_usage.json"), history=hist,
                          timeline_text=messages.timeline_text(self.an, self.fc, now))
        st["qa_count"] += 1
        hist.append({"t": int(time.time()), "q": text[:500], "a": reply[:800]})
        st["qa_hist"] = hist[-4:]
        telegram.send(st, html.escape(reply))

    def brief(self, now, kind):
        return messages.brief(self.an, self.fc, now, kind, ims=self.ims,
                              show_jlm="jlm" in self.state.get("alert_regions", ["dan"]),
                              show_more=bool(self.state.get("show_more")),
                              ai_t=(self.state.get("ai_meta") or {}).get("t", 0))

    def step_briefs(self, now):
        st = self.state
        today = now.strftime("%Y-%m-%d")
        hm = now.hour * 60 + now.minute
        if (st.get("morning") != today and config.MORNING_HOUR * 60 + config.MORNING_MINUTE <= hm < 10 * 60):
            if telegram.send(st, self.brief(now, "morning"), silent=True, buttons=True):
                st["morning"] = today
        if st.get("evening") != today and config.EVENING_HOUR * 60 + 30 <= hm < 23 * 60:
            if telegram.send(st, self.brief(now, "evening"), silent=True):
                st["evening"] = today

    def build_page(self, now):
        if self.radar:
            maps.radar_png(os.path.join(SITE, "radar.png"), self.radar)
            maps.nowcast_frames(self.radar, os.path.join(SITE, "nowcast"))
        static = os.path.join(ROOT, "static")
        if os.path.isdir(static):
            shutil.copytree(static, SITE, dirs_exist_ok=True)
        page.build(os.path.join(SITE, "index.html"), self.an, self.fc, self.state.get("ai_meta"),
                   self.radar, now, self.status, outlook_days=self.outlook, ims=self.ims,
                   bot_user=self.state.get("tg_user"), verify_data=self.verify)

    # ---- loop ----
    def _safe(self, name, fn, *a, **kw):
        """run one step; on error log it to state (committed) and go on."""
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

    def tick(self):
        now = datetime.now(config.TZ)
        new_models = self._safe("models", self.step_models, now)
        self._safe("outlook", self.step_outlook)
        if self.models is not None:
            self.models["outlook"] = self.outlook
        new_radar = self._safe("radar", self.step_radar)
        self._safe("ims", self.step_ims, now)
        self._safe("verify", self.step_verify)
        an = self._safe("analysis", analysis.build, self.models, self.radar, now, self.ims, self.state.get("report"),
                        self.radar_factor())
        if an:
            self.an = an
        self._safe("commands", self.handle_commands, now)
        if new_radar:
            self._safe("log_obs", self.log_obs, now)
        if new_models and self.an:
            self._safe("log_fc", self.log_fc, now)
        reason = "forced" if self.state.pop("force_ai", False) else self._safe("want_ai", self.want_ai, now)
        if reason:
            self._safe("ai", self.step_ai, now, reason)
        if new_radar and self.an:
            alerts = self._safe("alerts", messages.check_alerts, self.radar, self.an, self.state, now) or []
            for text, sound in alerts:
                telegram.send(self.state, text + f'\n<a href="{messages.PAGE}">מכ"ם ותחזית</a>',
                              silent=not sound, buttons=True)
        if self.an:
            self._safe("briefs", self.step_briefs, now)
            self._safe("page", self.build_page, now)
        self.state["last_tick"] = int(time.time())
        save(STATE, self.state)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=330, help="how long to keep running")
    ap.add_argument("--interval", type=float, default=5, help="minutes between ticks")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--no-git", action="store_true")
    args = ap.parse_args()
    bot = Bot()
    bot.setup_telegram()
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
        while time.time() - t0 < args.interval * 60:
            try:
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
