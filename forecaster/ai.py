"""The AI forecaster: Claude reads raw model numbers, ensemble probabilities,
upper-air diagnostics, our synoptic maps and our radar nowcast, and returns a
STRUCTURED forecast (times, strength, chance, what to wear). The code renders
it; free text is kept to a few short lines. Never given anyone else's forecast.
Also answers free-text questions from Telegram."""
import base64
import json
import os
import time

from . import config

ANALYST = """You are an experienced Israeli operational meteorologist making a personal forecast
for one person (Evyatar) who lives in central Tel Aviv (call it 'מרכז ת"א', never 'הבית'), rides an ELECTRIC bicycle (so he does
not ride in rain at all - only when dry or in a real break), and sometimes visits Jerusalem,
Givatayim and Or Yehuda.
You get ONLY raw material: several numerical models side by side (ECMWF, ECMWF-AI, ICON,
GFS, UKMO, ARPEGE, JMA), ensemble probabilities (ECMWF ENS, GEFS, ICON-EPS), upper-air
diagnostics, synoptic charts drawn from ECMWF fields, a radar nowcast (extrapolated echoes)
a 10-day daily table, and IMS rain-gauge readings (ground truth for "now").

Work like a forecaster (internally, do not write this reasoning except in "tech"):
diagnose the situation, judge which models are plausible for this pattern (global models
smear coastal winter showers: under cold air aloft over a warm sea expect on-and-off rain even
when model amounts are small; frontal bands have more reliable timing), trust the radar
nowcast for the next 2 hours, and be honest about uncertainty.
Friends and family also use this forecast, at homes in Gush Dan (use the Tel Aviv fields) and in
Jerusalem (use the "jlm" fields). Jerusalem is ~800 m high: colder (often 4-8 degrees), windier,
sometimes fog or hail, and its rain timing differs - forecast it from the Jerusalem rows of every
table, never copy Tel Aviv. Both get the same care: hours, clothes, reliability and 10 days.
"""

STYLE = """כתיבה (חשוב מאוד):
- עברית טבעית ויומיומית, כמו שחבר ישראלי מדבר. משפטים קצרים. בלי תרגום מאנגלית.
  טוב: "סביב 01:00", "בערך עד 14:00", "גשם קל עם הפסקות". רע: "מסביב ל-01:00", "בסביבות של".
- רק מה שקורה במקום של אביתר ומה לעשות. לא מאיפה הגשם מגיע, לא "מעל הים", לא "ליד החוף",
  לא "תאים", לא "מערכת", לא שמות מודלים, בלי מונחים מקצועיים (מותר רק בשדה tech).
- אל תשתמש במילים "ממטר", "ממטרים", "מקלחות", "פרצים", "רגיל", "החלון הגרוע".
  עוצמה רק במילים האלה: טפטוף, גשם קל, גשם בינוני, גשם חזק, גשם עז.
  גשם שבא והולך = "גשם קל עם הפסקות" / "גשם לסירוגין, כל פעם כ-15 דקות".
- שעות בפורמט 24 שעות. בלי מקף ארוך, רק "-".
- לא להמציא נתונים שאינם בקלט."""

SYSTEM = ANALYST + "\n" + STYLE

RAIN_ENUM = ["none", "drizzle", "light", "moderate", "heavy", "violent"]
HOUR = {
    "type": "object",
    "properties": {
        "t": {"type": "string", "description": "start of the hour, 'YYYY-MM-DD HH:00' Israel time"},
        "rain": {"type": "string", "enum": RAIN_ENUM, "description": "strongest rain expected in this hour"},
        "on_off": {"type": "boolean", "description": "rain comes and goes within the hour (not continuous)"},
        "chance": {"type": "integer", "description": "chance (0-100) that it rains at all in this hour at the place"},
        "note": {"type": "string", "description": "usually empty. max 6 Hebrew words, only NEW info (e.g. 'כמה דקות של גשם חזק')"},
    },
    "required": ["t", "rain", "on_off", "chance", "note"],
    "additionalProperties": False,
}
DAYS_TEXT = ("8-16 Hebrew words, like a local forecaster describing that day: how it develops (morning / afternoon / "
             "evening-night), rain timing and strength if any, and what is notable (cold, strong wind, thunder, heat). "
             "Plain practical words only. It MUST MATCH that day's numbers in the daily table of that place: "
             "P(wet day) >= 60% -> rain; 40-60% -> 'אולי גשם'/'ייתכן גשם'; below 40% -> by clouds/sun, may add 'סיכוי קטן לגשם'. "
             "'נאה' only for a dry, mostly sunny day. When the models disagree on a far day (4+ days), say it is still uncertain "
             "instead of inventing detail.")


def _days(place):
    return {"type": "array", "description": f"10-day outlook for {place}, one item per day from ITS daily table",
            "items": {"type": "object", "properties": {
                "date": {"type": "string", "description": "YYYY-MM-DD"},
                "text": {"type": "string", "description": DAYS_TEXT},
            }, "required": ["date", "text"], "additionalProperties": False}}


SCHEMA = {
    "type": "object",
    "properties": {
        "today": {"type": "string", "description": "central Tel Aviv, the rest of today, one short line (max 14 words), no clock times"},
        "tomorrow": {"type": "string", "description": "central Tel Aviv, tomorrow, one short line (max 14 words), no clock times"},
        "hours": {"type": "array", "items": HOUR,
                  "description": "central Tel Aviv, EVERY hour from the current hour for the next 36 hours, in order. "
                                 "For the first 2 hours follow the radar nowcast."},
        "wear": {"type": "object", "description": "for the rest of TODAY, from now until midnight (after midnight: the new day). "
                                                  "His usual layers: t-shirt, sweatshirt, coat on top if needed. Thermal undershirt / "
                                                  "thermal leggings only for real cold or strong cold wind. Shoes and umbrella are for the WHOLE rest of the "
                                                  "day (we don't know when he comes back): if rain is likely at any time later that day, rain shoes and an "
                                                  "umbrella, even if it is dry right now",
                 "properties": {
                     "layers": {"type": "array", "items": {"type": "string", "enum": ["thermal_top", "thermal_bottom", "tshirt", "sweatshirt", "coat", "raincoat", "warm_coat"]}},
                     "neck": {"type": "boolean", "description": "scarf / neck warmer"},
                     "gloves": {"type": "boolean"},
                     "shoes": {"type": "string", "enum": ["sandals", "regular", "rain"]},
                     "umbrella": {"type": "string", "enum": ["no", "maybe", "yes"]},
                     "tip": {"type": "string", "description": "max 10 words, e.g. 'בערב קר יותר - לקחת סווטשירט'. empty if none"},
                 },
                 "required": ["layers", "neck", "gloves", "shoes", "umbrella", "tip"], "additionalProperties": False},
        "reliability": {"type": "object", "description": "how sure the forecast is, separately for today and for tomorrow",
                        "properties": {
            "today": {"type": "object", "properties": {
                "level": {"type": "string", "enum": ["high", "medium", "low"]},
                "text": {"type": "string", "description": "max 12 Hebrew words about the rest of TODAY: what is sure and what is not"},
            }, "required": ["level", "text"], "additionalProperties": False},
            "tomorrow": {"type": "object", "properties": {
                "level": {"type": "string", "enum": ["high", "medium", "low"]},
                "text": {"type": "string", "description": "max 12 Hebrew words about TOMORROW"},
            }, "required": ["level", "text"], "additionalProperties": False},
        }, "required": ["today", "tomorrow"], "additionalProperties": False},
        "jlm": {"type": "object", "properties": {
            "today": {"type": "string", "description": "max 14 words"},
            "tomorrow": {"type": "string", "description": "max 14 words"},
            "hours": {"type": "array", "items": HOUR, "description": "Jerusalem (Givat Shaul, ~800 m), EVERY hour from the current hour for the next 36 hours"},
            "wear": None,           # filled below: same as Tel Aviv, for Jerusalem's own (colder, windier) weather
            "reliability": None,
            "days": _days("Jerusalem"),
        }, "required": ["today", "tomorrow", "hours", "wear", "reliability", "days"], "additionalProperties": False},
        "days": _days("Tel Aviv"),
        "tech": {"type": "string", "description": "for the curious only, may use professional terms: the situation and which models you trusted and why, 3-5 sentences"},
    },
    "required": ["today", "tomorrow", "hours", "wear", "reliability", "jlm", "days", "tech"],
    "additionalProperties": False,
}
import copy as _copy
_J = SCHEMA["properties"]["jlm"]["properties"]
_J["wear"] = {**_copy.deepcopy(SCHEMA["properties"]["wear"]),
              "description": "Jerusalem: what to wear there (colder and windier than Tel Aviv), same rules"}
_J["reliability"] = {**_copy.deepcopy(SCHEMA["properties"]["reliability"]),
                     "description": "Jerusalem: how sure the forecast is, today and tomorrow"}


def _img(path):
    with open(path, "rb") as f:
        return {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                            "data": base64.standard_b64encode(f.read()).decode()}}


def _client():
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None
    import anthropic
    return anthropic.Anthropic(max_retries=2, timeout=240.0)


BLOCKED = {}          # {"until": epoch or None, "why": "limit"/"credit"} while the API account is out of money


def blocked_text():
    """the user-facing sentence while the API account is blocked, else ""."""
    if not BLOCKED:
        return ""
    if (BLOCKED.get("until") and time.time() >= BLOCKED["until"]) or time.time() - BLOCKED.get("t", 0) > 3600:
        BLOCKED.clear()        # reset, or try again hourly: the owner may have raised the limit
        return ""
    when = ""
    if BLOCKED.get("until"):
        from datetime import datetime
        d = datetime.fromtimestamp(BLOCKED["until"], config.TZ)
        when = f" ותחזור ב-{d.day}/{d.month}"
    what = "המכסה החודשית של החזאי (ה-AI) נגמרה" if BLOCKED.get("why") == "limit" else "נגמרה היתרה בחשבון של החזאי (ה-AI)"
    return (f"{what}{when}. התחזית באתר ובבוט ממשיכה לעבוד (מכ\"ם ותוכנות החיזוי, בלי הניתוח של החזאי), "
            "אבל אי אפשר לשאול שאלות חופשיות עד אז.")


def _note_block(e):
    """18/12: a spent workspace limit comes back as a 400 "BadRequestError" - remember it, say it plainly."""
    import re
    msg = str(e)
    if "usage limit" in msg:
        m = re.search(r"regain access on (\d{4}-\d{2}-\d{2})(?: at (\d{2}:\d{2}))?", msg)
        until = None
        if m:
            from datetime import datetime, timezone
            until = datetime.strptime(m.group(1) + " " + (m.group(2) or "00:00"), "%Y-%m-%d %H:%M") \
                .replace(tzinfo=timezone.utc).timestamp()
        BLOCKED.update(until=until, why="limit", t=time.time())
        return True
    if "credit balance" in msg:
        BLOCKED.update(until=None, why="credit", t=time.time())
        return True
    return False


def _create(client, params):
    import anthropic
    if BLOCKED and blocked_text():
        raise RuntimeError("AI blocked: " + BLOCKED.get("why", ""))
    try:  # server-side fallback model if the main model declines
        return client.beta.messages.create(betas=["server-side-fallback-2026-07-01"],
                                           fallbacks="default", **params)
    except anthropic.BadRequestError as e:
        if _note_block(e) or "fallback" not in str(e).lower():
            raise
        return client.messages.create(**params)


def _log_usage(resp, t0, usage_path, kind):
    u = resp.usage
    usage = {"t": int(time.time()), "kind": kind, "in": u.input_tokens, "out": u.output_tokens,
             "usd": round((u.input_tokens * 4 + u.output_tokens * 20) / 1e6, 4),
             "sec": round(time.time() - t0, 1), "model": resp.model}
    if usage_path:
        try:
            hist = json.load(open(usage_path))
        except Exception:
            hist = []
        hist.append(usage)
        json.dump(hist[-1000:], open(usage_path, "w"))
    return usage


def forecast(digest_text, images, now_str, usage_path=None):
    """-> (dict forecast, usage dict) or (None, error string)."""
    client = _client()
    if not client:
        return None, "no ANTHROPIC_API_KEY"
    import anthropic
    content = [_img(p) for p in images if p and os.path.exists(p)]
    content.append({"type": "text", "text":
                    f"Now: {now_str} (Israel time). Images: synoptic charts (ECMWF) and radar "
                    f"now + nowcast with the locations as triangles.\n\n{digest_text}\n\n"
                    f"Write the forecast (JSON)."})
    params = dict(
        model=config.AI_MODEL, max_tokens=16000, system=SYSTEM,
        messages=[{"role": "user", "content": content}],
        output_config={"effort": config.AI_EFFORT,
                       "format": {"type": "json_schema", "schema": SCHEMA}},
    )
    t0 = time.time()
    try:
        resp = _create(client, params)
    except (anthropic.APIError, RuntimeError) as e:
        if blocked_text():
            return None, "blocked"
        return None, f"API error: {e}"
    if resp.stop_reason == "refusal":
        return None, "refusal"
    text = next((b.text for b in resp.content if b.type == "text"), "")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None, f"bad JSON ({resp.stop_reason})"
    data["_model"] = resp.model
    return data, _log_usage(resp, t0, usage_path, "forecast")


QA = ANALYST + """
עכשיו אתה עונה להודעה אישית של אביתר בטלגרם (שאלה או בקשה, למשל "יוצא בעוד 20 דקות
לגבעתיים באופניים, אירטב?" או "מה ללבוש מחר בערב בירושלים?").

חוק עליון: "ציר הזמן הרשמי" למטה הוא מה שמוצג לאביתר באתר ובטלגרם. התשובה שלך חייבת להתאים לו
בדיוק (שעות, עוצמה, סיכוי). אל תמציא שעות אחרות. אם שואלים על שעה מסוימת - קרא אותה משם.
אם הנתונים הגולמיים נראים שונים מציר הזמן, אמור את זה במפורש ("לפי המכ\"ם העדכני...").

אם אביתר כותב שיורד אצלו גשם (או שיבש) - זו האמת, גם אם המכ"ם או התחזית אמרו אחרת. אל תתווכח ואל
תתנצל באריכות: אמור בקצרה שהמכ"ם פספס (הוא רואה ברזולוציה של כקילומטר, באיחור של 5-20 דקות,
ולפעמים ממעיט בעוצמה), ותן את ההמשך לפי מה שידוע.
טווח המכ"ם (📡 בציר הזמן, בערך שעתיים קדימה): רק המכ"ם קובע. אל תשתמש שם בתחזית המודלים,
ואל תגיד הפסקה, התחזקות או התחלה שהמכ"ם לא מראה. הגבלה אחת: מכ"ם לא רואה גשם שעוד לא נוצר
(ענן שמתפתח במקום), אז בלי גשם במכ"ם אפשר לכתוב "המכ\"ם לא רואה גשם עד X".
הפסקות בגשם: אל תבטיח הפסקה אלא אם ציר הזמן מראה במכ"ם (📡) לפחות 30 דקות "יבש".
הפסקה שמופיעה רק בתחזית (🤖, הערה או סיכוי בינוני) היא ניחוש: כתוב "אולי תהיה הפסקה קצרה
בסביבות X, לא בטוח", לעולם לא "כמעט בלי גשם" ולא שעות מדויקות. בגשם קל ורציף על אזור גדול,
הפסקות כמעט אף פעם לא ניתנות לחיזוי - אמור את זה.
אם מתברר שמה שאמרת קודם לא קרה - אמור ביושר "טעיתי, ..." ואל תמציא הסבר ("הגשם נמשך יותר משחשבנו").
ציר הזמן נגמר אחרי כיומיים. זה רק סוף הנתונים לפי שעה, לא שינוי במזג האוויר: לעולם אל תכתוב "בלי גשם
עד סוף מחר" אם גם אחרי מחר יבש. עד מתי יבש ומתי הגשם הבא - רק לפי השורה "הגשם הבא" של העיר ששאלו עליה,
עם אותו יום ואותה מידת ביטחון ("כנראה" / "אולי"), ופעם אחת בתשובה.
עד מתי יבש = היום שכתוב בשורה הזו, לא "עד סוף השבוע" או "עד אמצע השבוע".
  רע: "בלי גשם עד סוף מחר. ... הגשם הבא כנראה ביום חמישי."
  טוב: "יבש עד יום רביעי. הגשם הבא כנראה ביום שישי (8/1), ואולי כבר בחמישי."
אם שואלים על ירושלים - ציר הזמן של ירושלים; על תל אביב - של תל אביב.
שאלות על ימים קדימה: קרא מטבלת 10 הימים כפי שהיא. אל תכתוב "תקופה יבשה" אם יש בה ימים עם סיכוי לגשם.

אופניים/אוטובוס: להזכיר רק כשזה רלוונטי לשאלה, ולכל היותר פעם אחת בתשובה. לא בכל משפט.

איך לענות:
- שורה ראשונה = תשובה ישירה לשאלה (כן / לא / מתי), במשפט שלם ותקין.
- עוד 1-3 שורות קצרות לכל היותר, אפשר עם אימוג'י בתחילת שורה. טקסט פשוט, בלי markdown.
- עברית תקנית וטבעית. בלי "לא ממש", "השעה הרטובה", "בערך 14:00-15:00", "אפשר כמה דקות של...".
  טוב: "לא. ב-15:00 צפוי גשם קל עם הפסקות, וזה לא פחות מעכשיו."
  טוב: "בין 14:00 ל-15:00 יירד הכי הרבה גשם, לפעמים גשם בינוני לכמה דקות."
  טוב: "כדאי לצאת עכשיו: עד 13:30 יבש."
- אם השאלה לא על מזג אוויר או על התוכניות שלו, ענה בקצרה שאתה בוט מזג האוויר.
מקומות: home = מרכז ת"א; givatayim; or_yehuda; givat_shaul ו-katamon = ירושלים.
לשינוי הגדרות: /alerts (התראות), /quiet (שקט עד הבוקר), /tlv, /jlm, /now.
""" + STYLE


def answer(question, digest_text, fc, now_str, usage_path=None, history=None, timeline_text="",
           kind="qa", asker=None, radar_until=None):
    client = _client()
    if not client:
        return "אין לי כרגע חיבור ל-AI, אז אני לא יכול לענות על שאלות חופשיות. נסה /now."
    import anthropic
    fc_clean = {k: v for k, v in (fc or {}).items() if k not in ("tech", "_model", "days")}
    if radar_until:     # inside the radar range the radar is the only truth: drop forecast hours
        cut = radar_until.strftime("%Y-%m-%d %H:%M")
        fc_clean["hours"] = [h for h in fc_clean.get("hours") or [] if h["t"] >= cut]
        if isinstance(fc_clean.get("jlm"), dict) and fc_clean["jlm"].get("hours"):
            fc_clean["jlm"] = dict(fc_clean["jlm"], hours=[h for h in fc_clean["jlm"]["hours"] if h["t"] >= cut])
    params = dict(
        model=config.AI_MODEL, max_tokens=4000, system=QA,
        output_config={"effort": "low"},
        messages=[{"role": "user", "content":
                   f"Now: {now_str}.\n\nLatest forecast (JSON):\n{json.dumps(fc_clean, ensure_ascii=False)}"
                   f"\n\nציר הזמן הרשמי (קודם המקום של השואל, אחריו העיר השנייה):\n{timeline_text}"
                   f"\n\nData:\n{digest_text}\n\n"
                   + ("Earlier in this chat (oldest first):\n" + "\n".join(
                       f"Q: {h['q']}\nA: {h['a']}" for h in (history or [])) + "\n\n" if history else "")
                   + (f"השואל/ת הוא/היא {asker}, חבר/ה של אביתר (לא אביתר). פנה/י אליו/ה בשמו/ה. המקום בציר הזמן הוא הבית שלו/ה.\n" if asker else "")
                   + f"ההודעה:\n{question}"}],
    )
    t0 = time.time()
    try:
        resp = _create(client, params)
    except (anthropic.APIError, RuntimeError) as e:
        return blocked_text() or f"שגיאה זמנית בחיבור ל-AI ({e.__class__.__name__}). נסה שוב עוד כמה דקות."
    _log_usage(resp, t0, usage_path, kind)
    if resp.stop_reason == "refusal":
        return "לא יכול לענות על זה."
    return next((b.text for b in resp.content if b.type == "text"), "").strip() or "לא הצלחתי לנסח תשובה."
