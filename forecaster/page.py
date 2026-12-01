"""Static web page (GitHub Pages). Mobile first. Main screen = home (central
Tel Aviv); other places, maps and details live in expanders."""
import html
from datetime import datetime, timedelta

from . import config, render as R
from .analysis import _local
from .messages import radar_line

e = html.escape
RAIN_COLOR = {"none": "var(--dry)", "drizzle": "var(--r1)", "light": "var(--r2)",
              "moderate": "var(--r3)", "heavy": "var(--r4)", "violent": "var(--r5)"}

CSS = """
:root{--bg:#f3f5f8;--card:#fff;--ink:#16202b;--mute:#5f6b78;--line:#e4e8ee;--dry:#e9edf2;
--r1:#cfe5ff;--r2:#8fc3ff;--r3:#4a97ef;--r4:#1d5fc4;--r5:#0f3a80;--ok:#1f9d55;--okbg:#e3f6ea;--no:#c2410c;--nobg:#fdecdf;
--acc:#1d5fc4;--hero1:#e8f1ff;--hero2:#f7faff;--warn:#fff6e0;--bad:#ffe6e3;--shadow:0 1px 2px rgba(16,24,40,.06),0 2px 8px rgba(16,24,40,.05)}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#0f141a;--card:#18202a;--ink:#e9eef4;--mute:#9aa7b4;--line:#28323e;--dry:#25303c;
--r1:#29425f;--r2:#2f6fb5;--r3:#4b95ea;--r4:#8cc0ff;--r5:#cfe5ff;--ok:#4ade80;--okbg:#173524;--no:#fb923c;--nobg:#3a2418;--acc:#7fb5ff;--hero1:#16263a;--hero2:#18202a;--warn:#3a3018;--bad:#3d1f1d;--shadow:none}}
:root[data-theme="dark"]{--bg:#0f141a;--card:#18202a;--ink:#e9eef4;--mute:#9aa7b4;--line:#28323e;--dry:#25303c;
--r1:#29425f;--r2:#2f6fb5;--r3:#4b95ea;--r4:#8cc0ff;--r5:#cfe5ff;--ok:#4ade80;--okbg:#173524;--no:#fb923c;--nobg:#3a2418;--acc:#7fb5ff;--hero1:#16263a;--hero2:#18202a;--warn:#3a3018;--bad:#3d1f1d;--shadow:none}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 "Heebo",system-ui,-apple-system,"Segoe UI",Arial,sans-serif}
main{max-width:720px;margin:0 auto;padding:12px 16px 40px}
header{display:flex;justify-content:space-between;align-items:baseline;gap:8px;flex-wrap:wrap;margin:6px 2px 10px}
h1{font-size:1.35rem;margin:0;font-weight:800}
h2{font-size:1.05rem;margin:0 0 10px;font-weight:700}
.mute{color:var(--mute);font-size:.85rem}
.card{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:16px;margin:12px 0;box-shadow:var(--shadow)}
.hero{background:linear-gradient(160deg,var(--hero1),var(--hero2))}
.place{font-size:.9rem;color:var(--mute);font-weight:600}
.big{display:flex;align-items:center;gap:14px;margin:8px 0 4px}
.big .ic{font-size:3rem;line-height:1}
.big .tx{font-size:1.3rem;font-weight:700;line-height:1.35}
.sub{margin:4px 0 0;color:var(--ink)}
.pill{display:inline-flex;align-items:center;gap:6px;border-radius:999px;padding:6px 12px;font-weight:600;font-size:.95rem;margin-top:10px}
.pill.ok{background:var(--okbg);color:var(--ok)} .pill.no{background:var(--nobg);color:var(--no)}
.bars{display:flex;align-items:flex-end;gap:3px;height:100px;margin-top:14px;padding-bottom:2px;border-bottom:1px solid var(--line)}
.bars div{flex:1;border-radius:4px 4px 0 0;min-height:3px;cursor:pointer}
.bars .past{opacity:.45}
.bars .nowmark{flex:0 0 2px;background:var(--ink);height:100%;border-radius:0;opacity:.5}
.bx{display:flex;justify-content:space-between;font-size:.75rem;color:var(--mute);margin-top:4px}
.rows{display:flex;flex-direction:column;gap:6px}
.row{display:grid;grid-template-columns:88px 28px 1fr;align-items:center;gap:8px;padding:8px 10px;border-radius:12px;background:var(--bg);border-inline-start:6px solid var(--dry)}
.row .t{font-variant-numeric:tabular-nums;font-weight:600;direction:ltr;text-align:right}
.row .i{font-size:1.3rem;text-align:center}
.row .n{font-size:.85rem;color:var(--mute)}
.chance{display:inline-block;font-size:.78rem;font-weight:700;border-radius:999px;padding:1px 8px;background:var(--card);white-space:nowrap;margin-inline-start:6px;color:var(--acc)}
.dayh{font-weight:700;margin:12px 2px 6px;color:var(--mute);font-size:.9rem}
.lead{font-size:1.02rem;margin:0 0 10px}
.ride{display:flex;height:26px;border-radius:8px;overflow:hidden;margin:6px 0 2px}
.ride div{height:100%}
.rx{display:flex;justify-content:space-between;font-size:.72rem;color:var(--mute)}
.chips{display:flex;flex-wrap:wrap;gap:8px}
.chip{display:inline-flex;align-items:center;gap:6px;background:var(--bg);border:1px solid var(--line);border-radius:12px;padding:8px 12px;font-weight:600}
.chip b{font-size:1.4rem}
.rel{display:flex;align-items:center;gap:10px}
.dots{font-size:1.2rem;letter-spacing:2px;color:var(--acc)}
.hours{display:flex;gap:6px;overflow-x:auto;padding-bottom:6px;scroll-snap-type:x mandatory}
.h{flex:0 0 58px;text-align:center;background:var(--bg);border-radius:12px;padding:8px 4px;scroll-snap-align:start;cursor:pointer}
.h .hh{font-size:.8rem;color:var(--mute)} .h .hi{font-size:1.4rem;margin:2px 0} .h .ht{font-weight:700}
.h .hp{font-size:.75rem;color:var(--acc);font-weight:700;min-height:1em}
.days{display:flex;flex-direction:column}
.d{display:grid;grid-template-columns:62px 28px minmax(0,1fr) 34px 26px 56px 26px;align-items:center;gap:6px;padding:9px 0;border-bottom:1px solid var(--line);font-size:.92rem;cursor:pointer}
.d:last-child{border-bottom:0}
.d .dn{font-weight:700} .d .dn small{display:block;color:var(--mute);font-weight:400}
.d .di{font-size:1.3rem;text-align:center} .d .dt{color:var(--mute);font-size:.85rem}
.d .dp{color:var(--acc);font-weight:700;font-size:.8rem;text-align:center}
.d .lo,.d .hi2{font-variant-numeric:tabular-nums;text-align:center}
.d .lo{color:var(--mute)}
.track{height:6px;border-radius:3px;background:var(--dry);position:relative}
.track span{position:absolute;top:0;bottom:0;border-radius:3px;background:linear-gradient(270deg,#5aa7f0,#f6b23c)}
details.card>summary{list-style:none;cursor:pointer;font-weight:700;display:flex;justify-content:space-between;align-items:center}
details.card>summary::-webkit-details-marker{display:none}
details.card>summary::after{content:"▾";color:var(--mute);transition:transform .2s}
details.card[open]>summary::after{transform:rotate(180deg)}
details.card[open]>summary{margin-bottom:10px}
.legend{display:flex;flex-wrap:wrap;gap:6px 12px;font-size:.78rem;color:var(--mute);margin-top:10px}
.legend i{display:inline-block;width:12px;height:12px;border-radius:3px;vertical-align:-2px;margin-inline-end:4px}
img{max-width:100%;height:auto;border-radius:10px}
#map{height:360px;border-radius:12px}
.mapbar{display:flex;align-items:center;gap:10px;margin:8px 0}
.mapbar button{border:1px solid var(--line);background:var(--bg);color:var(--ink);border-radius:999px;padding:4px 12px;font:inherit;cursor:pointer}
#stale{display:none;background:var(--bad);border:1px solid #d33;padding:10px 12px;border-radius:12px}
.mtable{display:flex;flex-direction:column;gap:4px;font-size:.88rem}
.mrow{display:grid;grid-template-columns:110px 1fr 60px;gap:8px;align-items:center}
.mrow .md{letter-spacing:1px;direction:ltr;text-align:right}
.place2{padding:10px 0;border-bottom:1px solid var(--line)} .place2:last-child{border-bottom:0}
#tip{position:fixed;z-index:9;max-width:260px;background:var(--ink);color:var(--bg);font-size:.85rem;padding:8px 10px;border-radius:10px;display:none;pointer-events:none}
ul{margin:6px 0;padding-inline-start:20px}
"""


# ---------- pieces ----------
def tipattr(text):
    return f' data-tip="{e(text)}" title="{e(text)}"' if text else ""


def _bar(f, past):
    k = R.rate_key(f["rate"])
    h = 8 + R.ORDER.index(k) * 18 if k != "none" else 3
    col = RAIN_COLOR[k] if k != "none" else "var(--line)"
    when = f"{_local(f['t']):%H:%M}"
    tip = f"{when} (היה): {R.RAIN[k][0]}" if past else f"{when}: {R.RAIN[k][0]}" + (f" - {R.RAIN[k][2]}" if k != "none" else "")
    cls = ' class="past"' if past else ""
    return f'<div{cls} style="height:{h}px;background:{col}"{tipattr(tip)}></div>'


def now_bars(loc_radar):
    past = loc_radar["past"][-6:]
    fut = loc_radar["future"]
    cells = [_bar(f, True) for f in past] + ['<div class="nowmark"></div>'] + [_bar(f, False) for f in fut]
    # page is RTL: first child on the right -> time flows right to left
    return (f'<div class="bars">{"".join(cells)}</div>'
            f'<div class="bx"><span>{_local(past[0]["t"]):%H:%M}</span><span>עכשיו</span>'
            f'<span>{_local(fut[5]["t"]):%H:%M}</span><span>{_local(fut[-1]["t"]):%H:%M}</span></div>')


def legend():
    items = "".join(f'<span><i style="background:{RAIN_COLOR[k]}"></i>{R.RAIN[k][0]} - {R.RAIN[k][2]}</span>'
                    for k in R.ORDER[1:])
    return f'<div class="legend">{items}</div>'


def block_row(b):
    word, icon, expl = R.RAIN.get(b["rain"], R.RAIN["none"])
    color = RAIN_COLOR.get(b["rain"], "var(--dry)")
    if b["rain"] == "none":
        txt, chance = "יבש", ""
    else:
        txt = R.rain_phrase(b["rain"], b.get("on_off"))
        chance = (f'<span class="chance"{tipattr(f"הסיכוי שיירד גשם בבית בשעות האלה: {b["chance"]}%")}>'
                  f'{R.chance_word(b["chance"])} {b["chance"]}%</span>')
    note = f'<div class="n">{e(b["note"])}</div>' if b.get("note") else ""
    tip = f"{word}: {expl}" if b["rain"] != "none" else ""
    return (f'<div class="row" style="border-inline-start-color:{color}"{tipattr(tip)}>'
            f'<span class="t">{e(b["start"])}-{e(b["end"])}</span><span class="i">{icon}</span>'
            f'<div><div>{e(txt)}{chance}</div>{note}</div></div>')


def blocks_html(blocks, now):
    out, cur = [], None
    for b in blocks:
        if b.get("day") != cur:
            cur = b.get("day")
            out.append(f'<div class="dayh">{R.day_label(R.block_day(b, now), now)}</div>')
        out.append(block_row(b))
    return '<div class="rows">' + "".join(out) + "</div>"


def _parse_range(r):
    try:
        dk, rng = r.split()
        a, b = rng.split("-")
        ah, am = map(int, a.split(":"))
        bh, bm = map(int, b.split(":"))
        return dk, ah + am / 60, (bh + bm / 60) or 24
    except ValueError:
        return None


def ride_bar(bike, dk):
    start, end = 6, 23
    segs = []
    for kind, lst in (("ok", bike.get("ride", [])), ("no", bike.get("bus", []))):
        for r in lst:
            p = _parse_range(r)
            if p and p[0] == dk:
                a, b = max(start, p[1]), min(end, p[2])
                if b > a:
                    segs.append((a, b, kind, r.split()[1]))
    if not segs:
        return ""
    segs.sort()
    out, pos = [], start
    for a, b, kind, txt in segs:
        a = max(a, pos)
        if b <= a:
            continue
        if a > pos:
            out.append(f'<div style="width:{(a - pos) / (end - start) * 100:.2f}%;background:var(--dry)"></div>')
        col = "var(--ok)" if kind == "ok" else "var(--no)"
        lab = ("🚲 אפשר לרכוב " if kind == "ok" else "🚌 עדיף אוטובוס ") + txt
        out.append(f'<div style="width:{(b - a) / (end - start) * 100:.2f}%;background:{col};opacity:.85"{tipattr(lab)}></div>')
        pos = b
    if pos < end:
        out.append(f'<div style="width:{(end - pos) / (end - start) * 100:.2f}%;background:var(--dry)"></div>')
    ticks = "".join(f"<span>{h:02d}</span>" for h in range(6, 24, 3))
    return f'<div class="ride">{"".join(out)}</div><div class="rx">{ticks}</div>'


def ride_text(bike, dk):
    ride = [r.split()[1] for r in bike.get("ride", []) if r.split()[0] == dk]
    bus = [r.split()[1] for r in bike.get("bus", []) if r.split()[0] == dk]
    parts = []
    span = lambda xs: ", ".join(f'<span dir="ltr">{e(x)}</span>' for x in xs)
    if ride:
        parts.append("🚲 לרכוב: " + span(ride))
    if bus:
        parts.append("🚌 אוטובוס: " + span(bus))
    return f'<p class="mute" style="margin:4px 0 0">{"<br>".join(parts)}</p>' if parts else ""


def hours_strip(outlook, n=24):
    cells = []
    for h in outlook[:n]:
        if h["temp"] is None:
            continue
        t = datetime.fromisoformat(h["t"]).replace(tzinfo=config.TZ)
        p = round(h["p"] * 100)
        tip = (f"{t:%H:%M} · {h['temp']:.0f}° (מרגיש {h['feels']:.0f}°) · סיכוי לגשם {p}%"
               + (f" · רוח עד {h['gust']:.0f} קמ\"ש" if h.get("gust") else ""))
        lab = "עכשיו" if not cells else f"{t:%H}:00"
        cells.append(f'<div class="h"{tipattr(tip)}><div class="hh">{lab}</div><div class="hi">{R.hour_icon(h, t)}</div>'
                     f'<div class="ht">{h["temp"]:.0f}°</div><div class="hp">{f"{p}%" if p >= 20 else ""}</div></div>')
    return f'<div class="hours">{"".join(cells)}</div>'


def days_html(outlook_days, ai_days, now):
    rows_in = [r for r in (outlook_days or []) if r.get("temperature_2m_min") is not None]
    if not rows_in:
        return ""
    texts = {d["date"]: d["text"] for d in (ai_days or [])}
    lo = min(r["temperature_2m_min"] for r in rows_in)
    hi = max(r["temperature_2m_max"] for r in rows_in)
    span = max(1, hi - lo)
    rows = []
    for r in rows_in:
        d = datetime.fromisoformat(r["date"]).replace(tzinfo=config.TZ)
        dd = (d.date() - now.date()).days
        if dd < 0:
            continue
        name = {0: "היום", 1: "מחר"}.get(dd, R.DAYS_FULL[d.weekday()])
        p = r.get("p_wet")
        pc = f"{round(p * 100)}%" if p is not None and p >= 0.15 else ""
        a = (r["temperature_2m_min"] - lo) / span * 100
        b = (r["temperature_2m_max"] - lo) / span * 100
        mm = r.get("precipitation_sum") or 0
        tip = (f"{name} {d.day}/{d.month}: {r['temperature_2m_min']:.0f}-{r['temperature_2m_max']:.0f}°"
               + (f", סיכוי ליום גשום {round(p * 100)}%" if p is not None else "")
               + (f", כ-{mm:.0f} מ\"מ" if mm >= 1 else "")
               + (f", רוח עד {r['wind_gusts_10m_max']:.0f} קמ\"ש" if r.get("wind_gusts_10m_max") else ""))
        rows.append(f'<div class="d"{tipattr(tip)}><div class="dn">{name}<small>{d.day}/{d.month}</small></div>'
                    f'<div class="di">{R.daily_icon(r)}</div><div class="dt">{e(texts.get(r["date"], ""))}</div>'
                    f'<div class="dp">{pc}</div><div class="lo">{r["temperature_2m_min"]:.0f}°</div>'
                    f'<div class="track"><span style="right:{a:.0f}%;left:{100 - b:.0f}%"></span></div>'
                    f'<div class="hi2">{r["temperature_2m_max"]:.0f}°</div></div>')
    return f'<div class="days">{"".join(rows)}</div>'


def models_html(outlook, hours=36):
    if not outlook:
        return ""
    names = list(outlook[0]["models"].keys())
    rows = []
    for i in range(0, min(hours, len(outlook)), 3):
        grp = outlook[i:i + 3]
        t = datetime.fromisoformat(grp[0]["t"])
        wet = [m for m in names if any((g["models"].get(m) or 0) >= 0.3 for g in grp)]
        dots = "".join("●" if m in wet else "○" for m in names)
        tip = ("צופים גשם: " + ", ".join(wet)) if wet else "אף מודל לא צופה גשם"
        rows.append(f'<div class="mrow"{tipattr(tip)}><span>{R.DAYS[t.weekday()]} {t:%H}:00-{(t.hour + 3) % 24:02d}:00</span>'
                    f'<span class="md">{dots}</span><span class="mute">{len(wet)} מתוך {len(names)}</span></div>')
    return (f'<p class="mute">כל עיגול = תוכנת חיזוי אחרת ({", ".join(names)}). ● = צופה גשם בבית באותן 3 שעות. '
            f'הרבה עיגולים מלאים = כולם מסכימים שיירד גשם.</p><div class="mtable">{"".join(rows)}</div>')


def wear_html(w, outlook):
    chips = "".join(f'<span class="chip"><b>{i}</b>{e(t)}</span>' for i, t in R.wear_items(w))
    tl = R.temps_line(outlook)
    tip = f'<p class="sub">💡 {e(w["tip"])}</p>' if w.get("tip") else ""
    return f'<div class="chips">{chips}</div><p class="sub">{e(tl)}</p>{tip}'


def next_line(blocks, rad, now):
    """after the radar's 2 hours: the next rain block (if dry now) or the next dry one."""
    horizon = now + timedelta(hours=2)
    for b in blocks:
        try:
            end = R.block_day(b, now).replace(hour=int(b["end"][:2]) % 24, minute=0, second=0, microsecond=0)
        except ValueError:
            continue
        if b["end"].startswith("00") or b["end"].startswith("24"):
            end += timedelta(days=1)
        if end <= horizon:
            continue
        lab = R.day_label(R.block_day(b, now), now).split(" · ")[0]
        if rad["raining"] or rad["start"]:
            if b["rain"] == "none":
                return f"אחר כך יבש: {lab} {b['start']}-{b['end']}"
        elif b["rain"] != "none":
            return (f"הגשם הבא: {lab} {b['start']}-{b['end']}, {R.rain_phrase(b['rain'], b.get('on_off'))} "
                    f"({R.chance_word(b['chance'])}, {b['chance']}%)")
    return ""


# ---------- page ----------
def build(path, an, fc, fc_meta, radar_data, now, status, outlook_days=None):
    fc = fc or R.rule_forecast(an, now)
    home = an["locations"]["home"]
    rad = home.get("radar")
    roll = an["regions"]["dan"]["outlook"]
    P = ['<div id="stale">⚠️ הדף לא התעדכן כבר כמה שעות - ייתכן שיש תקלה בבוט.</div>']
    upd = f"עודכן {now:%H:%M}" + (f" · מכ\"ם {_local(radar_data['time']):%H:%M}" if radar_data else "")
    P.append(f'<header><h1>🌦 חזאי AI של אביתר</h1><span class="mute">{upd}</span></header>')
    if status:
        P.append(f'<div class="card" style="background:var(--warn)">{e(status)}</div>')

    # hero: home, now
    if rad and radar_data:
        key = R.rate_key(max(rad["rate"], 0.2)) if rad["raining"] else (
            R.rate_key(max(rad["peak"], 0.2)) if rad["start"] else "none")
        icon = R.RAIN[key][1] if key != "none" else (R.hour_icon(roll[0], now) if roll else "☀️")
        soon = rad["raining"] or (rad["start"] and rad["start"] - now.timestamp() < 40 * 60)
        if soon:
            pill = '<span class="pill no">🚌 עכשיו עדיף אוטובוס</span>'
        else:
            until = f" עד {_local(rad['start']):%H:%M}" if rad["start"] else ""
            pill = f'<span class="pill ok">🚲 עכשיו אפשר לרכוב{until}</span>'
        sub = next_line(fc.get("blocks", []), rad, now)
        sub = f'<p class="sub">{e(sub)}</p>' if sub else ""
        P.append(f'<section class="card hero"><div class="place">🏠 בית · מרכז תל אביב · {R.day_label(now, now)}</div>'
                 f'<div class="big"><span class="ic">{icon}</span><span class="tx">{e(radar_line(rad))}</span></div>'
                 f'{sub}{pill}{now_bars(radar_data["locations"]["home"])}'
                 f'<p class="mute" style="margin:8px 0 0">הגשם בשעה האחרונה ובשעתיים הקרובות לפי המכ"ם. לחיצה על עמודה = פירוט.</p></section>')

    # today / tomorrow
    head = fc.get("today") or ""
    P.append('<section class="card"><h2>🕐 היום ומחר</h2>'
             + (f'<p class="lead">{e(head)}</p>' if head else "")
             + blocks_html(fc.get("blocks", []), now)
             + (f'<p class="lead" style="margin-top:12px"><b>מחר:</b> {e(fc["tomorrow"])}</p>' if fc.get("tomorrow") else "")
             + legend() + "</section>")

    # bike
    bike = fc.get("bike") or {}
    parts = []
    for dk, dt in (("today", now), ("tomorrow", now + timedelta(days=1))):
        rb = ride_bar(bike, dk)
        if rb:
            parts.append(f'<div class="dayh">{R.day_label(dt, now)}</div>{rb}{ride_text(bike, dk)}')
    bt = f'<p class="sub">💡 {e(bike["tip"])}</p>' if bike.get("tip") else ""
    P.append('<section class="card"><h2>🚲 מתי לרכוב</h2>' + "".join(parts)
             + '<div class="legend"><span><i style="background:var(--ok)"></i>יבש - אפשר לרכוב</span>'
               f'<span><i style="background:var(--no)"></i>גשם - עדיף אוטובוס</span></div>{bt}</section>')

    # wear
    P.append(f'<section class="card"><h2>👕 מה ללבוש</h2>{wear_html(fc.get("wear") or {}, roll)}</section>')

    # reliability
    rel = fc.get("reliability")
    if rel:
        dots, word = R.REL[rel["level"]]
        P.append(f'<section class="card"><h2>🎯 כמה זה בטוח</h2><div class="rel"><span class="dots">{dots}</span>'
                 f'<span><b>אמינות {word}</b> - {e(rel["text"])}</span></div>'
                 f'<details style="margin-top:10px"><summary class="mute">מה אומרות תוכנות החיזוי השונות</summary>{models_html(roll)}</details></section>')

    # hourly
    P.append(f'<section class="card"><h2>⏱ שעה אחרי שעה</h2>{hours_strip(roll)}'
             '<p class="mute" style="margin:6px 0 0">האחוז = הסיכוי שיירד גשם באותה שעה. לחיצה = פירוט.</p></section>')

    # 10 days
    dh = days_html(outlook_days, fc.get("days"), now)
    if dh:
        P.append(f'<section class="card"><h2>📅 תשקיף ל-10 ימים</h2>{dh}'
                 '<p class="mute" style="margin:6px 0 0">האחוז = הסיכוי ליום גשום. ככל שהיום רחוק יותר, התחזית פחות בטוחה.</p></section>')

    # ---- expanders ----
    jl = fc.get("jlm") or {}
    jp = [f'<div class="place2"><b>{e(an["locations"][k]["name"])}</b><br>{e(radar_line(an["locations"][k]["radar"]))}</div>'
          for k in ("givat_shaul", "katamon")]
    P.append('<details class="card"><summary>⛰ ירושלים</summary>' + "".join(jp)
             + (f'<p class="lead" style="margin-top:10px">{e(jl["today"])}</p>' if jl.get("today") else "")
             + (blocks_html(jl["blocks"], now) if jl.get("blocks") else "")
             + (f'<p class="lead" style="margin-top:10px"><b>מחר:</b> {e(jl["tomorrow"])}</p>' if jl.get("tomorrow") else "")
             + f'<p class="sub">{e(R.temps_line(an["regions"]["jlm"]["outlook"]))}</p>'
             + (f'<p class="sub">💡 {e(jl["wear_tip"])}</p>' if jl.get("wear_tip") else "") + "</details>")
    op = [f'<div class="place2"><b>{e(an["locations"][k]["name"])}</b><br>{e(radar_line(an["locations"][k]["radar"]))}</div>'
          for k in ("givatayim", "or_yehuda")]
    if fc.get("others"):
        op.append(f'<p class="sub">{e(fc["others"])}</p>')
    P.append(f'<details class="card"><summary>📍 גבעתיים ואור יהודה</summary>{"".join(op)}</details>')

    P.append("""<details class="card" id="radar"><summary>🛰 מפת גשם חיה (מכ"ם)</summary>
<div class="mapbar"><button id="play" type="button">⏸ עצור</button><span id="ftime" class="mute"></span></div>
<div id="map"></div>
<p class="mute">הגשם בשעתיים האחרונות, בלופ. כחול בהיר = חלש, כהה = חזק. הנקודות = המקומות שלך.</p></details>""")
    P.append('<details class="card"><summary>🗺 המפות שהחזאי מסתכל עליהן</summary>'
             '<h2 style="margin-top:4px">הגשם עכשיו, ובעוד חצי שעה, שעה ושעתיים</h2><img src="radar.png" alt="מכ&quot;ם ותחזית לשעתיים" loading="lazy">'
             '<h2 style="margin-top:14px">מפת מזג האוויר הגדולה (36 שעות)</h2><img src="synoptic.png" alt="מפה סינופטית" loading="lazy">'
             '<p class="mute">קווים שחורים = לחץ אוויר, קווים כחולים = אוויר קר בגובה, צבע = טמפרטורה בגובה 1.5 ק"מ. '
             'החזאי משתמש בה כדי להבין מה מביא את הגשם.</p>'
             + (f'<h2 style="margin-top:14px">ההסבר המקצועי של החזאי</h2><p>{e(fc["tech"])}</p>' if fc.get("tech") else "")
             + "</details>")
    model_name = (fc_meta or {}).get("model") or config.AI_MODEL
    when = f"{_local(fc_meta['t']):%H:%M}" if fc_meta else "-"
    P.append(f"""<details class="card"><summary>ℹ️ איך זה עובד</summary>
<ul>
<li><b>השעתיים הקרובות - מכ"ם:</b> כל 5 דקות הבוט מוריד את תמונות המכ"ם של השעתיים האחרונות, מחשב לאן הגשם זז ובאיזו מהירות, וממשיך את התנועה קדימה. לכל מקום נבדק גם רדיוס של 3 ק"מ.</li>
<li><b>הימים הקרובים - 7 תוכנות חיזוי:</b> ECMWF, ECMWF-AI, ICON, GFS, UKMO, ARPEGE, JMA, ועוד מאות הרצות שלהן עם שינויים קטנים. מהן מחושב הסיכוי לגשם.</li>
<li><b>החזאי:</b> Claude Opus 5.5 של Anthropic. 4 פעמים ביום (ועוד כשהתחזית משתנה) הוא מקבל את המספרים הגולמיים, את המפות ואת המכ"ם, ומחליט כמו חזאי מה צפוי ומה זה אומר בשבילך. הוא לא מקבל תחזיות של אף אתר. הניתוח האחרון: {when} ({e(model_name)}).</li>
<li><b>בית מול גוש דן:</b> המכ"ם מדויק לבית עצמו (בערך קילומטר). תוכנות החיזוי רואות את כל תל אביב והסביבה.</li>
<li><b>בהמשך:</b> השוואה למדידות של השירות המטאורולוגי, כדי ללמוד איזו תוכנה צודקת באיזה מצב.</li>
</ul></details>""")

    gen = int(now.timestamp())
    pts = [[v[1], v[2]] for v in config.LOCATIONS.values()]
    js = f"""
<div id="tip"></div>
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js"></script>
<script>
(function(){{
 var gen={gen}; if(Date.now()/1000-gen>3*3600) document.getElementById('stale').style.display='block';
 setTimeout(function(){{ if(!document.querySelector('details[open]')) location.reload(); }}, 5*60*1000);
 var tip=document.getElementById('tip');
 function show(el,x,y){{ tip.textContent=el.getAttribute('data-tip'); tip.style.display='block';
   var w=tip.offsetWidth; tip.style.left=Math.max(8,Math.min(window.innerWidth-w-8,x-w/2))+'px'; tip.style.top=Math.max(8,y-tip.offsetHeight-12)+'px'; }}
 document.addEventListener('click',function(ev){{ var el=ev.target.closest('[data-tip]'); if(el){{ show(el,ev.clientX,ev.clientY); }} else tip.style.display='none'; }});
 document.querySelectorAll('[data-tip]').forEach(function(el){{ el.removeAttribute('title'); }});
 window.addEventListener('scroll',function(){{tip.style.display='none'}},{{passive:true}});
 var built=false, det=document.getElementById('radar');
 det.addEventListener('toggle',function(){{ if(!det.open||built) return; built=true;
  var map=L.map('map').setView([31.95,34.95],8);
  L.tileLayer('https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png',{{maxZoom:12,attribution:'© OpenStreetMap'}}).addTo(map);
  {pts}.forEach(function(p){{L.circleMarker(p,{{radius:5,color:'#111',weight:2,fillColor:'#fff',fillOpacity:1}}).addTo(map)}});
  fetch('https://api.rainviewer.com/public/weather-maps.json').then(function(r){{return r.json()}}).then(function(d){{
    var fr=d.radar.past, i=fr.length-1, playing=true;
    var layers=fr.map(function(f){{return L.tileLayer(d.host+f.path+'/256/{{z}}/{{x}}/{{y}}/2/1_0.png',{{opacity:0,maxNativeZoom:7,maxZoom:12,attribution:'RainViewer'}}).addTo(map)}});
    function draw(){{ layers.forEach(function(l,j){{l.setOpacity(j==i?0.8:0)}});
      var hm=new Date(fr[i].time*1000).toLocaleTimeString('he-IL',{{hour:'2-digit',minute:'2-digit',timeZone:'Asia/Jerusalem'}});
      document.getElementById('ftime').textContent=(i==fr.length-1?'עכשיו · ':'')+hm; }}
    draw(); setInterval(function(){{ if(playing){{ i=(i+1)%layers.length; draw(); }} }},800);
    document.getElementById('play').onclick=function(){{ playing=!playing; this.textContent=playing?'⏸ עצור':'▶ נגן'; if(!playing){{i=fr.length-1;draw();}} }};
  }});
 }});
}})();
</script>"""
    doc = ('<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8">'
           '<meta name="viewport" content="width=device-width,initial-scale=1">'
           '<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
           '<link href="https://fonts.googleapis.com/css2?family=Heebo:wght@400;600;700;800&display=swap" rel="stylesheet">'
           f'<title>חזאי AI של אביתר</title><style>{CSS}</style></head><body><main>{"".join(P)}</main>{js}</body></html>')
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc)
