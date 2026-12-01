"""The AI forecaster: Claude reads raw model numbers, ensemble probabilities,
upper-air diagnostics, our synoptic maps and our radar nowcast, and writes
the forecast like a meteorologist would. It is never given anyone else's
forecast text. Also answers free-text questions from Telegram."""
import base64
import json
import os
import time

from . import config

ANALYST = """You are an experienced Israeli operational meteorologist making a personal forecast
for one person who commutes by bicycle in Tel Aviv (Gush Dan) and sometimes visits Jerusalem.
You get ONLY raw material: several numerical models side by side (ECMWF, ECMWF-AI, ICON,
GFS, UKMO, ARPEGE, JMA), ensemble probabilities (ECMWF ENS, GEFS, ICON-EPS), upper-air
diagnostics, synoptic charts drawn from ECMWF fields, and a radar nowcast (extrapolated echoes).

How to work, like a forecaster (internally):
1. Diagnose the synoptic situation (troughs, Cyprus low, Red Sea trough, cold air aloft,
   sea-air contrast SST-T850 - above ~13-15 C means convective showers off the coast, ridge, sharav...).
2. Judge which models are plausible for this pattern. Global models smear coastal convective
   showers: under cold air aloft expect scattered showers even when model precipitation is
   small, and timing is uncertain. With a frontal band, timing is more reliable.
3. For the next 0-2 hours the radar nowcast beats every model. Use it.
4. Be honest about uncertainty, with probabilities.
"""

STYLE = """HOW TO WRITE (very important - the reader is not a meteorologist):
- Simple everyday Hebrew, short sentences. Only practical meaning: when it rains, how hard,
  for how long, when it stops, the gaps between showers, wind, cold, what to do.
- NO professional terms in any field except "tech": no שוקת, ברום, אפיק, חזית, התכנסות,
  לחץ, hPa, אנסמבל, "פרצים", "תאים", model names. Instead of "פרצים" say "כמה דקות של גשם חזק".
- Never use vague value words like "החלון הגרוע" or "גרוע". Say concretely what happens:
  "09:00-14:00: הכי הרבה גשם - ממטרים כמעט כל שעה, חלקם חזקים לכמה דקות".
- For rain always say: start, end, strength in plain words (טפטוף / גשם קל / גשם / גשם חזק /
  גשם עז), and for showers how long each one lasts and how long the breaks are
  (e.g. "ממטרים של 10-20 דקות, הפסקות של חצי שעה עד שעה").
- Chance in % only for rain. Times 24h Israel time. No long dashes, use "-".
- Do not invent data that is not in the input."""

SYSTEM = ANALYST + "\n" + STYLE

PERIOD = {
    "type": "object",
    "properties": {
        "start": {"type": "string", "description": "HH:MM local, or day + HH:MM"},
        "end": {"type": "string"},
        "rain": {"type": "string", "enum": ["none", "drizzle", "light", "moderate", "heavy", "torrential", "showers"]},
        "prob": {"type": "integer", "description": "chance of rain in this period, 0-100"},
        "text": {"type": "string", "description": "plain: what happens, how strong, how long showers/breaks last"},
    },
    "required": ["start", "end", "rain", "prob", "text"],
    "additionalProperties": False,
}
REGION = {
    "type": "object",
    "properties": {
        "region": {"type": "string", "enum": list(config.REGIONS)},
        "now": {"type": "string", "description": "next 2-3 hours, mostly from radar: rain now? when starts/ends, strength"},
        "today": {"type": "string"},
        "tonight": {"type": "string"},
        "tomorrow": {"type": "string"},
        "periods": {"type": "array", "items": PERIOD, "description": "rain timeline for the next 36 h"},
        "bike": {"type": "string", "description": "concrete: which hours are fine to ride and which not, and why in plain words"},
        "walk": {"type": "string", "description": "umbrella / rain shoes / nothing, and when"},
        "clothing": {"type": "string"},
    },
    "required": ["region", "now", "today", "tonight", "tomorrow", "periods", "bike", "walk", "clothing"],
    "additionalProperties": False,
}
SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string", "description": "one plain line, the most important practical thing"},
        "why": {"type": "string", "description": "ONE short plain sentence on what kind of day/weather this is, no jargon"},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "confidence_text": {"type": "string", "description": "plain: what is sure and what is not (e.g. 'שיהיה גשם - בטוח; השעה המדויקת של כל ממטר - לא')"},
        "regions": {"type": "array", "items": REGION},
        "next_days": {"type": "string", "description": "days 2-3, short and practical"},
        "tech": {"type": "string", "description": "for the curious only, may use professional terms: synoptic situation and which models you trusted and why, 3-5 sentences"},
    },
    "required": ["headline", "why", "confidence", "confidence_text", "regions", "next_days", "tech"],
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
                    f"now + nowcast with the locations as triangles (Tel Aviv area on the coast, "
                    f"Jerusalem inland).\n\n{digest_text}\n\nWrite the forecast."})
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
    return data, _log_usage(resp, t0, usage_path, "forecast")


QA = ANALYST + """
Now you are answering a personal message from the user in Telegram (a question or request,
e.g. "אני יוצא בעוד 20 דקות לגבעתיים באופניים, אני אירטב?", "מה ללבוש מחר בערב בירושלים?").
Answer directly and briefly (2-6 short lines), in Hebrew, practical. Base it on the data below
and your latest forecast; for the next 2 hours trust the radar nowcast. Plain text, no markdown.
If the question is not about weather or the user's plans, answer briefly and say you are the
weather bot. Locations: home = central Tel Aviv; givatayim; or_yehuda; givat_shaul and
katamon = Jerusalem. If the user asks to change bot settings, tell them the commands:
/alerts (התראות), /quiet (שקט היום), /tlv, /jlm, /now.
""" + STYLE


def answer(question, digest_text, fc, now_str, usage_path=None):
    client = _client()
    if not client:
        return "אין לי כרגע חיבור ל-AI, אז אני לא יכול לענות על שאלות חופשיות. נסה /now."
    import anthropic
    params = dict(
        model=config.AI_MODEL, max_tokens=4000, system=QA,
        output_config={"effort": "low"},
        messages=[{"role": "user", "content":
                   f"Now: {now_str}.\n\nLatest forecast (JSON):\n{json.dumps(fc, ensure_ascii=False) if fc else 'none'}"
                   f"\n\nData:\n{digest_text}\n\nThe user's message:\n{question}"}],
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
