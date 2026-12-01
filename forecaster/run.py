"""Main loop. One GitHub Actions job runs this for ~5.5 hours, then the
workflow starts the next job. Every ~5 minutes: radar + alerts + Telegram
commands; every hour: models; 4 times a day (and on big changes): the AI
forecast; 06:30 morning brief, 20:30 outlook for tomorrow.

The web site goes to the gh-pages branch as a single force-pushed commit
(images every few minutes would bloat main's history); state and logs are
committed to main."""
import argparse
import json
import os
import shutil
import subprocess
import tempfile
import time
import traceback
from datetime import datetime

import requests

from . import ai, analysis, config, maps, messages, models, page, radar, telegram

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
        self.syn_text = self.state.get("syn_text")
        self.status = ""
        os.makedirs(SITE, exist_ok=True)

    # ---- steps ----
    def step_models(self, now):
        last = self.state.get("models_t", 0)
        if self.models and time.time() - last < 55 * 60:
            return False
        try:
            self.models = models.run(self.s)
            self.state["models_t"] = int(time.time())
            save(os.path.join(DATA, "models.json"), self.models)
            self.status = ""
        except Exception as e:
            print("models failed:", e)
            if not self.models:
                self.models = load(os.path.join(DATA, "models.json"), None)
            self.status = "נתוני המודלים לא התעדכנו בריצה האחרונה (שגיאה זמנית); מוצג המידע האחרון."
            return False
        return True

    def step_radar(self):
        try:
            r = radar.run(self.s)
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
        try:
            self.syn_text = maps.synoptic_png(syn_path, self.s, now)
            self.state["syn_text"] = self.syn_text
        except Exception as e:
            print("synoptic failed:", e)
        rad_path = os.path.join(SITE, "radar.png")
        if self.radar:
            maps.radar_png(rad_path, self.radar)
        digest = analysis.ai_digest(self.an, self.models, self.radar, self.syn_text)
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

    def handle_commands(self, now):
        for c in telegram.poll(self.state):
            c = c.split("@")[0].strip().lower()
            if c in ("/start", "/help", "עזרה"):
                telegram.send(self.state,
                              "שלום! אני החזאי האישי שלך.\n"
                              "/now - מצב ותחזית עכשיו\n/tlv - התראות גשם לגוש דן (הפעלה/כיבוי)\n"
                              "/jlm - התראות גשם לירושלים (הפעלה/כיבוי)\n"
                              "כל בוקר ב-06:30 תחזית, וב-20:30 תחזית למחר. "
                              "התראה כשגשם מתקרב לפי המכ\"ם.")
            elif c in ("/now", "עכשיו", "מה המצב"):
                telegram.send(self.state, messages.brief(self.an, self.fc, now, "now"))
            elif c in ("/tlv", "/jlm"):
                reg = "dan" if c == "/tlv" else "jlm"
                regs = set(self.state.get("alert_regions", ["dan"]))
                regs ^= {reg}
                self.state["alert_regions"] = sorted(regs)
                on = "פעילות" if reg in regs else "כבויות"
                telegram.send(self.state, f"התראות גשם ל{config.REGIONS[reg]}: {on}")
            elif c == "/ai":
                self.state["force_ai"] = True

    def step_briefs(self, now):
        st = self.state
        today = now.strftime("%Y-%m-%d")
        hm = now.hour * 60 + now.minute
        if (st.get("morning") != today and config.MORNING_HOUR * 60 + config.MORNING_MINUTE <= hm < 10 * 60):
            if telegram.send(st, messages.brief(self.an, self.fc, now, "morning")):
                st["morning"] = today
        if st.get("evening") != today and config.EVENING_HOUR * 60 + 30 <= hm < 23 * 60:
            if telegram.send(st, messages.brief(self.an, self.fc, now, "evening")):
                st["evening"] = today

    def build_page(self, now):
        if self.radar:
            maps.radar_png(os.path.join(SITE, "radar.png"), self.radar)
        page.build(os.path.join(SITE, "index.html"), self.an, self.fc, self.state.get("ai_meta"),
                   self.radar, now, self.status)

    # ---- loop ----
    def tick(self):
        now = datetime.now(config.TZ)
        self.handle_commands(now)
        new_models = self.step_models(now)
        new_radar = self.step_radar()
        self.an = analysis.build(self.models, self.radar, now)
        if new_radar:
            self.log_obs(now)
        if new_models:
            self.log_fc(now)
        reason = "forced" if self.state.pop("force_ai", False) else self.want_ai(now)
        if reason:
            self.step_ai(now, reason)
        if new_radar:
            lines = messages.check_alerts(self.radar, self.state, int(time.time()))
            if lines:
                telegram.send(self.state, "\n".join(lines) + f'\n<a href="{messages.PAGE}">מכ"ם ותחזית</a>')
        self.step_briefs(now)
        self.build_page(now)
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
                if time.time() - last_site > 9 * 60:
                    publish_site()
                    last_site = time.time()
                if time.time() - last_data > 29 * 60 or time.time() + args.interval * 60 > end:
                    commit_data(f"data {datetime.now(config.TZ):%d/%m %H:%M}")
                    last_data = time.time()
            except Exception:
                traceback.print_exc()
        if args.once or time.time() + args.interval * 60 > end:
            break
        time.sleep(max(10, args.interval * 60 - (time.time() - t0)))
    if not args.no_git:
        publish_site()
        commit_data(f"data {datetime.now(config.TZ):%d/%m %H:%M}")


if __name__ == "__main__":
    main()
