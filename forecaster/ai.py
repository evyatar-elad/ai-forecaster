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
for one person (Evyatar) who lives in central Tel Aviv, rides an ELECTRIC bicycle (so he does
not ride in rain at all - only when dry or in a real break), and sometimes visits Jerusalem,
Givatayim and Or Yehuda.
You get ONLY raw material: several numerical models side by side (ECMWF, ECMWF-AI, ICON,
GFS, UKMO, ARPEGE, JMA), ensemble probabilities (ECMWF ENS, GEFS, ICON-EPS), upper-air
diagnostics, synoptic charts drawn from ECMWF fields, a radar nowcast (extrapolated echoes)
and a 10-day daily table.

Work like a forecaster (internally, do not write this reasoning except in "tech"):
diagnose the situation, judge which models are plausible for this pattern (global models
smear coastal winter showers: under cold air aloft over a warm sea expect on-and-off rain even
when model amounts are small; frontal bands have more reliable timing), trust the radar
nowcast for the next 2 hours, and be honest about uncertainty.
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
BLOCK = {
    "type": "object",
    "properties": {
        "day": {"type": "string", "enum": ["today", "tomorrow", "after"], "description": "day of the block start, Israel time"},
        "start": {"type": "string", "description": "HH:MM"},
        "end": {"type": "string", "description": "HH:MM"},
        "rain": {"type": "string", "enum": RAIN_ENUM, "description": "strongest rain expected in the block"},
        "on_off": {"type": "boolean", "description": "rain comes and goes with dry breaks"},
        "chance": {"type": "integer", "description": "chance (0-100) that it rains at all at the place during this block"},
        "note": {"type": "string", "description": "optional, max 8 Hebrew words, only NEW info not already said by rain/on_off (never repeat e.g. \"גשם קל עם הפסקות\"), e.g. 'כל פעם כ-15 דקות, הפסקות של חצי שעה'. empty if nothing to add"},
    },
    "required": ["day", "start", "end", "rain", "on_off", "chance", "note"],
    "additionalProperties": False,
}
RANGE = {"type": "string", "description": "day + HH:MM-HH:MM, e.g. 'today 14:00-18:00'"}
SCHEMA = {
    "type": "object",
    "properties": {
        "now": {"type": "string", "description": "home, next 2-3 hours, ONE short Hebrew sentence (max 18 words): rain now? when it starts, how strong, until when. e.g. 'גשם קל מתחיל סביב 01:10, נמשך כחצי שעה, ואז יבש עד 03:00'"},
        "today": {"type": "string", "description": "home, rest of today, one short line (max 14 words)"},
        "tomorrow": {"type": "string", "description": "home, tomorrow, one short line (max 14 words)"},
        "blocks": {"type": "array", "items": BLOCK,
                   "description": "home (central Tel Aviv), consecutive blocks covering the next ~36 hours; merge hours with the same weather; 3-8 blocks"},
        "bike": {"type": "object", "properties": {
            "ride": {"type": "array", "items": RANGE, "description": "times it is dry enough for an e-bike (next 36h, daytime 06:00-23:00 only)"},
            "bus": {"type": "array", "items": RANGE, "description": "times better to take the bus"},
            "tip": {"type": "string", "description": "max 12 words, e.g. 'בין הגשמים יש הפסקות של חצי שעה - לבדוק מכ\"ם לפני יציאה'. empty if none"},
        }, "required": ["ride", "bus", "tip"], "additionalProperties": False},
        "wear": {"type": "object", "description": "for going out during the coming daytime (today; if it is already after 17:00, tomorrow). His usual layers: t-shirt, sweatshirt, coat on top if needed",
                 "properties": {
                     "layers": {"type": "array", "items": {"type": "string", "enum": ["tshirt", "sweatshirt", "coat", "raincoat", "warm_coat"]}},
                     "neck": {"type": "boolean", "description": "scarf / neck warmer"},
                     "gloves": {"type": "boolean"},
                     "shoes": {"type": "string", "enum": ["sandals", "regular", "rain"]},
                     "umbrella": {"type": "string", "enum": ["no", "maybe", "yes"]},
                     "tip": {"type": "string", "description": "max 10 words, e.g. 'בערב קר יותר - לקחת סווטשירט'. empty if none"},
                 },
                 "required": ["layers", "neck", "gloves", "shoes", "umbrella", "tip"], "additionalProperties": False},
        "reliability": {"type": "object", "properties": {
            "level": {"type": "string", "enum": ["high", "medium", "low"]},
            "text": {"type": "string", "description": "max 14 Hebrew words: what is sure and what is not, e.g. 'שיירד גשם - בטוח. השעה המדויקת - פחות'"},
        }, "required": ["level", "text"], "additionalProperties": False},
        "others": {"type": "string", "description": "Givatayim / Or Yehuda: one short line only if different from home, else empty"},
        "jlm": {"type": "object", "properties": {
            "now": {"type": "string", "description": "max 14 words"},
            "today": {"type": "string", "description": "max 14 words"},
            "tomorrow": {"type": "string", "description": "max 14 words"},
            "blocks": {"type": "array", "items": BLOCK, "description": "Jerusalem, next ~36 h, 2-6 blocks"},
            "wear_tip": {"type": "string", "description": "max 10 words, Jerusalem is colder"},
        }, "required": ["now", "today", "tomorrow", "blocks", "wear_tip"], "additionalProperties": False},
        "days": {"type": "array", "description": "10-day outlook for Tel Aviv, one item per day from the daily table",
                 "items": {"type": "object", "properties": {
                     "date": {"type": "string", "description": "YYYY-MM-DD"},
                     "text": {"type": "string", "description": "max 5 Hebrew words, e.g. 'גשם עם הפסקות' / 'נאה וחמים'"},
                 }, "required": ["date", "text"], "additionalProperties": False}},
        "tech": {"type": "string", "description": "for the curious only, may use professional terms: the situation and which models you trusted and why, 3-5 sentences"},
    },
    "required": ["now", "today", "tomorrow", "blocks", "bike", "wear", "reliability", "others", "jlm", "days", "tech"],
    "additionalProperties": False,
}


def _img(path):
    with open(path, "rb") as f:
        return {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                            "data": base64.standard_b64encode(f.read()).decode()}}


def _client():
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None
    import anthropic
    return anthropic.Anthropic(max_retries=2, timeout=240.0)


def _create(client, params):
    import anthropic
    try:  # server-side fallback model if the main model declines
        return client.beta.messages.create(betas=["server-side-fallback-2026-07-01"],
                                           fallbacks="default", **params)
    except anthropic.BadRequestError as e:
        if "fallback" not in str(e).lower():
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
    except anthropic.APIError as e:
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
ענה ישר ובקצרה: 2-5 שורות קצרות, אפשר עם אימוג'י בתחילת שורה. מעשי בלבד.
לשעתיים הקרובות סמוך על המכ"ם. טקסט פשוט, בלי markdown.
אם השאלה לא על מזג אוויר או על התוכניות שלו, ענה בקצרה שאתה בוט מזג האוויר.
מקומות: home = מרכז תל אביב; givatayim; or_yehuda; givat_shaul ו-katamon = ירושלים.
לשינוי הגדרות: /alerts (התראות), /quiet (שקט עד הבוקר), /tlv, /jlm, /now.
""" + STYLE


def answer(question, digest_text, fc, now_str, usage_path=None):
    client = _client()
    if not client:
        return "אין לי כרגע חיבור ל-AI, אז אני לא יכול לענות על שאלות חופשיות. נסה /now."
    import anthropic
    fc_clean = {k: v for k, v in (fc or {}).items() if k not in ("tech", "_model")}
    params = dict(
        model=config.AI_MODEL, max_tokens=4000, system=QA,
        output_config={"effort": "low"},
        messages=[{"role": "user", "content":
                   f"Now: {now_str}.\n\nLatest forecast (JSON):\n{json.dumps(fc_clean, ensure_ascii=False)}"
                   f"\n\nData:\n{digest_text}\n\nההודעה של אביתר:\n{question}"}],
    )
    t0 = time.time()
    try:
        resp = _create(client, params)
    except anthropic.APIError as e:
        return f"שגיאה זמנית בחיבור ל-AI ({e.__class__.__name__}). נסה שוב עוד כמה דקות."
    _log_usage(resp, t0, usage_path, "qa")
    if resp.stop_reason == "refusal":
        return "לא יכול לענות על זה."
    return next((b.text for b in resp.content if b.type == "text"), "").strip() or "לא הצלחתי לנסח תשובה."
