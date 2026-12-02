"""Static web page (GitHub Pages). Mobile first. Main screen = home (central
Tel Aviv); other places, maps and details live in expanders."""
import html
from datetime import datetime, timedelta

from . import config, render as R
from .analysis import _local

from . import timeline as T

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
main{max-width:1280px;margin:0 auto;padding:12px 16px 40px}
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
.d{display:grid;grid-template-columns:62px 28px minmax(0,1fr) 34px 38px 56px 38px;align-items:center;gap:6px;padding:9px 0;border-bottom:1px solid var(--line);font-size:.92rem;cursor:pointer}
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
.layout .col>.card:first-child{margin-top:0}
.more{display:grid;grid-template-columns:1fr;gap:0}
.ahead{margin-top:2px}
@media (min-width:1000px){.layout{display:grid;grid-template-columns:1.1fr 1fr 1fr;gap:14px;align-items:start}
 .layout .col>.card{margin:0 0 14px}.more{grid-template-columns:1fr 1fr;column-gap:14px}.more #radar{grid-column:1/-1}}
@media (max-width:999px){.layout{display:flex;flex-direction:column}.layout .col{display:contents}
 .layout .card{margin:12px 0 0}.o1{order:1}.o2{order:2}.o3{order:3}.o4{order:4}.o5{order:5}.o6{order:6}.o7{order:7}}
.tempbig{display:flex;align-items:center;gap:12px;margin:6px 0 2px}
.tempbig .deg{font-size:3.6rem;font-weight:800;line-height:1;letter-spacing:-1px}
.tempbig .ic{font-size:2.8rem;line-height:1}
.tempbig .fl{font-size:.92rem;color:var(--mute);line-height:1.4}
.say{font-size:1.2rem;font-weight:700;line-height:1.4;margin:10px 0 2px}
.barsw{position:relative}
.guide{position:absolute;inset-inline:0;border-top:1px dashed var(--line);pointer-events:none}
.guide span{position:absolute;inset-inline-end:0;top:-9px;font-size:.65rem;color:var(--mute);background:var(--hero2);padding:0 3px}
.hrow .tp small{display:block;font-size:.7rem}
.dhead{display:grid;grid-template-columns:62px 28px minmax(0,1fr) 34px 38px 56px 38px;gap:6px;font-size:.72rem;color:var(--mute);padding-bottom:4px;border-bottom:1px solid var(--line)}
.d .lo small,.d .hi2 small{display:block;font-size:.65rem;color:var(--mute);font-weight:400}
.d .hi2{font-weight:800;font-size:1.05rem}
.mapbar input{flex:1}

.now{font-size:.85rem;color:var(--mute)}
.gauge{margin:6px 0 0;font-size:.9rem}
.next{margin:6px 0 0;font-weight:600}
.hero .chips{margin-top:12px}.hero .chip{padding:5px 10px;font-size:.88rem}.hero .chip b{font-size:1.15rem}
.hrow{display:grid;grid-template-columns:84px 28px 1fr 46px;align-items:center;gap:8px;padding:7px 10px;border-radius:10px;border-inline-start:5px solid var(--dry);background:var(--bg);margin-bottom:4px;cursor:pointer}
.hrow .t{font-variant-numeric:tabular-nums;font-weight:700;font-size:.9rem;white-space:nowrap}
.hrow .i{font-size:1.2rem;text-align:center}
.hrow .n{display:block;font-size:.8rem;color:var(--mute)}
.hrow .c{font-weight:700;color:var(--acc);white-space:nowrap}
.hrow .tp{text-align:left;font-variant-numeric:tabular-nums;color:var(--mute)}
.src{font-size:.7rem;color:var(--mute);border:1px solid var(--line);border-radius:6px;padding:0 5px;margin-inline-start:4px}
.expired{opacity:.55}
"""


# ---------- pieces ----------
def tipattr(text):
    """extra detail on mouse hover only; everything important is printed on the page."""
    return f' title="{e(text)}"' if text else ""


def now_bars(loc_radar):
    """next 2 hours only (10-minute bars)."""
    fut = loc_radar["future"]
    cells = []
    for f in fut:
        k = R.rate_key(f["rate"])
        h = 8 + R.ORDER.index(k) * 18 if k != "none" else 3
        col = RAIN_COLOR[k] if k != "none" else "var(--line)"
        tip = f"{_local(f['t']):%H:%M}: {R.RAIN[k][0]}" + (f" - {R.RAIN[k][2]}" if k != "none" else "")
        cells.append(f'<div style="height:{h}px;background:{col}"{tipattr(tip)}></div>')
    guides = "".join(f'<div class="guide" style="bottom:{8 + R.ORDER.index(k) * 18}px"><span>{R.RAIN[k][0]}</span></div>'
                     for k in ("light", "moderate", "heavy"))
    return (f'<div class="barsw"><div class="bars">{"".join(cells)}</div>{guides}</div>'
            f'<div class="bx"><span>עכשיו</span><span>{_local(fut[2]["t"]):%H:%M}</span>'
            f'<span>{_local(fut[5]["t"]):%H:%M}</span><span>{_local(fut[8]["t"]):%H:%M}</span>'
            f'<span>{_local(fut[-1]["t"]):%H:%M}</span></div>')


def legend():
    items = "".join(f'<span><i style="background:{RAIN_COLOR[k]}"></i>{R.RAIN[k][0]} - {R.RAIN[k][2]}</span>'
                    for k in R.ORDER[1:])
    return f'<div class="legend">{items}</div>'


def hour_rows(hours, now, n=12):
    out = []
    for h in [x for x in hours if x["t"] < now + timedelta(hours=n)]:
        k = h["show"]
        icon = R.RAIN[k][1] if k != "none" else R.hour_icon(
            {"p": 0, "mm": 0, "cloud": h.get("cloud")}, h["t"])
        txt = T.seg_text({"show": k, "on_off": h["on_off"], "chance": h["chance"]})
        if h["src"] == "radar":
            c = '<span class="src">📡 מכ"ם</span>'
            tip = f"{h['t']:%H}:00 - לפי המכ\"ם: {txt}"
        else:
            c = f'<span class="c">{T.chance_text(h["chance"])}</span>' if h["chance"] and h["chance"] >= 15 else ""
            tip = (f"{h['t']:%H}:00 - {txt}. הסיכוי שיירד גשם בשעה הזו: {h['chance']}%"
                   if h["chance"] is not None else txt)
        if h.get("feels") is not None:
            tip += f" · {h['temp']:.0f}°, מרגיש {h['feels']:.0f}°"
        sub = " · ".join(x for x in (c, e(h["note"]) if h.get("note") else "") if x)
        note = f'<span class="n">{sub}</span>' if sub else ""
        if h["src"] == "radar":
            lab = f'{"עכשיו" if h["t"] <= now else format(h["t"], "%H:%M")}-{h["end"]:%H:%M}'
        else:
            lab = f"{h['t']:%H}:00"
        temp = (f"{h['temp']:.0f}°" + (f"<small>מרגיש {h['feels']:.0f}°</small>" if h.get("feels") is not None
                                        and abs(h["feels"] - h["temp"]) >= 2 else "")) if h.get("temp") is not None else ""
        out.append(f'<div class="hrow" style="border-inline-start-color:{RAIN_COLOR[k]}"{tipattr(tip)}>'
                   f'<span class="t">{lab}</span><span class="i">{icon}</span><span>{e(txt)}{note}</span>'
                   f'<span class="tp">{temp}</span></div>')
    return "".join(out)


def seg_rows(segs, now):
    out = []
    for sg in segs:
        k = sg["show"]
        icon = R.RAIN[k][1]
        b = "24:00" if sg["end"].hour == 0 and sg["end"].minute == 0 else f"{sg['end']:%H:%M}"
        c = (f'<span class="c">{T.chance_text(sg["chance"])}</span>'
             if k != "none" and sg["chance"] is not None else "")
        sub = " · ".join(x for x in (c, e(" · ".join(sg["notes"]))) if x)
        note = f'<span class="n">{sub}</span>' if sub else ""
        tt = ""
        if sg.get("tmin") is not None:
            tt = f"{sg['tmin']:.0f}°" if round(sg["tmin"]) == round(sg["tmax"]) else f"{sg['tmin']:.0f}-{sg['tmax']:.0f}°"
        out.append(f'<div class="hrow" style="grid-template-columns:96px 28px 1fr 52px;border-inline-start-color:{RAIN_COLOR[k]}">'
                   f'<span class="t" dir="ltr" style="text-align:right">{sg["start"]:%H:%M}-{b}</span><span class="i">{icon}</span>'
                   f'<span>{e(T.seg_text(sg))}{note}</span><span class="tp">{tt}</span></div>')
    return "".join(out)


def ride_bar(win, label_now=None):
    if not win:
        return ""
    t0, t1 = win[0][0], win[-1][1]
    tot = (t1 - t0).total_seconds()
    cells = []
    for a, b, ok in win:
        w = (b - a).total_seconds() / tot * 100
        col = "var(--ok)" if ok else "var(--no)"
        lab = ("🚲 אפשר לרכוב " if ok else "🚌 עדיף אוטובוס ") + T.fmt_window(a, b)
        cells.append(f'<div style="width:{w:.2f}%;background:{col};opacity:.85"{tipattr(lab)}></div>')
    ticks = f'<span>{label_now or f"{t0:%H:%M}"}</span><span>{t1:%H}:00</span>'
    ok, no = T.windows_text(win)
    txt = []
    if ok:
        txt.append("🚲 לרכוב: " + ", ".join(f'<span dir="ltr">{x}</span>' for x in ok))
    if no:
        txt.append("🚌 אוטובוס: " + ", ".join(f'<span dir="ltr">{x}</span>' for x in no))
    return (f'<div class="ride">{"".join(cells)}</div><div class="rx">{ticks}</div>'
            f'<p class="mute" style="margin:4px 0 0">{"<br>".join(txt)}</p>')


def days_html(outlook_days, ai_days, now, hourly=None):
    rows_in = [dict(r) for r in (outlook_days or []) if r.get("temperature_2m_min") is not None]
    # tomorrow: use the same hourly data as the "tomorrow" card, so the numbers agree
    tmr = R.rest_of_day(hourly or [], now, 1)
    tt = [h["temp"] for h in tmr if h["temp"] is not None]
    for r in rows_in:
        if tt and r["date"] == (now + timedelta(days=1)).strftime("%Y-%m-%d"):
            r["temperature_2m_min"], r["temperature_2m_max"] = min(tt), max(tt)
    rows_in = [r for r in rows_in if r["date"] > now.strftime("%Y-%m-%d")]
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
        if dd < 1:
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
    head = ('<div class="dhead"><span></span><span></span><span></span><span>גשם</span>'
            '<span>🌙 לילה</span><span></span><span>☀️ יום</span></div>')
    return f'<div class="days">{head}{"".join(rows)}</div>'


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
    return (f'<p class="mute">כל עיגול = תוכנת חיזוי אחרת ({", ".join(names)}). ● = צופה גשם במרכז ת"א באותן 3 שעות. '
            f'הרבה עיגולים מלאים = כולם מסכימים שיירד גשם.</p><div class="mtable">{"".join(rows)}</div>')


def wear_chips(w):
    return "".join(f'<span class="chip"><b>{i}</b>{e(t)}</span>' for i, t in R.wear_items(w))


# ---------- page ----------
def scores_html(v):
    """forecast vs the IMS rain gauge (Tel Aviv coast), 3-24 hours ahead."""
    if not v or v.get("wet_hours", 0) < 5:
        n = (v or {}).get("wet_hours", 0)
        return ('<p>כל שעה נבדקת מול מד הגשם של השירות המטאורולוגי בתל אביב חוף: האם ירד גשם, '
                'והאם התחזית (3-24 שעות מראש) אמרה שיירד.</p>'
                f'<p class="mute">עוד אין מספיק שעות גשם להשוואה ({n} עד עכשיו, צריך לפחות 5). זה יתמלא בימים הגשומים הבאים.</p>')
    rows = []
    items = sorted(v["models"].items(), key=lambda kv: (kv[0] != "החזאי (Claude)", -(kv[1]["caught"] or 0)))
    for m, st in items:
        c = f"{round(st['caught'] * 100)}%" if st["caught"] is not None else "-"
        f = f"{round(st['false_alarm'] * 100)}%" if st["false_alarm"] is not None else "-"
        b = ' style="font-weight:800"' if m.startswith("החזאי") else ""
        m = {"ensemble(p>=50%)": "כל ההרצות יחד (רוב של 50%+)"}.get(m, m)
        rows.append(f'<div class="mrow"{b}><span>{e(m)}</span><span>תפס {c} משעות הגשם</span><span class="mute">שווא {f}</span></div>')
    wk = v.get("ai_week") or {}
    trend = ""
    if wk.get("this") is not None and wk.get("prev") is not None:
        d = round((wk["this"] - wk["prev"]) * 100)
        trend = (f'<p>החזאי השבוע: תפס {round(wk["this"] * 100)}% משעות הגשם, לעומת {round(wk["prev"] * 100)}% בשבוע שלפני '
                 f'({"שיפור" if d > 0 else "ירידה" if d < 0 else "בלי שינוי"} של {abs(d)}%).</p>')
    return (f'<p>מול מד הגשם בתל אביב חוף, {v["days"]} הימים האחרונים: {v["n_hours"]} שעות נבדקו, '
            f'ב-{v["wet_hours"]} מהן ירד גשם. "תפס" = כמה משעות הגשם נחזו מראש. "שווא" = כמה מהתחזיות לגשם לא התממשו.</p>'
            f'{trend}<div class="mtable">{"".join(rows)}</div>'
            '<p class="mute">החזאי מקבל את הציונים האלה בכל ניתוח, ונותן יותר משקל לתוכנות שצודקות יותר.</p>')


def build(path, an, fc, fc_meta, radar_data, now, status, outlook_days=None, ims=None, bot_user=None, verify_data=None):
    fc = fc or R.rule_forecast(an, now)
    loc = an["locations"]["home"]
    rad = loc.get("radar")
    hours = T.build(an, fc, now)
    gauge = T.gauge_text(loc.get("obs"), ((ims or {}).get("map") or {}).get("home"))   # shown in "how it works"
    P = ['<div id="stale">⚠️ הדף לא התעדכן כבר כמה שעות - ייתכן שיש תקלה בבוט.</div>']
    A, B, C, D = [], [], [], []      # desktop columns: now | hours | days ; D = expanders
    P.append('<header><h1>🌦 חזאי AI של אביתר</h1>'
             f'<span class="mute" id="age" data-gen="{int(now.timestamp())}">עודכן {now:%H:%M}</span></header>')
    if status:
        P.append(f'<div class="card" style="background:var(--warn)">{e(status)}</div>')

    ai_fresh = bool(fc_meta) and not fc.get("_rules") and now.timestamp() - fc_meta.get("t", 0) < 3 * 3600
    E = []      # full-width row under the three columns (days ahead)

    # ---- TODAY, right column: central TA now + the next 2 hours + riding today ----
    if rad and radar_data:
        wet_soon = rad["raining"] or (rad["start"] and rad["start"] - now.timestamp() < 40 * 60)
        key = R.rate_key(max(rad["rate"], 0.2)) if rad["raining"] else (
            R.rate_key(max(rad["peak"], 0.2)) if rad["start"] else "none")
        icon = R.RAIN[key][1] if key != "none" else R.hour_icon({"p": 0, "mm": 0, "cloud": hours[0].get("cloud") if hours else 0}, now)
        win_today = T.ride_windows(hours, 0, now)
        if wet_soon:
            pill = '<span class="pill no">🚌 עכשיו עדיף אוטובוס</span>'
        else:
            until = ""
            if win_today and win_today[0][2]:
                until = f" עד {T.fmt_window(win_today[0][0], win_today[0][1]).split('-')[1]}"
            pill = f'<span class="pill ok">🚲 עכשיו אפשר לרכוב{until}</span>'
        exp = rad["stop"] or rad["start"] or 0       # marked on the page when this time passes
        nc = T.next_change(hours, now, rad)
        h0 = hours[0] if hours else {}
        feels = ""
        if h0.get("feels") is not None:
            feels = f"מרגיש {h0['feels']:.0f}°"
            if h0.get("gust") and h0["gust"] >= 20:
                feels += f"<br>💨 {R.wind_word(h0['gust'])}"
        rest = R.rest_of_day(loc["outlook"], now, 0)
        temps = ""
        if rest:
            tt = [h["temp"] for h in rest if h["temp"] is not None]
            temps = f"בהמשך היום: {min(tt):.0f}-{max(tt):.0f}°" if tt else ""
        deg = f"{h0['temp']:.0f}°" if h0.get("temp") is not None else ""
        series = [radar_data["locations"]["home"]["past"][-1]] + radar_data["locations"]["home"]["future"]
        any_rain = rad["raining"] or any((f["rate"] or 0) >= 0.2 for f in series if f["t"] >= rad.get("now_t", 0))
        chart = (now_bars(radar_data["locations"]["home"]) if any_rain else "")
        ride = ""
        if win_today:
            ride = (f'<div class="dayh">🚲 מתי לרכוב היום</div>{ride_bar(win_today, "עכשיו")}'
                    '<div class="legend"><span><i style="background:var(--ok)"></i>יבש - אפשר לרכוב</span>'
                    '<span><i style="background:var(--no)"></i>גשם או סיכוי גבוה לגשם - עדיף אוטובוס</span></div>')
        A.append(f'<section class="card hero o1"><div class="place">📍 מרכז ת"א · {R.day_label(now, now)} · '
                 f'<span id="clock">{now:%H:%M}</span></div>'
                 f'<div class="tempbig"><span class="deg">{deg}</span><span class="ic">{icon}</span>'
                 f'<span class="fl">{feels}<br>{e(temps)}</span></div>'
                 f'<p class="say" data-exp="{exp}">{e(T.now_sentence(rad, now))}</p>'
                 + (f'<p class="next">⏭ {e(nc)}</p>' if nc else "")
                 + pill + chart
                 + f'<div class="chips">{wear_chips(fc.get("wear") or {})}</div>'
                 + (f'<p class="sub">💡 {e(fc["wear"]["tip"])}</p>' if ai_fresh and (fc.get("wear") or {}).get("tip") else "")
                 + ride + '</section>')

    # ---- TODAY, middle column: hour by hour + how sure ----
    rel = fc.get("reliability")
    roll = an["regions"]["dan"]["outlook"]
    relh = ""
    if rel:
        dots, word = R.REL[rel["level"]]
        relh = (f'<div class="rel" style="margin-top:12px"><span class="dots">{dots}</span>'
                f'<span><b>כמה בטוחה התחזית להיום ולמחר: {word}</b> - {e(rel["text"])}</span></div>')
    B.append('<section class="card o2"><h2>🕐 השעות הקרובות</h2>'
             + (f'<p class="lead">{e(fc["today"])}</p>' if ai_fresh and fc.get("today") else "")
             + hour_rows(hours, now, 12)
             + '<p class="mute" style="margin:6px 0 0">📡 = לפי המכ"ם. בשאר השעות: הסיכוי שיירד גשם באותה שעה.</p>'
             + relh
             + f'<details style="margin-top:8px"><summary class="mute">מה אומרות תוכנות החיזוי השונות</summary>{models_html(roll)}</details>'
             + legend() + '</section>')

    # ---- TOMORROW, left column ----
    tmr = T.segments(hours, day=1, now=now)
    if tmr:
        tday = now + timedelta(days=1)
        rows_t = R.rest_of_day(loc["outlook"], now, 1)
        tt = [h["temp"] for h in rows_t if h["temp"] is not None]
        gg = [h["gust"] for h in rows_t if h.get("gust") is not None]
        tline = (f"🌡 {min(tt):.0f}-{max(tt):.0f}°" + (f" · 💨 {R.wind_word(max(gg))}" if gg and max(gg) >= 20 else "")) if tt else ""
        win_t = T.ride_windows(hours, 1, now)
        C.append(f'<section class="card o3"><h2>📆 {R.day_label(tday, now)}</h2>'
                 + (f'<p class="lead">{e(fc["tomorrow"])}</p>' if ai_fresh and fc.get("tomorrow") else "")
                 + (f'<p class="sub" style="margin-bottom:8px">{e(tline)}</p>' if tline else "")
                 + seg_rows(tmr, now)
                 + (f'<div class="dayh">🚲 מתי לרכוב מחר</div>{ride_bar(win_t)}' if win_t else "")
                 + '</section>')

    # ---- DAYS AHEAD, full width ----
    dh = days_html(outlook_days, fc.get("days"), now, loc["outlook"])
    if dh:
        E.append(f'<section class="card o6"><h2>📅 הימים הבאים</h2>{dh}'
                 '<p class="mute" style="margin:6px 0 0">האחוז = הסיכוי ליום גשום. ככל שהיום רחוק יותר, התחזית פחות בטוחה.</p></section>')
    if bot_user:
        E.append(f'<a class="card o7" style="display:block;text-decoration:none;color:inherit" href="https://t.me/{e(bot_user)}">'
                 '💬 <b>יש שאלה?</b> לשאול את החזאי בטלגרם ←</a>')

    # ---- expanders ----
    jl = fc.get("jlm") or {}
    jh = T.build(an, fc, now, loc="givat_shaul", region="jlm", n=24)
    jp = [f'<div class="place2"><b>{e(an["locations"][k]["name"])}</b><br>{e(T.now_sentence(an["locations"][k]["radar"], now))}</div>'
          for k in ("givat_shaul", "katamon")]
    D.append('<details class="card"><summary>⛰ ירושלים</summary>' + "".join(jp)
             + (f'<p class="lead" style="margin-top:10px">{e(jl["today"])}</p>' if jl.get("today") else "")
             + seg_rows(T.segments(jh[:16]), now)
             + (f'<p class="lead" style="margin-top:10px"><b>מחר:</b> {e(jl["tomorrow"])}</p>' if jl.get("tomorrow") else "")
             + f'<p class="sub">{e(R.temps_line(an["regions"]["jlm"]["outlook"]))}</p>'
             + (f'<p class="sub">💡 {e(jl["wear_tip"])}</p>' if jl.get("wear_tip") else "") + "</details>")
    op = [f'<div class="place2"><b>{e(an["locations"][k]["name"])}</b><br>{e(T.now_sentence(an["locations"][k]["radar"], now))}</div>'
          for k in ("givatayim", "or_yehuda")]
    D.append(f'<details class="card"><summary>📍 גבעתיים ואור יהודה</summary>{"".join(op)}</details>')

    D.append("""<details class="card" id="radar"><summary>🛰 מפת גשם: שעתיים אחורה, שעתיים קדימה</summary>
<div class="mapbar"><button id="prev" type="button" aria-label="אחורה">◀</button>
<button id="play" type="button">▶ נגן</button><button id="next" type="button" aria-label="קדימה">▶</button>
<button id="nowb" type="button">עכשיו</button><input id="slider" type="range" min="0" max="0" value="0" aria-label="זמן"></div>
<div id="ftime" style="font-weight:700;margin:2px 0 6px"></div>
<div id="map"></div>
<p class="mute">עבר = תמונות מכ"ם אמיתיות. תחזית = הגשם מוזז לפי התנועה שלו (מתעדכן כל 10 דק'). כחול בהיר = חלש, כהה = חזק. הנקודות = המקומות שלך.</p></details>""")
    D.append('<details class="card"><summary>🗺 המפות שהחזאי מסתכל עליהן</summary>'
             '<h2 style="margin-top:4px">הגשם עכשיו, ובעוד חצי שעה, שעה ושעתיים</h2><img src="radar.png" alt="מכ&quot;ם ותחזית לשעתיים" loading="lazy">'
             '<h2 style="margin-top:14px">מפת מזג האוויר הגדולה (36 שעות)</h2><img src="synoptic.png" alt="מפה סינופטית" loading="lazy">'
             '<p class="mute">קווים שחורים = לחץ אוויר, קווים כחולים = אוויר קר בגובה, צבע = טמפרטורה בגובה 1.5 ק"מ. '
             'החזאי משתמש בה כדי להבין מה מביא את הגשם.</p>'
             + (f'<h2 style="margin-top:14px">ההסבר המקצועי של החזאי</h2><p>{e(fc["tech"])}</p>' if fc.get("tech") else "")
             + "</details>")
    D.append(f'<details class="card"><summary>📊 כמה צדקנו</summary>{scores_html(verify_data)}</details>')
    model_name = (fc_meta or {}).get("model") or config.AI_MODEL
    when = f"{_local(fc_meta['t']):%H:%M}" if fc_meta else "-"
    st_names = ", ".join(sorted({v["name"] for v in ((ims or {}).get("map") or {}).values()}))
    D.append(f"""<details class="card"><summary>ℹ️ איך זה עובד</summary>
<ul>
<li><b>השעתיים הקרובות - מכ"ם:</b> כל 5 דקות הבוט מוריד את תמונות המכ"ם של השעתיים האחרונות, מחשב לאן הגשם זז ובאיזו מהירות, וממשיך את התנועה קדימה. "ייפסק" נקבע רק כשגם ברדיוס של 3 ק"מ אין גשם חצי שעה.</li>
<li><b>מה קורה בפועל:</b> מדי גשם של השירות המטאורולוגי{(" (" + e(st_names) + ")") if st_names else ""}. הנתונים שלהם מגיעים באיחור של עד שעה, לכן הם משמשים בעיקר ללמידה: כל יום הבוט בודק כמה כל תוכנת חיזוי צדקה מול מה שבאמת ירד, והחזאי מקבל את הציונים.{(" אחרונה: " + e(gauge)) if gauge else ""}</li>
<li><b>הימים הקרובים - 7 תוכנות חיזוי:</b> ECMWF, ECMWF-AI, ICON, GFS, UKMO, ARPEGE, JMA, ועוד מאות הרצות שלהן עם שינויים קטנים. מהן מחושב הסיכוי לגשם.</li>
<li><b>החזאי:</b> Claude Opus 5.5 של Anthropic. 4 פעמים ביום (ועוד כשהתחזית משתנה) הוא מקבל את המספרים הגולמיים, את המפות, את המכ"ם ואת המדידות, ומחליט כמו חזאי מה צפוי בכל שעה. הוא לא מקבל תחזיות של אף אתר. הניתוח האחרון: {when} ({e(model_name)}).</li>
<li><b>מקור אחד:</b> השעתיים הקרובות תמיד לפי המכ"ם, וכל השאר לפי החזאי. הדף, הטלגרם ושעות הרכיבה נבנים מאותה רשימה.</li>
<li><b>מרכז ת"א:</b> המכ"ם מדויק לנקודה (בערך קילומטר). תוכנות החיזוי רואות את כל תל אביב והסביבה.</li>
<li><b>עדכון:</b> הדף מתעדכן בערך כל 7 דקות, ונטען מחדש לבד כל 5 דקות כשהוא פתוח.</li>
</ul></details>""")

    pts = [[v[1], v[2]] for v in config.LOCATIONS.values()]
    js = f"""
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js"></script>
<script>
(function(){{
 var age=document.getElementById('age'), gen=+age.getAttribute('data-gen');
 function hm(t){{ return new Date(t*1000).toLocaleTimeString('he-IL',{{hour:'2-digit',minute:'2-digit',timeZone:'Asia/Jerusalem'}}); }}
 function tickAge(){{ var m=Math.round((Date.now()/1000-gen)/60);
   age.textContent = m<1 ? 'עודכן עכשיו' : 'עודכן לפני '+m+' דק׳';
   if(m>180) document.getElementById('stale').style.display='block';
   var c=document.getElementById('clock'); if(c) c.textContent=hm(Date.now()/1000);
   document.querySelectorAll('[data-exp]').forEach(function(el){{ var x=+el.getAttribute('data-exp');
     if(x && Date.now()/1000>x+300 && !el.dataset.done){{ el.dataset.done=1; el.classList.add('expired');
       el.insertAdjacentHTML('afterend','<p class="mute">⏳ השעה הזו כבר עברה - הדף מתעדכן בדקות הקרובות</p>'); }} }});
 }}
 tickAge(); setInterval(tickAge, 30000);
 function reload(){{ if(!document.querySelector('details[open]:not(#radar)') && !playing) location.reload(); }}
 setInterval(reload, 5*60*1000);
 document.addEventListener('visibilitychange',function(){{ if(!document.hidden && Date.now()/1000-gen>4*60) reload(); }});
 var built=false, det=document.getElementById('radar'), playing=false;
 if(window.innerWidth>=1000) det.open=true;
 function build(){{ if(!det.open||built) return; built=true;
  var map=L.map('map').setView([31.95,34.95],8);
  L.tileLayer('https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png',{{maxZoom:12,attribution:'© OpenStreetMap'}}).addTo(map);
  {pts}.forEach(function(p){{L.circleMarker(p,{{radius:5,color:'#111',weight:2,fillColor:'#fff',fillOpacity:1}}).addTo(map)}});
  Promise.all([fetch('https://api.rainviewer.com/public/weather-maps.json').then(function(r){{return r.json()}}),
               fetch('nowcast/index.json?'+gen).then(function(r){{return r.json()}}).catch(function(){{return null}})])
  .then(function(res){{
    var d=res[0], nc=res[1], frames=[];
    d.radar.past.forEach(function(f){{ frames.push({{t:f.time, fc:false,
      layer:L.tileLayer(d.host+f.path+'/256/{{z}}/{{x}}/{{y}}/2/1_0.png',{{opacity:0,maxNativeZoom:7,maxZoom:12,attribution:'RainViewer'}}).addTo(map)}}); }});
    var last=frames.length?frames[frames.length-1].t:0, nowIdx=frames.length-1;
    if(nc) nc.frames.forEach(function(f){{ if(f.t>last) frames.push({{t:f.t, fc:true,
      layer:L.imageOverlay(f.src+'?'+gen, nc.bounds, {{opacity:0}}).addTo(map)}}); }});
    var sl=document.getElementById('slider'), i=nowIdx; sl.max=frames.length-1;
    function draw(){{ frames.forEach(function(f,j){{ f.layer.setOpacity(j==i?0.8:0); }});
      var f=frames[i], dm=Math.round((f.t-Date.now()/1000)/60), lab;
      if(i==nowIdx) lab='עכשיו (תמונת המכ"ם האחרונה, '+hm(f.t)+')';
      else if(f.fc) lab='תחזית: '+hm(f.t)+' (בעוד '+Math.max(0,dm)+' דק׳)';
      else lab='לפני '+(-dm)+' דק׳ ('+hm(f.t)+')';
      document.getElementById('ftime').textContent=lab; sl.value=i; }}
    function step(k){{ i=(i+k+frames.length)%frames.length; draw(); }}
    document.getElementById('prev').onclick=function(){{ step(-1); }};
    document.getElementById('next').onclick=function(){{ step(1); }};
    document.getElementById('nowb').onclick=function(){{ playing=false; pb.textContent='▶ נגן'; i=nowIdx; draw(); }};
    sl.oninput=function(){{ i=+sl.value; draw(); }};
    var pb=document.getElementById('play'), timer=null;
    pb.onclick=function(){{ playing=!playing; pb.textContent=playing?'⏸ עצור':'▶ נגן';
      if(playing){{ timer=setInterval(function(){{ step(1); }},700); }} else clearInterval(timer); }};
    draw();
  }});
 }}
 det.addEventListener('toggle',build); build();
}})();
</script>"""
    doc = ('<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8">'
           '<meta name="viewport" content="width=device-width,initial-scale=1">'
           '<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
           '<link href="https://fonts.googleapis.com/css2?family=Heebo:wght@400;600;700;800&display=swap" rel="stylesheet">'
           f'<title>חזאי AI של אביתר</title><style>{CSS}</style></head><body><main>{"".join(P)}'
           f'<div class="layout"><div class="col">{"".join(A)}</div><div class="col">{"".join(B)}</div>'
           f'<div class="col">{"".join(C)}</div></div><div class="ahead">{"".join(E)}</div>'
           f'<div class="more">{"".join(D)}</div></main>{js}</body></html>')
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc)
