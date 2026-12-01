"""The AI forecaster: Claude reads raw model numbers, ensemble probabilities,
upper-air diagnostics, our synoptic maps and our radar nowcast, and writes
the forecast like a meteorologist would. It is never given anyone else's
forecast text."""
import base64
import json
import os
import time

from . import config

SYSTEM = """You are an experienced Israeli operational meteorologist writing a personal forecast
for one person who commutes by bicycle in Tel Aviv (Gush Dan) and sometimes visits Jerusalem.
You get ONLY raw material: several numerical models side by side (ECMWF, ECMWF-AI, ICON,
GFS, UKMO, ARPEGE, JMA), ensemble probabilities (ECMWF ENS, GEFS, ICON-EPS), upper-air
diagnostics, synoptic charts drawn from ECMWF fields, and a radar nowcast (extrapolated echoes).

How to work, like a forecaster:
1. Diagnose the synoptic situation (troughs, Cyprus low, Red Sea trough, cold air aloft,
   sea-air contrast SST-T850 - above ~13-15 C means convective showers off the coast, a ridge, sharav...).
2. Judge which models are plausible for this pattern. Global models smear coastal convective
   showers: under cold air aloft expect scattered showers even when model precipitation is
   small, and say timing is uncertain. With a frontal band, timing is more reliable.
3. For the next 0-2 hours the radar nowcast beats every model. Use it.
4. Be honest about uncertainty: give probabilities and say where models disagree.
5. Translate into practical decisions: bicycle yes/no and when, umbrella, rain shoes
   (puddles / heavy rain), what to wear (use feels-like temperature and wind), and
   for Jerusalem also cold/wind and any snow risk.

Rain words (use them consistently): טפטוף (<0.7 mm/h), גשם קל, גשם, גשם חזק (>8), גשם עז (>25).
Write in clear, short, natural Hebrew. Times in 24h Israel local time. No long dashes, use "-".
Do not invent data that is not in the input."""

PERIOD = {
    "type": "object",
    "properties": {
        "start": {"type": "string", "description": "HH:MM local, or day + HH:MM"},
        "end": {"type": "string"},
        "rain": {"type": "string", "enum": ["none", "drizzle", "light", "moderate", "heavy", "torrential", "showers"]},
        "prob": {"type": "integer", "description": "chance of rain in this period, 0-100"},
        "text": {"type": "string"},
    },
    "required": ["start", "end", "rain", "prob", "text"],
    "additionalProperties": False,
}
REGION = {
    "type": "object",
    "properties": {
        "region": {"type": "string", "enum": list(config.REGIONS)},
        "now": {"type": "string", "description": "next 2-3 hours, mostly from radar"},
        "today": {"type": "string"},
        "tonight": {"type": "string"},
        "tomorrow": {"type": "string"},
        "periods": {"type": "array", "items": PERIOD, "description": "rain timeline for the next 36 h"},
        "bike": {"type": "string"},
        "walk": {"type": "string", "description": "umbrella / rain shoes / nothing"},
        "clothing": {"type": "string"},
    },
    "required": ["region", "now", "today", "tonight", "tomorrow", "periods", "bike", "walk", "clothing"],
    "additionalProperties": False,
}
SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string", "description": "one line, the most important thing"},
        "synoptic": {"type": "string", "description": "what is happening and why, 2-4 sentences"},
        "models": {"type": "string", "description": "agreement/disagreement between models, which you trust and why"},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "regions": {"type": "array", "items": REGION},
        "next_days": {"type": "string", "description": "days 2-3 outlook, short"},
    },
    "required": ["headline", "synoptic", "models", "confidence", "regions", "next_days"],
    "additionalProperties": False,
}


def _img(path):
    with open(path, "rb") as f:
        return {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                            "data": base64.standard_b64encode(f.read()).decode()}}


def forecast(digest_text, images, now_str, usage_path=None):
    """-> (dict forecast, usage dict) or (None, error string)."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None, "no ANTHROPIC_API_KEY"
    import anthropic
    client = anthropic.Anthropic(max_retries=3)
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
        try:  # server-side fallback model if the main model declines
            resp = client.beta.messages.create(betas=["server-side-fallback-2026-07-01"],
                                               fallbacks="default", **params)
        except anthropic.BadRequestError as e:
            if "fallback" not in str(e).lower():
                raise
            resp = client.messages.create(**params)
    except anthropic.APIError as e:
        return None, f"API error: {e}"
    if resp.stop_reason == "refusal":
        return None, "refusal"
    text = next((b.text for b in resp.content if b.type == "text"), "")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None, f"bad JSON ({resp.stop_reason})"
    u = resp.usage
    cost = (u.input_tokens * 4 + u.output_tokens * 20) / 1e6
    usage = {"t": int(time.time()), "in": u.input_tokens, "out": u.output_tokens,
             "usd": round(cost, 4), "sec": round(time.time() - t0, 1), "model": resp.model}
    if usage_path:
        try:
            hist = json.load(open(usage_path))
        except Exception:
            hist = []
        hist.append(usage)
        json.dump(hist[-500:], open(usage_path, "w"))
    return data, usage
