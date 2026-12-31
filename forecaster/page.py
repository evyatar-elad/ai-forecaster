"""Static web page (GitHub Pages). Mobile first. Main screen = home (central
Tel Aviv); other places, maps and details live in expanders."""
import html
import json
import os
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
.sc{width:100%;border-collapse:collapse;font-size:.88rem}.sc th,.sc td{border-bottom:1px solid var(--line);padding:6px 4px;text-align:center;vertical-align:top}.sc th:first-child{text-align:start}
.mtable{display:flex;flex-direction:column;gap:4px;font-size:.88rem}
.mrow{display:grid;grid-template-columns:110px 1fr 60px;gap:8px;align-items:center}
.mrow .md{letter-spacing:1px;direction:ltr;text-align:right}
.place2{padding:10px 0;border-bottom:1px solid var(--line)} .place2:last-child{border-bottom:0}
#tip{position:fixed;z-index:9;max-width:260px;background:var(--ink);color:var(--bg);font-size:.85rem;padding:8px 10px;border-radius:10px;display:none;pointer-events:none}
ul{margin:6px 0;padding-inline-start:20px}
.topbar{display:flex;justify-content:flex-end;align-items:center;gap:8px;flex-wrap:wrap}
.vsw{display:inline-flex;border:1px solid var(--line);border-radius:999px;overflow:hidden;margin-inline-end:auto}
.vsw button{border:0;background:var(--card);color:var(--ink);padding:5px 12px;font:inherit;cursor:pointer}
.vsw button.on{background:var(--ink);color:var(--card);font-weight:600}
body.trip-on .layout,body.trip-on .row2,body.trip-on .more{display:none}
#tripBox .tp{border-top:1px solid var(--line);padding:8px 0}#tripBox .tp:first-of-type{border-top:0}
#tripBox .tp.side{opacity:.92}#tripBox .tp p{margin:4px 0}#tripBox details.tday>summary{font-weight:700;cursor:pointer}
.tb{border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:999px;padding:5px 12px;font:inherit;cursor:pointer}
.pri{border:0;background:var(--acc);color:#fff;border-radius:999px;padding:7px 16px;font:inherit;font-weight:700;cursor:pointer}
dialog{border:1px solid var(--line);border-radius:16px;background:var(--card);color:var(--ink);max-width:520px;width:calc(100% - 32px)}
dialog::backdrop{background:transparent}
dialog[open]{position:fixed;inset:0;margin:auto;z-index:1000;max-height:88vh;overflow:auto;box-shadow:0 0 0 100vmax rgba(0,0,0,.35),0 10px 40px rgba(0,0,0,.3)}
.dlg input,.dlg select,.dlg textarea{font:inherit;width:100%;border:1px solid var(--line);border-radius:10px;padding:8px;background:var(--bg);color:var(--ink)}
.dlg input[type=checkbox]{width:auto}
.ans{white-space:pre-wrap;background:var(--bg);border-radius:12px;padding:10px;min-height:1em}
.layout .col>.card:first-child{margin-top:0}
.more{display:grid;grid-template-columns:1fr;gap:0}
.ahead{margin-top:2px}
@media (min-width:1000px){.layout{display:grid;grid-template-columns:minmax(360px,1fr) 2fr;gap:14px;align-items:start}
 .row2{display:grid;grid-template-columns:1fr 1.5fr;gap:14px;align-items:start}.row2 .card{margin:0 0 14px}.row2 .ask{grid-column:1/-1}
 .layout .col>.card{margin:0 0 14px}.more{grid-template-columns:1fr 1fr;column-gap:14px}.more #radar{grid-column:1/-1}}
@media (max-width:999px){.layout,.row2{display:flex;flex-direction:column}.layout .col{display:contents}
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
.src-line{margin:3px 0 0;font-size:.9rem;color:var(--ink)}
.hcards{display:grid;grid-template-columns:repeat(auto-fill,minmax(122px,1fr));gap:8px}
@media (max-width:999px){.hcards{display:flex;overflow-x:auto;scroll-snap-type:x mandatory;padding-bottom:6px}.hc{flex:0 0 128px;scroll-snap-align:start}}
.hc{background:var(--bg);border-radius:12px;border-top:4px solid var(--dry);padding:8px 6px;text-align:center}
.ri{width:1.25em;height:1.25em;vertical-align:-.2em}
.hc .hh{font-size:.8rem;color:var(--mute);font-weight:600;direction:ltr}.hc .hi{font-size:1.6rem;line-height:1.3}
.hc .ht{font-weight:800;font-size:1.1rem}.hc .ht small{display:block;font-size:.7rem;color:var(--mute);font-weight:400}
.hc .hw{font-size:.85rem;margin:2px 0}.hc .n{display:block;color:var(--mute);font-size:.72rem}
.cp{display:block;border-radius:10px;padding:3px 6px;margin-top:4px;font-size:.75rem;line-height:1.3}
.cp b{font-size:.85rem}.cp .act{display:block;font-weight:600}
.cp.cp-hi{background:var(--nobg);color:var(--no)}.cp.cp-mid{background:var(--hero1);color:var(--acc)}.cp.cp-lo{background:var(--okbg);color:var(--ok)}
.row .cp,.hrow .cp{display:inline-block;margin:2px 0 0}
.dayrows{display:flex;flex-direction:column;gap:6px}
.dayrow{display:grid;grid-template-columns:62px 40px 1fr 78px;align-items:center;gap:8px;background:var(--bg);border-radius:12px;padding:8px 10px}
.dayrow .dn{font-weight:700}.dayrow .dn small{display:block;color:var(--mute);font-weight:400;font-size:.75rem}
.dayrow .di{font-size:1.6rem;text-align:center}.dayrow .dt{font-size:.92rem;line-height:1.35}
.dayrow .dp{display:inline-block;margin-inline-start:6px;color:var(--acc);font-weight:700;font-size:.82rem}
.dtemp{display:flex;flex-direction:column;align-items:flex-end;font-weight:700}.dtemp .dmin{color:var(--mute);font-weight:600}
.dtemp small{font-size:.68rem;margin-inline-start:3px;color:var(--mute);font-weight:400}
.cubes{display:grid;grid-template-columns:repeat(auto-fill,minmax(108px,1fr));gap:8px}
.cube{background:var(--bg);border-radius:14px;padding:10px 6px;text-align:center}
.cube .dn{font-weight:700}.cube .dn small{display:block;color:var(--mute);font-weight:400;font-size:.75rem}
.cube .di{font-size:1.8rem;line-height:1.4}.cube .dmax{font-size:1.35rem;font-weight:800}
.cube .dmin{color:var(--mute)}.cube small{font-size:.7rem;margin-inline-start:3px;color:var(--mute);font-weight:400}
.cube .dp{color:var(--acc);font-weight:700;font-size:.8rem;margin-top:2px}.cube .dt{font-size:.78rem;color:var(--mute);min-height:2.2em}
.far{color:var(--mute)}
.maplegend{display:flex;flex-wrap:wrap;gap:4px 12px;font-size:.78rem;color:var(--mute);margin:6px 0}
.maplegend i{display:inline-block;width:14px;height:10px;border-radius:2px;vertical-align:-1px;margin-inline-end:4px}

.now{font-size:.85rem;color:var(--mute)}
.gauge{margin:6px 0 0;font-size:.9rem}
.next{margin:6px 0 0;font-weight:600}
.wpart{font-weight:700;font-size:.85rem;color:var(--mute);align-self:center;min-width:4.5em}
.hero .chips+.chips{margin-top:6px}
.hero .chips{margin-top:12px}.hero .chip{padding:5px 10px;font-size:.88rem}.hero .chip b{font-size:1.15rem}
.hrow{display:grid;grid-template-columns:84px 28px 1fr 46px;align-items:center;gap:8px;padding:7px 10px;border-radius:10px;border-inline-start:5px solid var(--dry);background:var(--bg);margin-bottom:4px;cursor:pointer}
.hrow .t{font-variant-numeric:tabular-nums;font-weight:700;font-size:.9rem;white-space:nowrap}
.hrow .i{font-size:1.2rem;text-align:center}
.hrow .n{display:block;font-size:.8rem;color:var(--mute)}
.hrow .c{font-weight:700;color:var(--acc);white-space:nowrap}
.hrow .tp{text-align:left;font-variant-numeric:tabular-nums;color:var(--mute)}
.sh{font-size:1rem;margin:14px 0 6px}#sMap{height:220px;border-radius:12px;margin:6px 0}
.smsg{font-weight:600}.res button{display:block;width:100%;text-align:start;margin:3px 0}
.au{border:1px solid var(--line);border-radius:10px;padding:8px;margin:6px 0;font-size:.88rem}.au button{margin:4px 4px 0 0}
.logo{width:1.5em;height:1.5em;vertical-align:-.35em;margin-inline-end:.3em;border-radius:50%}
.tagline{margin:-4px 2px 12px;font-size:.95rem;color:var(--mute)}.tl1{margin:0 0 6px;font-size:.95rem}
.tl2{display:flex;flex-wrap:wrap;gap:6px}.tl2 span{font-size:.8rem;background:var(--card);border:1px solid var(--line);border-radius:999px;padding:3px 10px}
.src{font-size:.7rem;color:var(--mute);border:1px solid var(--line);border-radius:6px;padding:0 5px;margin-inline-start:4px}
.expired{opacity:.55}
"""


# ---------- pieces ----------
def tipattr(text):
    """extra detail on mouse hover only; everything important is printed on the page."""
    return f' title="{e(text)}"' if text else ""


def now_bars(loc_radar, rad):
    """from the current 10 minutes to +2 h (same steps as the headline)."""
    series = [loc_radar["past"][-1]] + list(loc_radar["future"])
    steps = [f for f in series if f["t"] >= (rad or {}).get("now_t", 0)]
    if rad and rad.get("raining") and steps and (steps[0]["rate"] or 0) < 0.2:
        steps[0] = dict(steps[0], rate=max(rad["rate"], 0.2))
    cells = []
    for f in steps:
        k = R.rate_key(f["rate"])
        h = 8 + R.ORDER.index(k) * 18 if k != "none" else 3
        col = RAIN_COLOR[k] if k != "none" else "var(--line)"
        tip = f"{_local(f['t']):%H:%M}: {R.RAIN[k][0]}" + (f" - {R.RAIN[k][2]}" if k != "none" else "")
        may = f.get("filled") and k != "none" and f is not steps[0]      # passes next to the place, may miss it
        if may:
            tip = "ייתכן " + tip.split(": ", 1)[1] + f" סביב {_local(f['t']):%H:%M}, עובר ממש ליד"
        cells.append(f'<div style="height:{h}px;background:{col}{";opacity:.4" if may else ""}"{tipattr(tip)}></div>')
    guides = "".join(f'<div class="guide" style="bottom:{8 + R.ORDER.index(k) * 18}px"><span>{R.RAIN[k][0]}</span></div>'
                     for k in ("light", "moderate", "heavy"))
    n = len(steps)
    marks = [0, n // 4, n // 2, 3 * n // 4, n - 1]
    labels = "".join(f'<span>{"עכשיו" if i == 0 else format(_local(steps[i]["t"]), "%H:%M")}</span>' for i in marks)
    return (f'<div class="dayh">📡 השעתיים הקרובות לפי המכ"ם{" (שקוף = עובר ממש ליד, לא בטוח שיגיע)" if any(f.get("filled") and (f["rate"] or 0) >= 0.2 for f in steps[1:]) else ""}</div>'
            f'<div class="barsw"><div class="bars">{"".join(cells)}</div>{guides}</div>'
            f'<div class="bx">{labels}</div>')

def next_rain_bars(hours, now):
    """when the radar window is dry: the next rain by the forecast, hour bars for ~12 h."""
    rows = [h for h in hours if h["src"] != "radar"][:12]
    if not rows or all(h["show"] == "none" for h in rows):
        return ""
    cells = []
    for h in rows:
        k = h["show"]
        hgt = 8 + R.ORDER.index(k) * 18 if k != "none" else 3
        col = RAIN_COLOR[k] if k != "none" else "var(--line)"
        op = 0.35 + 0.65 * min(1, (h["chance"] or 0) / 100) if k != "none" else 1
        tip = f"{h['t']:%H}:00: " + (T.seg_text(h) + f", {T.chance_text(h['chance'])}" if k != "none" else "כנראה יבש")
        cells.append(f'<div style="height:{hgt}px;background:{col};opacity:{op:.2f}"{tipattr(tip)}></div>')
    guides = "".join(f'<div class="guide" style="bottom:{8 + R.ORDER.index(k) * 18}px"><span>{R.RAIN[k][0]}</span></div>'
                     for k in ("light", "moderate", "heavy"))
    marks = [0, len(rows) // 2, len(rows) - 1]
    labels = "".join(f"<span>{rows[i]['t']:%H}:00</span>" for i in marks)
    return (f'<div class="dayh">🤖 הגשם הבא לפי התחזית (שקוף = סיכוי נמוך יותר)</div>'
            f'<div class="barsw"><div class="bars">{"".join(cells)}</div>{guides}</div><div class="bx">{labels}</div>')


def chance_pill(chance, rain):
    """research-backed: number + word + what it means for you."""
    if chance is None:
        return ""
    lvl = "cp-hi" if chance >= 60 else "cp-mid" if chance >= 30 else "cp-lo"
    return (f'<span class="cp {lvl}"><b>{chance}%</b> {R.chance_word(chance)}'
            f'<span class="act">{R.chance_action(chance, rain)}</span></span>')


def legend():
    items = "".join(f'<span><i style="background:{RAIN_COLOR[k]}"></i>{R.RAIN[k][0]} - {R.RAIN[k][2]}</span>'
                    for k in R.ORDER[1:])
    return f'<div class="legend">{items}</div>'


def sun_peek(cloud, t):
    """how much sun to draw behind a rain cloud: 0 none, 1 a little, 2 clear breaks.
    From the models' cloud cover, daytime only (idea from the owner's mother, 6/12)."""
    if cloud is None or t is None or not R.is_day(t + timedelta(minutes=30)):
        return 0
    return 2 if cloud < 50 else 1 if cloud < 75 else 0


def day_icon(r):
    """days ahead: the same icon set as the hours (21/12: the owner saw black emoji next to
    coloured ones) - graded rain SVG on rainy days, coloured sky emoji otherwise."""
    p = r.get("p_wet")
    mm = r.get("precipitation_sum") or 0
    if p is None:
        p = 0.7 if mm >= 1 else 0.1
    if p < 0.5:
        return R.daily_icon(r)
    key = ("heavy" if mm >= 15 or (r.get("weather_code") or 0) >= 95 else "moderate" if mm >= 5
           else "light" if mm >= 1 or p >= 0.7 else "drizzle")
    cloud = r.get("cloud_cover_mean")
    return rain_icon(key, 0 if cloud is None or cloud >= 75 else 1 if cloud >= 50 else 2)


def rain_icon(key, sun=0):
    """graded rain icon (inline SVG): the same cloud with more and longer drops as the
    rain gets stronger, so light and heavy never look alike (emoji did: 🌦️ vs 🌧️).
    sun 1/2: a small / bigger sun peeking behind the cloud (showers with sunny breaks)."""
    if key not in ("drizzle", "light", "moderate", "heavy", "violent"):
        return R.RAIN.get(key, ("", "", ""))[1]
    n, ln, cloud, w = {"drizzle": (2, 0, "#b8c2d0", 2.2), "light": (2, 4, "#a3afc0", 2.2),
                       "moderate": (3, 5, "#8a97ab", 2.4), "heavy": (4, 7, "#5f6b80", 2.6),
                       "violent": (5, 8, "#46505f", 2.8)}[key]
    xs = {2: [12, 20], 3: [10, 16, 22], 4: [8.5, 13.5, 18.5, 23.5], 5: [7, 11.5, 16, 20.5, 25]}[n]
    if ln == 0:      # drizzle: dots
        drops = "".join(f'<circle cx="{x}" cy="25" r="1.6" fill="#2a7fc8"/>' for x in xs)
    else:
        drops = "".join(f'<line x1="{x + 1.5}" y1="21" x2="{x - 0.5}" y2="{21 + ln}" stroke="#2a7fc8" '
                        f'stroke-width="{w}" stroke-linecap="round"/>' for x in xs)
    sunsvg = ""
    if sun:
        r = 5 if sun == 2 else 4
        rays = "".join(f'<line x1="{24 + (r + 1.5) * c:.1f}" y1="{8 + (r + 1.5) * d:.1f}" x2="{24 + (r + 3.5) * c:.1f}" '
                       f'y2="{8 + (r + 3.5) * d:.1f}" stroke="#f5a700" stroke-width="1.6" stroke-linecap="round"/>'
                       for c, d in ((1, 0), (0.7, -0.7), (0, -1), (-0.7, -0.7), (0.7, 0.7))) if sun == 2 else ""
        sunsvg = f'{rays}<circle cx="24" cy="8" r="{r}" fill="#ffc21a"/>'
    return ('<svg class="ri" viewBox="0 0 32 32" aria-hidden="true">' + sunsvg +
            f'<path d="M9 18a5 5 0 0 1 .6-9.96A7 7 0 0 1 23 9.5 4.5 4.5 0 0 1 23.5 18.5H9z" fill="{cloud}"/>'
            f'{drops}</svg>')


def hour_cards(hours, now, until):
    """today's remaining hours as cards that wrap (no scrolling on desktop)."""
    cards = []
    for h in [x for x in hours if x["t"] < until]:
        k = h["show"]
        icon = (rain_icon(k, sun_peek(h.get("cloud"), h["t"])) if k != "none"
                else R.hour_icon({"p": 0, "mm": 0, "cloud": h.get("cloud")}, h["t"]))
        if h["src"] == "radar":
            lab = f'{"עכשיו" if h["t"] <= now else format(h["t"], "%H:%M")}-{h["end"]:%H:%M}'
            src = '<span class="src">📡</span>'
        else:
            lab, src = f"{h['t']:%H}:00", '<span class="src">🤖</span>'
        txt = T.seg_text({"show": k, "on_off": h["on_off"], "chance": h["chance"], "maybe": h.get("maybe")})
        cp = chance_pill(h["chance"], k) if (k != "none" and h["chance"] is not None) else ""
        temp = f"{h['temp']:.0f}°" if h.get("temp") is not None else ""
        feels = (f'<small>מרגיש {h["feels"]:.0f}°</small>' if h.get("feels") is not None
                 and abs(h["feels"] - h["temp"]) >= 2 else "")
        note = f'<small class="n">{e(h["note"])}</small>' if h.get("note") else ""
        tip = (f"{lab}: {txt}" + (f", רוח עד {h['gust']:.0f} קמ\"ש ({R.wind_word(h['gust'])})" if h.get("gust") else ""))
        cards.append(f'<div class="hc" style="border-top-color:{RAIN_COLOR[k]}"{tipattr(tip)}>'
                     f'<div class="hh">{lab} {src}</div><div class="hi">{icon}</div>'
                     f'<div class="ht">{temp}{feels}</div><div class="hw">{e(txt)}</div>{cp}{note}</div>')
    return f'<div class="hcards">{"".join(cards)}</div>'

def seg_rows(segs, now):
    out = []
    for sg in segs:
        k = sg["show"]
        pairs = [(t, c) for t, c in sg.get("clouds", []) if c is not None]
        daylit = [(t, c) for t, c in pairs if R.is_day(t + timedelta(minutes=30))]
        use = daylit or pairs          # a long dry stretch: judge by its daylight hours, not the night
        cloud = sum(c for _, c in use) / len(use) if use else None
        mid = use[len(use) // 2][0] + timedelta(minutes=30) if use else sg["start"]
        mostly_day = len(daylit) >= max(2, len(pairs) / 2)     # one dawn hour in a night of rain: no sun
        icon = (rain_icon(k, sun_peek(cloud, mid) if mostly_day else 0) if k != "none"
                else R.hour_icon({"p": 0, "mm": 0, "cloud": cloud}, mid) if cloud is not None else rain_icon(k))
        b = "24:00" if sg["end"].hour == 0 and sg["end"].minute == 0 else f"{sg['end']:%H:%M}"
        c = chance_pill(sg["chance"], k) if k != "none" and sg["chance"] is not None else ""
        notes = ([T.SKY_WORDS[sg["sky"]]] if k == "none" and sg.get("sky") in T.SKY_WORDS else []) + sg["notes"]
        sub = " · ".join(x for x in (c, e(" · ".join(notes))) if x)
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
    """days ahead as cubes: day, icon, day / night temperature, rain chance, short text."""
    rows_in = [dict(r) for r in (outlook_days or []) if r.get("temperature_2m_min") is not None]
    tmr = R.rest_of_day(hourly or [], now, 1)      # tomorrow: same hourly data as the tomorrow card
    tt = [h["temp"] for h in tmr if h["temp"] is not None]
    for r in rows_in:
        if tt and r["date"] == (now + timedelta(days=1)).strftime("%Y-%m-%d"):
            r["temperature_2m_min"], r["temperature_2m_max"] = min(tt), max(tt)
    rows_in = [r for r in rows_in if r["date"] > now.strftime("%Y-%m-%d")]
    if not rows_in:
        return ""
    texts = {d["date"]: d["text"] for d in (ai_days or [])}
    cubes = []
    for r in rows_in:
        d = datetime.fromisoformat(r["date"]).replace(tzinfo=config.TZ)
        dd = (d.date() - now.date()).days
        name = "מחר" if dd == 1 else R.DAYS_FULL[d.weekday()]
        p = r.get("p_wet")
        rain = f' <span class="dp">💧 {round(p * 100)}%</span>' if p is not None and p >= 0.2 else ""
        mm = r.get("precipitation_sum") or 0
        gust = r.get("wind_gusts_10m_max")
        tip = (f"{name} {d.day}/{d.month}"
               + (f", כ-{mm:.0f} מ\"מ גשם" if mm >= 1 else "")
               + (f", {R.wind_word(gust)} (עד {gust:.0f} קמ\"ש)" if gust else ""))
        far = ' <span class="far" title="רחוק - עוד עשוי להשתנות">~</span>' if dd >= 4 else ""
        cubes.append(f'<div class="dayrow"{tipattr(tip)}><div class="dn">{name}{far}<small>{d.day}/{d.month}</small></div>'
                     f'<div class="di">{day_icon(r)}</div>'
                     f'<div class="dt">{e(texts.get(r["date"], ""))}{rain}</div>'
                     f'<div class="dtemp"><span class="dmax">{r["temperature_2m_max"]:.0f}°<small>יום</small></span>'
                     f'<span class="dmin">{r["temperature_2m_min"]:.0f}°<small>לילה</small></span></div></div>')
    return f'<div class="dayrows">{"".join(cubes)}</div>'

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


def wear_html(rows):
    """chips, one row per part of the day when they differ (render.wear_split)."""
    out = []
    for lab, items in rows:
        chips = "".join(f'<span class="chip"><b>{i}</b>{e(t)}</span>' for i, t in items)
        out.append(f'<div class="chips">{f"<span class=wpart>{e(lab)}</span>" if lab else ""}{chips}</div>')
    return "".join(out)


def wear_chips(w):
    return "".join(f'<span class="chip"><b>{i}</b>{e(t)}</span>' for i, t in R.wear_items(w))


# ---------- page ----------
def radars_html(r, rb_state):
    """owner-only: RainViewer (ours) vs Rainbow.ai against the IMS gauges."""
    from datetime import datetime as _dt
    rb_state = rb_state or {}
    if not r:
        why = rb_state.get("error") or "הניסוי עוד לא התחיל"
        return f'<p class="mute">אין עדיין נתונים. {e(why)}</p>'
    end = _dt.fromtimestamp(r["end"], config.TZ)
    left = max(0, (r["end"] - int(_dt.now(config.TZ).timestamp())) // 86400)
    out = [f'<p class="mute">ניסוי של חודש, עד {end:%d/%m} (עוד {left} ימים). נבדק מול מדי הגשם בתל אביב חוף ובגבעת רם, '
           f'כל 10 דקות. "צדק" = אמר גשם ובאמת ירד, "פספס" = ירד והוא לא ראה, "שווא" = אמר גשם ולא ירד. '
           f'ציון = כמה מתוך כל הפעמים שמישהו מהשניים (המכ"ם או התחנה) אמר "גשם" הם הסכימו. '
           f'פרקי 10 דקות עם גשם בתחנות עד עכשיו: {r["wet"]}.</p>']
    if rb_state.get("error"):
        out.append(f'<p class="mute">⚠️ Rainbow: {e(rb_state["error"])}</p>')
    last = rb_state.get("last")
    if last:
        from datetime import datetime as _d2
        tl = _d2.fromtimestamp(last["t"], config.TZ)
        def _v(sid):
            v = (last["pts"].get(sid) or [None])[0]
            return "אין" if v is None else ("יבש" if v < 0.1 else f"{v:.1f} מ\"מ/ש\'")
        out.append(f'<p>בדיקות של Rainbow עד עכשיו: {r["n_rainbow"]}. האחרונה ב-{tl:%H:%M}: '
                   f'תל אביב חוף {_v("178")}, גבעת רם {_v("22")}.</p>')
    if not any(c["n"] for src in r["sources"].values() for c in src.values()):
        out.append('<p class="mute">עוד אין ציונים: כל בדיקה נשפטת מול מד הגשם אחרי שהוא מדווח (באיחור של 10-40 דק\'), '
                   'והציון נספר בעיקר כשיורד גשם באחת התחנות.</p>')
    names = {"ims": "מכ\"ם השירות (ראשי)", "rv": "RainViewer (גיבוי)", "rb": "Rainbow.ai (ניסוי)"}
    rows = ['<tr><th></th><th>עכשיו</th><th>בעוד 30 דק\'</th><th>בעוד שעה</th></tr>']
    for src in [x for x in ("ims", "rv", "rb") if x in r["sources"]]:
        cells = []
        for ld in ("now", "30", "60"):
            c = r["sources"][src][ld]
            cells.append(f'<td><b>{c["csi"] if c["csi"] is not None else "-"}{"%" if c["csi"] is not None else ""}</b><br>'
                         f'<span class="mute">צדק {c["hit"]} · פספס {c["miss"]} · שווא {c["fa"]}</span></td>')
        rows.append(f'<tr><th>{names[src]}</th>{"".join(cells)}</tr>')
    out.append(f'<table class="sc">{"".join(rows)}</table>')
    st = r.get("stations") or {}
    def _c(sid, src):
        c = (st.get(sid) or {}).get(src) or {}
        return f'{c["csi"]}%' if c.get("csi") is not None else "-"
    if st:
        out.append(f'<p>לפי תחנה (עכשיו): <b>תל אביב חוף</b> - השירות {_c("178", "ims")}, RainViewer {_c("178", "rv")}, '
                   f'Rainbow {_c("178", "rb")}. <b>גבעת רם</b> - השירות {_c("22", "ims")} (הסריקה הנמוכה שלו חסומה בהרים; '
                   f'מ-20/12 נוספה סריקה גבוהה, והציון עוד כולל את הימים שלפניה), RainViewer {_c("22", "rv")}, Rainbow {_c("22", "rb")}.</p>')
    if r.get("home"):
        from datetime import datetime as _d3
        def _w(v):
            return "-" if v is None else ("יבש" if v < 0.1 else R.RAIN[R.rate_key(max(v, 0.2))][0])
        REP = {"heavy": "⛈️ כתבת: חזק", "light": "🌦️ כתבת: קצת", "dry": "☀️ כתבת: יבש"}
        hr = ['<tr><th>שעה</th><th>השירות</th><th>RainViewer</th><th>Rainbow</th><th>Rainbow +30</th><th>אתה</th></tr>']
        for x in reversed(r["home"]):
            hr.append(f'<tr><td>{_d3.fromtimestamp(x["t"], config.TZ):%H:%M}</td><td>{_w(x.get("ims"))}</td><td>{_w(x["rv"])}</td>'
                      f'<td>{_w(x["rb"][0])}</td><td>{_w(x["rb"][1])}</td><td>{REP.get(x["rep"], "")}</td></tr>')
        out.append('<h4>🏠 אצלך בבית (הבדיקות האחרונות)</h4><table class="sc">' + "".join(hr) + "</table>"
                   '<p class="mute">כשיורד אצלך משהו אחר ממה שכתוב, אפשר לכתוב לבוט "יורד גשם חזק" / "יורד קצת" / "יבש" - '
                   'זה נרשם כאן כאמת.</p>')
    d = r["disagree"]
    if d["n"]:
        out.append(f'<p>כשהשניים לא הסכימו מה קורה עכשיו ({d["n"]} פעמים): RainViewer צדק {d["rv"]}, Rainbow צדק {d["rb"]}.</p>')
    if r["wet"] < 30:
        out.append('<p class="mute">עוד מעט גשם בתחנות - מוקדם להסיק. בסוף החודש: להחליף, להשאיר, או לשלב (למשל "גשם" כשאחד מהם רואה).</p>')
    return "".join(out)


def scores_html(v, region="dan"):
    """forecast vs the IMS rain gauge (Tel Aviv coast / Jerusalem), 3-24 hours ahead."""
    gname = "בתל אביב חוף" if region == "dan" else "בירושלים"
    if region == "jlm":
        v = (v or {}).get("jlm")
    if not v or v.get("wet_hours", 0) < 5:
        n = (v or {}).get("wet_hours", 0)
        return (f'<p>כל שעה נבדקת מול מד הגשם של השירות המטאורולוגי {gname}: האם ירד גשם, '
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
        trend = (f'<p class="mute">מגמה, רק 7 הימים האחרונים: החזאי תפס {round(wk["this"] * 100)}% משעות הגשם, '
                 f'לעומת {round(wk["prev"] * 100)}% בשבוע שלפני '
                 f'({"שיפור" if d > 0 else "ירידה" if d < 0 else "בלי שינוי"}{"" if d == 0 else f" של {abs(d)} נקודות"}).</p>')
    rb = v.get("radar") or {}
    radar_txt = ""
    if rb.get("ratio"):
        radar_txt = (f'<p><b>המכ"ם:</b> בשעות הגשם מעל התחנה, המכ"ם הראה {rb["radar_mm"]} מ"מ והתחנה מדדה {rb["gauge_mm"]} מ"מ. '
                     f'כלומר בפועל יורד פי {rb["ratio"]} ממה שהמכ"ם מראה, והבוט מתקן את העוצמה בהתאם.</p>')
    elif rb.get("hours") is not None:
        radar_txt = (f'<p><b>המכ"ם:</b> הבוט משווה עכשיו את המכ"ם מעל התחנה למה שנמדד בה, כדי לתקן את העוצמה. '
                     f'עד עכשיו {rb["hours"]} שעות גשם (צריך 5).</p>')
    return (radar_txt + '<p class="mute">למה "שווא" גבוה? מד גשם אחד בודק נקודה אחת. כשיש גשם לסירוגין באזור, '
            'תוכנות החיזוי "מורחות" אותו על כל העיר, ולכן הן צודקות שיורד גשם בסביבה אבל לא תמיד בדיוק על התחנה.</p>'
            + f'<p>מול מד הגשם {gname}, {v["days"]} הימים האחרונים: {v["n_hours"]} שעות נבדקו, '
            f'ב-{v["wet_hours"]} מהן ירד גשם. "תפס" = כמה משעות הגשם נחזו מראש. "שווא" = כמה מהתחזיות לגשם לא התממשו.</p>'
            f'<p><b>ב-{v["days"]} הימים האחרונים:</b></p><div class="mtable">{"".join(rows)}</div>{trend}'
            '<p class="mute">החזאי מקבל את הציונים האלה בכל ניתוח, ונותן יותר משקל לתוכנות שצודקות יותר.</p>')


EARLY_JS = ("function fcMe(){try{var ok=localStorage.getItem('fc_token');for(var i=0;i<localStorage.length;i++)if(/^sb-.*-auth-token$/.test(localStorage.key(i)))ok=1;return ok?JSON.parse(localStorage.getItem('fc_me')||'null'):null}catch(e){return null}}"
            "var m0=fcMe();if(m0&&m0.status=='ok'){document.getElementById('hello').textContent='שלום '+(m0.name||'');"
            "if(m0.owner||m0.page){document.getElementById('notMine').hidden=true;document.getElementById('vMine').hidden=false}}")


def build(path, an, fc, fc_meta, radar_data, now, status, outlook_days=None, ims=None, bot_user=None, verify_data=None,
          key="home", places=None, rb_state=None):
    """places: [(key, label)] for the "whose page" switch (saved in the browser)."""
    fc = fc or R.rule_forecast(an, now)
    loc = an["locations"][key]
    region = config.LOCATIONS[key][3] if key in config.LOCATIONS else "dan"
    # a home page is a public file: never a name or an address in it. The signed-in owner of
    # the page sees "הבית של <name> (<address>)" filled in by the browser (showMe).
    title = ("מרכז ת\"א" if key == "home" else "ירושלים - קטמון הישנה" if key == "katamon"
             else "הבית שלי" if key.startswith("u") else config.LOCATIONS[key][0])
    view = "tlv" if key == "home" else "jlm" if key == "katamon" else "mine"
    public = key in ("home", "katamon")
    # Jerusalem homes: the forecaster's Jerusalem texts, hours, clothes, reliability and days
    fc = R.region_fc(fc, region)
    txt = fc
    rad = loc.get("radar")
    hours = T.build(an, fc, now, loc=key, region=region)
    gauge = T.gauge_text(loc.get("obs"), ((ims or {}).get("map") or {}).get("home"))   # shown in "how it works"
    P = ['<div id="stale">⚠️ הדף לא התעדכן כבר כמה שעות - ייתכן שיש תקלה בבוט.</div>']
    A, B, D = [], [], []      # first row: now | today's hours ; D = expanders
    presets = "".join(f'<option value="{config.PRESETS[k][1]},{config.PRESETS[k][2]}">'
                      f'{e(config.PRESETS[k][0].replace("בית - ", ""))}</option>' for k in config.BASE_KEYS)
    sw = "".join(f'<button type="button" data-v="{v}"{" class=on" if v == view else ""}{(" id=vMine" + ("" if key.startswith("u") else " hidden")) if v == "mine" else ""}>{l}</button>'
                 for v, l in (("tlv", "תל אביב"), ("jlm", "ירושלים"), ("mine", "🏠 הבית שלי")))
    sw += '<button type="button" data-v="trip" id="vTrip" hidden>✈️ טיול</button>'   # owner only, shown by JS
    P.append(f"""<div class="topbar"><span class="vsw">{sw}</span><span id="hello" class="mute"></span>
<button type="button" class="tb" id="chatBtn">💬 לשאול את החזאי</button>
<button type="button" class="tb" id="setBtn">⚙️ הגדרות</button></div>
<script>try{{if(localStorage.getItem('fc_mypage'))document.getElementById('vMine').hidden=false}}catch(e){{}}</script>
<div id="tripBox" hidden></div>
<dialog id="setDlg"><form method="dialog" class="dlg">
 <h2>⚙️ הגדרות</h2>
 <div id="setNo"><p>כדי שהאתר יכיר אותך ויפתח על הבית שלך:</p>
 <p><button type="button" id="gIn" class="pri">כניסה עם Google</button></p>
 <p class="mute">אפשר גם דרך הבוט בטלגרם: לשלוח לו <b>/site</b> ולפתוח את הקישור שהוא שולח.</p></div>
 <div id="setWait" hidden><p>⏳ הבקשה שלך נשלחה לאביתר. אחרי שיאשר, הבית שלך יופיע כאן.</p></div>
 <div id="setYes" hidden><div id="homeSec">
  <h3 class="sh">🏠 הבית שלך</h3>
  <p class="mute" style="margin:0 0 6px">החזאי עובד רק בגוש דן ובירושלים.</p>
  <label>כתובת: רחוב, מספר ועיר<br><input id="sAddr" maxlength="80" placeholder="למשל: הרצל 10, תל אביב"></label>
  <p><button type="button" id="sFind">🔎 למצוא במפה</button> <button type="button" id="sGeo">📍 המיקום שלי עכשיו</button></p>
  <div id="sRes"></div>
  <div id="sMap" hidden></div>
  <p id="sPin" class="mute" hidden>בדקו שהסיכה על הבית. אם לא - גררו אותה למקום הנכון. נשמר בדיוק של כקילומטר (מספיק למכ"ם, וגם לא חושף כתובת).</p></div>
  <h3 class="sh">🔔 התראות</h3>
  <p><label><input type="checkbox" id="sAlerts"> התראות גשם לבית בטלגרם</label></p>
  <p id="tgRow"><button type="button" id="sTg" class="tb">📲 לחבר את הטלגרם (תחזית בוקר והתראות)</button></p>
  <div id="wSec" hidden><h3 class="sh">📱 ווידג'ט למסך הבית</h3>
  <p class="mute" style="margin:0 0 6px">התחזית לבית שלך כקובץ נתונים, לווידג'ט או לכל אפליקציה. הקישור אישי: בלי שם, כתובת או מיקום, אבל מי שיש לו אותו יכול לקרוא את התחזית.</p>
  <p><input id="wUrl" readonly dir="ltr" style="width:100%" onclick="this.select()"> <button type="button" id="wCopy" class="tb">📋 להעתיק</button></p>
  <p class="mute"><b>אייפון:</b> להתקין את האפליקציה Scriptable, ליצור סקריפט חדש ולהדביק בו את <a href="widget.js" target="_blank">הקוד הזה</a>, להוסיף ווידג'ט של Scriptable למסך הבית, ובעריכת הווידג'ט לבחור את הסקריפט ולהדביק את הקישור שלמעלה ב-Parameter.</p>
  <p class="mute"><b>אנדרואיד:</b> להתקין מחנות Google Play אפליקציה של ווידג'ט שמציג דף אינטרנט (לחפש "web widget"), להוסיף אותו למסך הבית ולהדביק בו את הכתובת הזו:</p>
  <p><input id="wPage" readonly dir="ltr" style="width:100%" onclick="this.select()"> <button type="button" id="wCopy2" class="tb">📋 להעתיק</button> <a id="wOpen" href="#" target="_blank">לראות איך זה נראה</a></p></div>
  <p id="sMsg" class="smsg"></p>
  <button type="button" id="sSave" class="pri">לשמור</button>
  <button type="button" id="sOut" class="tb">להתנתק במכשיר הזה</button>
  <div id="adm" hidden><h3 class="sh">💬 מכסת שאלות חופשיות (רק אצלך)</h3>
  <p><label>תקרה חודשית לכל המשתמשים יחד ($) <input id="cUsd" type="number" min="0" max="500" step="1" style="width:5em"></label>
   <button type="button" id="cSave" class="tb">לשמור תקרה</button> <span id="cMsg" class="mute"></span></p>
  <p class="mute" id="cSpent"></p>
  <p class="mute">את מספר השאלות ביום קובעים לכל משתמש בנפרד, ליד השם שלו (ברירת מחדל 3).</p>
  <h3 class="sh">✈️ טיול (רק אצלך, לא נשמר בשום קובץ ציבורי)</h3>
  <p class="mute">שורה לכל עיר: תאריך או טווח, שם באנגלית ובסוגריים בעברית. אחרי "|" טיולי יום (אפשריים בכל ימי הטווח).
   לדוגמה: <span dir="ltr">12/12-15/12 Nuremberg (נירנברג) | Bamberg (במברג)</span></p>
  <textarea id="tPlan" rows="5" dir="ltr" style="width:100%"></textarea>
  <p><button type="button" id="tSave" class="tb">לשמור טיול</button> <span id="tMsg" class="mute"></span></p>
  <h3 class="sh">👥 המשתמשים (רק אצלך)</h3><div id="admList" class="mute">טוען...</div></div>
 </div>
 <p><button class="tb">סגירה</button></p></form></dialog>
<dialog id="chatDlg"><form method="dialog" class="dlg">
 <h2>💬 לשאול את החזאי</h2>
 <div id="chatNo"><p>הצ'ט פתוח למי שנכנס (⚙️ הגדרות - כניסה עם Google) ואושר.</p></div>
 <div id="chatYes" hidden>
  <textarea id="q" rows="3" placeholder="למשל: אני יוצא בעוד חצי שעה לגבעתיים, אירטב?"></textarea>
  <p><button type="button" id="ask" class="pri">לשאול</button> <span id="qLeft" class="mute"></span></p>
  <div id="ans" class="ans"></div>
 </div>
 <p><button class="tb">סגירה</button></p></form></dialog>""")
    P.append(f'<div id="notMine" class="card"{"" if public else " hidden"}>📍 תחזית כללית ל{"מרכז תל אביב" if key == "home" else "ירושלים (קטמון הישנה)"}. '
             '<span id="notMineWhy">לתחזית מדויקת לבית שלך, התראות בטלגרם ושאלות חופשיות - '
             '<a href="#" id="joinA">להרשמה</a>.</span></div>')
    P.append("<script>" + EARLY_JS + "</script>")
    P.append('<header><h1><img src="logo-64.png" alt="" class="logo">חזאי AI של אביתר</h1>'
             f'<span class="mute" id="age" data-gen="{int(now.timestamp())}">עודכן {now:%H:%M}</span></header>')
    P.append('<p class="tagline">סורק את המכ"ם בזמן אמת, מצליב 7 מודלים עולמיים ומשתפר באמצעות השוואת תוצאות האמת</p>')
    P.append('<div id="inst" class="card" hidden><span id="instTxt"></span> '
             '<button type="button" id="instGo" class="tb" hidden>📲 להתקין</button> <button type="button" id="instNo" class="tb">לא עכשיו</button></div>')
    if status:
        P.append(f'<div class="card" style="background:var(--warn)">{e(status)}</div>')

    ai_fresh = bool(fc_meta) and not fc.get("_rules") and now.timestamp() - fc_meta.get("t", 0) < 3 * 3600
    E = []      # second row: tomorrow + days ahead
    sm = T.summary(hours, rad, now, days=(an.get("days") or {}).get(region))

    # ================= TODAY (first screen) =================
    h0 = hours[0] if hours else {}
    win_today = T.ride_windows(hours, 0, now)
    wet_soon = (h0.get("show", "none") != "none" or sm.get("near")
                or (rad and rad.get("start") and rad["start"] - now.timestamp() < 40 * 60))
    gust_today = max((h.get("gust") or 0 for h in R.rest_of_day(loc["outlook"], now, 0)), default=0)
    if wet_soon:
        pill = '<span class="pill no">🚌 עכשיו עדיף אוטובוס</span>'
    elif win_today and not T.all_dry(win_today):
        # 21/12: "until" only when rain really comes later (not the end of the window at 23:00)
        until = ""
        if win_today[0][2] and len(win_today) > 1:
            until = f" עד {T.fmt_window(win_today[0][0], win_today[0][1]).split('-')[1]}"
        pill = f'<span class="pill ok">🚲 עכשיו אפשר לרכוב{until}</span>'
    else:
        pill = ""                       # a dry day: nothing to say about riding
    if gust_today >= 40:
        pill += f' <span class="pill no">💨 רוח חזקה (עד {gust_today:.0f} קמ"ש) - רכיבה לא נוחה</span>'
    rkey = h0.get("show", "none")
    icon = (rain_icon(rkey, sun_peek(h0.get("cloud"), now)) if rkey != "none"
            else R.hour_icon({"p": 0, "mm": 0, "cloud": h0.get("cloud")}, now))
    feels = ""
    if h0.get("feels") is not None:
        feels = f"מרגיש {h0['feels']:.0f}°"
        if h0.get("gust") and h0["gust"] >= 20:
            feels += f"<br>💨 {R.wind_word(h0['gust'])}"
    rest = R.rest_of_day(loc["outlook"], now, 0)
    tt = [h["temp"] for h in rest if h["temp"] is not None]
    temps = (f"בהמשך היום {min(tt):.0f}-{max(tt):.0f}°" if tt and round(min(tt)) != round(max(tt))
             else (f"בהמשך היום {tt[0]:.0f}°" if tt else ""))
    yd = loc.get("yesterday")
    vs = ""
    if yd is not None and h0.get("temp") is not None:
        d = round(h0["temp"] - yd)
        vs = ("כמו אתמול בשעה הזו" if abs(d) < 2 else
              f"{abs(d)}° {'חם' if d > 0 else 'קר'} יותר מאתמול בשעה הזו")
    deg = f"{h0['temp']:.0f}°" if h0.get("temp") is not None else ""
    if rad and radar_data and not rad.get("off"):
        series = [radar_data["locations"][key]["past"][-1]] + radar_data["locations"][key]["future"]
        radar_wet = rad["raining"] or any((f["rate"] or 0) >= 0.2 for f in series if f["t"] >= rad.get("now_t", 0))
        chart = now_bars(radar_data["locations"][key], rad) if radar_wet else next_rain_bars(hours, now)
    else:
        chart = next_rain_bars(hours, now)
    ride = ""
    if win_today and not T.all_dry(win_today):
        ride = (f'<div class="dayh">🚲 מתי לרכוב היום</div>{ride_bar(win_today, "עכשיו")}')
    _l = config.LOCATIONS.get(key)
    _ch = R.rain_chances(hours)
    lau = (R.sun_laundry(loc["outlook"], now, _l[1], _l[2], chances=_ch) if _l
           else R.sun_laundry(loc["outlook"], now, chances=_ch))
    A.append(f'<section class="card hero o1"><div class="place">📍 <span id="placeName">{e(title)}</span> · {R.day_label(now, now)} · '
             f'<span id="clock">{now:%H:%M}</span></div>'
             f'<div class="tempbig"><span class="deg">{deg}</span><span class="ic">{icon}</span>'
             f'<span class="fl">{feels}<br>{e(temps)}{("<br>" + e(vs)) if vs else ""}</span></div>'
             f'<p class="say" id="nowHead" data-exp="{sm["exp"]}">{e(sm["head"])}</p>'
             + f'<p class="src-line" id="nowRadar"{"" if sm["radar"] else " hidden"}>{e(sm["radar"])}</p>'
             + f'<p class="src-line" id="nowFc"{"" if sm["fc"] else " hidden"}>{e(sm["fc"])}</p>'
             + pill + chart
             + '<p class="src-line">👕 מה ללבוש היום</p>'
             + wear_html(R.wear_split(loc["outlook"], now.strftime("%Y-%m-%d"), now,
                                      R.wear_for_day(fc.get("wear"), hours, now), keep_whole=not fc.get("_rules"), hours=hours))
             + (f'<p class="sub">💡 {e(fc["wear"]["tip"])}</p>' if ai_fresh and (fc.get("wear") or {}).get("tip") else "")
             + (f'<p class="sub">{e(lau)}</p>' if lau else "")
             + '</section>')

    # today's remaining hours (at least the next 8), split over two columns on desktop
    end_today = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    until = max(end_today, now + timedelta(hours=8))
    rel_t = R.rel_for(fc, "today")
    relh = ""
    if rel_t:
        dots, word = R.REL[rel_t["level"]]
        relh = (f'<div class="rel"><span class="dots">{dots}</span>'
                f'<span><b>כמה בטוחה התחזית להיום: {word}</b> - {e(rel_t["text"])}</span></div>')
    B.append('<section class="card o2 today-hours"><h2>🕐 היום, שעה אחרי שעה</h2>'
             + (f'<p class="lead">{e(txt["today"])}</p>' if ai_fresh and txt.get("today") else "")
             + hour_cards(hours, now, until)
             + '<p class="mute" style="margin:8px 0">📡 = לפי המכ"ם (השעתיים הקרובות) · 🤖 = לפי החזאי. '
               'האחוז = הסיכוי שיירד גשם באותה שעה, ומה כדאי לעשות.</p>'
             + ride + relh
             + f'<details style="margin-top:8px"><summary class="mute">מה אומרות תוכנות החיזוי השונות</summary>{models_html(an["regions"][region]["outlook"])}</details>'
             + legend() + '</section>')

    # ================= TOMORROW + DAYS AHEAD (second row) =================
    tmr = T.segments(hours, day=1, now=now, sky=True)
    if tmr:
        tday = now + timedelta(days=1)
        rows_t = R.rest_of_day(loc["outlook"], now, 1)
        tt2 = [h["temp"] for h in rows_t if h["temp"] is not None]
        gg = [h["gust"] for h in rows_t if h.get("gust") is not None]
        tline = (f"🌡 {min(tt2):.0f}-{max(tt2):.0f}°" + (f" · 💨 {R.wind_word(max(gg))}" if gg and max(gg) >= 20 else "")) if tt2 else ""
        win_t = T.ride_windows(hours, 1, now)
        rel_m = R.rel_for(fc, "tomorrow")
        relm = ""
        if rel_m:
            dots, word = R.REL[rel_m["level"]]
            relm = (f'<div class="rel" style="margin-top:10px"><span class="dots">{dots}</span>'
                    f'<span><b>כמה בטוחה התחזית למחר: {word}</b> - {e(rel_m["text"])}</span></div>')
        E.append(f'<section class="card o3 tomorrow"><h2>📆 {R.day_label(tday, now)}</h2>'
                 + (f'<p class="lead">{e(txt["tomorrow"])}</p>' if ai_fresh and txt.get("tomorrow") else "")
                 + (f'<p class="sub" style="margin-bottom:8px">{e(tline)}</p>' if tline else "")
                 + seg_rows(tmr, now)
                 + (f'<div class="dayh">🚲 מתי לרכוב מחר</div>{ride_bar(win_t)}' if win_t and not T.all_dry(win_t) else "")
                 + relm + '</section>')
    od = outlook_days.get(region) if isinstance(outlook_days, dict) else (outlook_days if region == "dan" else None)
    dh = days_html(od, fc.get("days"), now, loc["outlook"])
    if dh:
        E.append(f'<section class="card o6 ahead-days"><h2>📅 הימים הבאים</h2>{dh}'
                 '<p class="mute" style="margin:6px 0 0">💧 = הסיכוי ליום גשום. ~ = יום רחוק, התחזית עוד עשויה להשתנות.</p></section>')
    if bot_user:
        E.append(f'<a class="card o7 ask" style="display:block;text-decoration:none;color:inherit" href="https://t.me/{e(bot_user)}">'
                 '💬 <b>יש שאלה?</b> לשאול את החזאי בטלגרם ←</a>')

    # ---- expanders ----
    own = key == "home"         # Jerusalem / Givatayim / Or Yehuda: only on the owner's page
    jl = fc.get("jlm") or {}
    jh = T.build(an, fc, now, loc="katamon", region="jlm", n=24)
    jp = [f'<div class="place2"><b>{e(an["locations"][k]["name"])}</b><br>{e(T.now_sentence(an["locations"][k]["radar"], now))}</div>'
          for k in ("givat_shaul", "katamon")]
    if own: D.append('<details class="card owneronly" hidden><summary>⛰ ירושלים</summary>' + "".join(jp)
             + (f'<p class="lead" style="margin-top:10px">{e(jl["today"])}</p>' if jl.get("today") else "")
             + seg_rows(T.segments(jh[:16]), now)
             + (f'<p class="lead" style="margin-top:10px"><b>מחר:</b> {e(jl["tomorrow"])}</p>' if jl.get("tomorrow") else "")
             + f'<p class="sub">{e(R.temps_line(an["regions"]["jlm"]["outlook"]))}</p>'
             + (f'<p class="sub">💡 {e((jl.get("wear") or {}).get("tip") or jl.get("wear_tip") or "")}</p>'
                if (jl.get("wear") or {}).get("tip") or jl.get("wear_tip") else "") + "</details>")
    op = [f'<div class="place2"><b>{e(an["locations"][k]["name"])}</b><br>{e(T.now_sentence(an["locations"][k]["radar"], now))}</div>'
          for k in ("givatayim", "or_yehuda")]
    if own: D.append(f'<details class="card owneronly" hidden><summary>📍 גבעתיים ואור יהודה</summary>{"".join(op)}</details>')

    D.append("""<details class="card" id="radar"><summary>🛰 מפת גשם: שעתיים אחורה, שעתיים קדימה</summary>
<div class="mapbar"><button id="prev" type="button" aria-label="אחורה">◀</button>
<button id="play" type="button">▶ נגן</button><button id="next" type="button" aria-label="קדימה">▶</button>
<button id="nowb" type="button">עכשיו</button><input id="slider" type="range" min="0" max="0" value="0" aria-label="זמן"></div>
<div id="ftime" style="font-weight:700;margin:2px 0 6px"></div>
<div class="maplegend"><span><i style="background:#cec087"></i>קלוש (כמעט לא מגיע לקרקע)</span><span><i style="background:#6cd1eb"></i>טפטוף</span><span><i style="background:#0091ca"></i>גשם קל</span><span><i style="background:#006295"></i>גשם בינוני</span><span><i style="background:#ffd200"></i>גשם חזק</span><span><i style="background:#ff8b00"></i>חזק מאוד</span><span><i style="background:#cd0d00"></i>גשם עז</span><span><i style="background:#ff6cff"></i>ברד / סופה</span></div>
<div id="map"></div>
<p class="mute">עבר = תמונות מכ"ם אמיתיות. תחזית = הגשם מוזז לפי התנועה שלו (מתעדכן כל 10 דק'). הנקודות = המקומות שלך.</p></details>""")
    D.append('<details class="card"><summary>🗺 המפות שהחזאי מסתכל עליהן</summary>'
             '<h2 style="margin-top:4px">הגשם עכשיו, ובעוד חצי שעה, שעה ושעתיים</h2><img src="radar.png" alt="מכ&quot;ם ותחזית לשעתיים" loading="lazy">'
             '<h2 style="margin-top:14px">מפת מזג האוויר הגדולה (36 שעות)</h2><img src="synoptic.png" alt="מפה סינופטית" loading="lazy">'
             '<p class="mute">קווים שחורים = לחץ אוויר, קווים כחולים = אוויר קר בגובה, צבע = טמפרטורה בגובה 1.5 ק"מ. '
             'החזאי משתמש בה כדי להבין מה מביא את הגשם.</p>'
             + (f'<h2 style="margin-top:14px">ההסבר המקצועי של החזאי</h2><p>{e(fc["tech"])}</p>' if fc.get("tech") else "")
             + "</details>")
    D.append(f'<details class="card"><summary>📊 כמה צדקנו</summary>{scores_html(verify_data, region)}</details>')
    if True:            # on every page; the browser shows it only when the owner is signed in
        D.append('<details id="radars" class="card owneronly" hidden><summary>🧪 השוואת מכ"מים (רק אצלך)</summary>'
                 f'{radars_html((verify_data or {}).get("radars"), rb_state)}</details>')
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

    # map dots: the owner's places on his page (shown only once he is signed in), the person's own home on theirs
    pts = ([[config.LOCATIONS[k][1], config.LOCATIONS[k][2]] for k in config.BASE_KEYS] if key == "home"
           else [[config.LOCATIONS[key][1], config.LOCATIONS[key][2]]] if key in config.LOCATIONS else [])
    js = f"""
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2.49.4/dist/umd/supabase.min.js"></script>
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
 var KEY={json.dumps(key)}, FN='https://ptjqqkuydysokdeyimbp.supabase.co/functions/v1/web', TOKEN=null, ME=null;
 try {{ var m=location.hash.match(/t=([A-Za-z0-9_-]{{20,}})/);
   if(m){{ localStorage.setItem('fc_token', m[1]); history.replaceState(null,'',location.pathname); }}
   TOKEN=localStorage.getItem('fc_token'); }} catch(err) {{}}
 var SB=null, JWT=null, BOT={json.dumps(bot_user or "")};
 try {{ SB=supabase.createClient('https://ptjqqkuydysokdeyimbp.supabase.co','sb_publishable_agz9-IL5OYv_B7_zYbNg1g_pxTJ4N0m'); }} catch(err) {{}}
 function api(action, extra){{ return fetch(FN,{{method:'POST',headers:{{'Content-Type':'application/json'}},
   body:JSON.stringify(Object.assign({{token:TOKEN, jwt:JWT, action:action}}, extra||{{}}))}}).then(function(r){{return r.json()}}); }}
 function url(k){{ return k=='home' ? 'index.html' : 'place-'+k+'.html'; }}
 function view(){{ try{{ return localStorage.getItem('fc_view')||''; }}catch(err){{ return ''; }} }}
 // which page to open on the main address: the saved choice, else the person's home
 // the person's own page, remembered in the browser so "my home" shows at once (owner: index)
 function myPage(){{ if(ME) return ME.status=='ok' ? (ME.owner ? 'home' : (ME.has_home && ME.page || '')) : '';
   try{{ return localStorage.getItem('fc_mypage')||''; }}catch(err){{ return ''; }} }}
 // a new home page appears only after the next build (~10 min): check it exists before leaving
 function go(t, quiet){{ if(t=='home' || t=='katamon'){{ location.href=url(t); return; }}
   fetch(url(t),{{method:'HEAD',cache:'no-store'}}).then(function(r){{ if(r.ok){{ if(quiet) location.replace(url(t)); else location.href=url(t); }}
     else if(!quiet) alert('הדף של הבית שלך עוד נבנה - הוא יהיה מוכן בעוד כ-10 דקות. בינתיים מוצגת התחזית לתל אביב.'); }})
   .catch(function(){{ if(!quiet) location.href=url(t); }}); }}
 function want(){{ var v=view(); if(v=='tlv') return 'home'; if(v=='jlm') return 'katamon'; return myPage()||null; }}
 function marks(){{ var mp=myPage(), v=view(), cur = KEY=='katamon' ? 'jlm' : KEY.charAt(0)=='u' ? 'mine'
     : (mp=='home' && v!='tlv') ? 'mine' : 'tlv';
   document.getElementById('vMine').hidden=!mp;
   if(TRIP_ON) cur='trip';
   document.querySelectorAll('.vsw button').forEach(function(b){{ b.className = b.getAttribute('data-v')==cur ? 'on' : ''; }}); }}
 marks();
 if(KEY=='home' && !/me=1/.test(location.search)){{ var w0=want(); if(w0 && w0!='home') go(w0, true); }}
 document.querySelectorAll('.vsw button').forEach(function(b){{ b.onclick=function(){{ var v=b.getAttribute('data-v');
   try{{ localStorage.setItem('fc_view', v); }}catch(err){{}}
   if(v=='trip'){{ showTrip(); return; }}
   if(TRIP_ON){{ TRIP_ON=false; document.body.classList.remove('trip-on'); $('tripBox').hidden=true; }}
   var t = v=='tlv' ? 'home' : v=='jlm' ? 'katamon' : myPage() || 'home';
   if(t!=KEY) go(t); else marks(); }}; }});
 var $=function(i){{return document.getElementById(i)}};
 var TRIP_ON=false, TRIP_MAP=null, TRIP_T=null;
 // the owner's trip: the bot keeps it in the database only; it is fetched here for the signed-in owner
 function showTrip(){{ TRIP_ON=true; document.body.classList.add('trip-on'); $('tripBox').hidden=false; marks();
   if(!$('tripBox').innerHTML) $('tripBox').innerHTML='<section class="card"><p class="mute">טוען את הטיול...</p></section>';
   api('trip').then(function(r){{ if(!r || r.error){{ $('tripBox').innerHTML='<section class="card"><p class="mute">אין טיול פעיל.</p></section>'; return; }}
     $('tripBox').innerHTML=r.html; TRIP_MAP=null; tripMap(); }});
   clearTimeout(TRIP_T); TRIP_T=setTimeout(function(){{ if(TRIP_ON) showTrip(); }}, 5*60*1000); }}
 function tripMap(){{ var el=document.getElementById('tripMap'); if(!el || typeof L=='undefined') return;
   var m=L.map(el).setView([+el.dataset.lat, +el.dataset.lon], 8); TRIP_MAP=m;
   L.tileLayer('https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png',{{maxZoom:12,attribution:'© OpenStreetMap'}}).addTo(m);
   L.circleMarker([+el.dataset.lat, +el.dataset.lon],{{radius:6,color:'#c0392b',weight:2}}).addTo(m);
   fetch('https://api.rainviewer.com/public/weather-maps.json').then(function(r){{return r.json()}}).then(function(j){{
     var f=j.radar.past[j.radar.past.length-1];
     L.tileLayer(j.host+f.path+'/256/{{z}}/{{x}}/{{y}}/2/1_1.png',{{opacity:.7,maxNativeZoom:7,maxZoom:12}}).addTo(m);
     var d=new Date(f.time*1000); el.insertAdjacentHTML('afterend','<p class="mute">תמונת מכ"ם מ-'+d.toLocaleTimeString('he-IL',{{hour:'2-digit',minute:'2-digit'}})+' (שעון ישראל)</p>'); }}).catch(function(){{}}); }}
 function openDlg(d){{ try{{ if(d.showModal){{ d.showModal(); return; }} }}catch(err){{}} d.setAttribute('open',''); }}
 document.querySelectorAll('dialog form[method=dialog] button.tb').forEach(function(b){{ b.addEventListener('click',function(ev){{ var d=b.closest('dialog'); if(d && !d.close){{ ev.preventDefault(); d.removeAttribute('open'); }} }}); }});
 var MAP=null, dotsDone=false;
 function addDots(){{ if(!MAP || dotsDone || !(KEY.charAt(0)=='u' || (KEY=='home' && ME && ME.owner))) return; dotsDone=true;
   {pts}.forEach(function(p){{L.circleMarker(p,{{radius:5,color:'#111',weight:2,fillColor:'#fff',fillOpacity:1}}).addTo(MAP)}}); }}
 var AREAS=[{{n:'גוש דן',lat:32.07,lon:34.80,km:12}},{{n:'ירושלים',lat:31.78,lon:35.20,km:9}}];
 function kmTo(a,b,c,d){{ var r=Math.PI/180, x=(d-b)*r*Math.cos((a+c)/2*r), y=(c-a)*r; return 6371*Math.sqrt(x*x+y*y); }}
 function areaOf(lat,lon){{ for(var i=0;i<AREAS.length;i++) if(kmTo(lat,lon,AREAS[i].lat,AREAS[i].lon)<=AREAS[i].km) return AREAS[i]; return null; }}
 var pin=null, smap=null, marker=null;
 function msg(t,bad){{ $('sMsg').textContent=t; $('sMsg').style.color=bad?'#c0392b':''; }}
 function setPin(lat,lon,zoom){{ $('sMap').hidden=false; $('sPin').hidden=false;
   if(!smap){{ smap=L.map('sMap'); L.tileLayer('https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png',{{maxZoom:19,attribution:'© OpenStreetMap'}}).addTo(smap);
     marker=L.marker([lat,lon],{{draggable:true}}).addTo(smap);
     marker.on('dragend',function(){{ var p=marker.getLatLng(); pinAt(p.lat,p.lng); }}); }}
   marker.setLatLng([lat,lon]); smap.setView([lat,lon],zoom||17); setTimeout(function(){{smap.invalidateSize()}},50); pinAt(lat,lon); }}
 function pinAt(lat,lon){{ var A=areaOf(lat,lon); pin=A?[lat,lon]:null;
   if(A) msg('✅ בתוך '+A.n+'. אם הסיכה במקום - לשמור.'); else msg('❌ המקום מחוץ לגוש דן ולירושלים. החזאי לא עובד שם.',true); }}
 function showMe(){{ var ok=ME && ME.status=='ok'; addDots();
   $('setNo').hidden=!!ME; $('setWait').hidden=!(ME && !ok); $('setYes').hidden=!ok; $('chatNo').hidden=ok; $('chatYes').hidden=!ok;
   if(ok) $('tgRow').hidden=!!ME.telegram;
   document.querySelectorAll('.owneronly').forEach(function(el){{ el.hidden=!(ME && ME.owner); }});
   $('vTrip').hidden=!(ME && ME.owner && ME.trip);
   if(ME && ME.owner && ME.trip && view()=='trip' && !TRIP_ON) showTrip();
   var pub=(KEY=='home' || KEY=='katamon');
   $('notMine').hidden=!pub || !!(ME && (ME.owner || (ME.status=='ok' && ME.page)));
   if(ME && !ME.owner) $('notMineWhy').textContent = ME.status!='ok' ? 'אחרי שאביתר יאשר ותגדירו בית, תקבלו תחזית מדויקת לבית שלכם.'
       : (ME.has_home ? 'הדף של הבית שלכם נבנה עכשיו ויופיע תוך כ-10 דקות.' : 'לתחזית מדויקת לבית שלכם: ⚙️ הגדרות.');
   try{{ if(ME) localStorage.setItem('fc_mypage', myPage()); }}catch(err){{}}
   if(ME && ME.page==KEY && KEY.charAt(0)=='u' && $('placeName')) $('placeName').textContent='הבית של '+(ME.name||'')+(ME.addr?' ('+ME.addr+')':'');
   marks();
   if(ME){{ $('hello').textContent='שלום '+(ME.name||''); $('sAddr').value=ME.addr||''; $('sAlerts').checked=ME.alert_mode!='off';
     $('qLeft').textContent = ME.all_used ? 'השאלות של כל המשתמשים נגמרו לחודש הזה' : 'נשארו היום '+ME.qa_left+' שאלות'; }}
   var wk=ok ? myPage() : ''; $('wSec').hidden=!wk;
   if(wk){{ var base=location.href.split('#')[0].split('?')[0];
     $('wUrl').value=new URL('api/'+wk+'.json', base).href;
     $('wPage').value=new URL('widget.html'+(wk=='home' ? '' : '?k='+wk), base).href; $('wOpen').href=$('wPage').value; }}
   if(ME && ME.owner) {{ $('adm').hidden=false; $('homeSec').hidden=true; }} }}
 function fcMe(){{try{{var ok=localStorage.getItem('fc_token');for(var i=0;i<localStorage.length;i++)if(/^sb-.*-auth-token$/.test(localStorage.key(i)))ok=1;return ok?JSON.parse(localStorage.getItem('fc_me')||'null'):null}}catch(e){{return null}}}}
 function loadMe(){{ if(!TOKEN && !JWT) return;
   api('me').then(function(me){{ if(me && !me.error){{ ME=me; try{{localStorage.setItem('fc_me', JSON.stringify(me))}}catch(err){{}} showMe();
     var asked=false; try{{asked=sessionStorage.getItem('fc_asked')}}catch(err){{}}
     if(me.status=='ok' && !me.has_home && !asked){{ try{{sessionStorage.setItem('fc_asked','1')}}catch(err){{}} msg('כתבו את הכתובת ולחצו "למצוא במפה"'); openDlg($('setDlg')); }}
     var t=want(); if(KEY=='home' && t && t!=KEY && !/me=1/.test(location.search)) fetch(url(t),{{method:'HEAD',cache:'no-store'}}).then(function(r){{ if(r.ok) location.replace(url(t)); }}); }}
   else if(me && me.error=='bad_token') {{ try{{localStorage.removeItem('fc_token'); localStorage.removeItem('fc_me')}}catch(err){{}} }} }}).catch(function(){{}}); }}
 ME=fcMe();
 // after Google sign-in, swap to our own login for this device: Google's browser session got lost
 // when the page reloaded during its refresh (6/12); ours stays until this device signs out
 if(TOKEN || !SB) loadMe();
 else SB.auth.getSession().then(function(r){{ var se=r.data && r.data.session; if(!se) return;
   JWT=se.access_token;
   api('session').then(function(x){{ if(x && x.token){{ TOKEN=x.token; try{{localStorage.setItem('fc_token', TOKEN)}}catch(err){{}} }} loadMe(); }})
     .catch(function(){{ loadMe(); }}); }});
 showMe();
 $('gIn').onclick=function(){{ if(SB) SB.auth.signInWithOAuth({{provider:'google', options:{{redirectTo: location.href.split('#')[0].split('?')[0]}}}}); }};
 function copyFrom(inp, btn){{ var u=$(inp).value; if(navigator.clipboard) navigator.clipboard.writeText(u).then(function(){{ $(btn).textContent='✅ הועתק'; }}); else {{ $(inp).select(); document.execCommand('copy'); }} }}
 $('wCopy').onclick=function(){{ copyFrom('wUrl','wCopy'); }}; $('wCopy2').onclick=function(){{ copyFrom('wPage','wCopy2'); }};
 $('sTg').onclick=function(){{ api('tglink').then(function(r){{ if(r.code) window.open('https://t.me/'+BOT+'?start=link_'+r.code,'_blank'); }}); }};
 // install as an app: Android/Chrome offers a real prompt; iPhone needs Share -> Add to Home Screen
 try{{ if('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js'); }}catch(err){{}}
 (function(){{ var standalone = matchMedia('(display-mode: standalone)').matches || navigator.standalone;
   var no=false; try{{ no = +localStorage.getItem('fc_inst_no') > Date.now(); }}catch(err){{}}
   if(standalone || no) return;
   function later(){{ $('inst').hidden=true; try{{ localStorage.setItem('fc_inst_no', Date.now()+14*864e5); }}catch(err){{}} }}
   $('instNo').onclick=later;
   var ios=/iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform=='MacIntel' && navigator.maxTouchPoints>1);
   if(ios){{ $('instTxt').innerHTML='📲 <b>להוסיף את החזאי כאפליקציה:</b> בספארי לוחצים על כפתור השיתוף (ריבוע עם חץ למעלה), ואז "הוספה למסך הבית".';
     $('inst').hidden=false; return; }}
   var ev=null;
   window.addEventListener('beforeinstallprompt', function(e){{ e.preventDefault(); ev=e;
     $('instTxt').innerHTML='📲 <b>אפשר להתקין את החזאי כאפליקציה</b> - נפתח מהמסך הראשי כמו כל אפליקציה.';
     $('instGo').hidden=false; $('inst').hidden=false; }});
   $('instGo').onclick=function(){{ if(!ev) return; ev.prompt(); ev.userChoice.then(function(){{ $('inst').hidden=true; }}); }};
   window.addEventListener('appinstalled', function(){{ $('inst').hidden=true; }}); }})();
 // live "now" lines: the page is rebuilt every few minutes, the bot's newest reading
 // is fetched every minute so the headline is never older than Telegram's
 function liveNow(){{ api('now',{{key:KEY}}).then(function(n){{ if(!n || !n.t || n.t<=+age.getAttribute('data-gen')) return;
   $('nowHead').textContent=n.head; $('nowHead').setAttribute('data-exp', n.exp||0);
   [['nowRadar',n.radar],['nowFc',n.fc]].forEach(function(x){{ $(x[0]).textContent=x[1]||''; $(x[0]).hidden=!x[1]; }});
   gen=n.t; age.setAttribute('data-gen', n.t); tickAge(); }}).catch(function(){{}}); }}
 liveNow(); setInterval(liveNow, 60000);
 if($('joinA')) $('joinA').onclick=function(ev){{ ev.preventDefault(); openDlg($('setDlg')); }};
 $('setBtn').onclick=function(){{ openDlg($('setDlg')); if(ME && ME.owner) loadAdm();
   if(ME && ME.lat!=null && !pin) setTimeout(function(){{ setPin(ME.lat,ME.lon,15); msg(''); }},50); }};
 $('chatBtn').onclick=function(){{ openDlg($('chatDlg')); if(ME) $('q').focus(); }};
 $('sFind').onclick=function(){{ var a=$('sAddr').value.trim(); if(a.length<4){{ msg('כתבו רחוב, מספר ועיר',true); return; }}
   msg('מחפש...'); $('sRes').innerHTML='';
   fetch('https://nominatim.openstreetmap.org/search?format=jsonv2&limit=5&countrycodes=il&accept-language=he&q='+encodeURIComponent(a))
   .then(function(r){{return r.json()}}).then(function(rs){{
     if(!rs.length){{ msg('לא מצאתי את הכתובת. נסו לכתוב אחרת (רחוב, מספר, עיר), או לחצו "המיקום שלי עכשיו" כשאתם בבית.',true); return; }}
     if(rs.length==1){{ setPin(+rs[0].lat,+rs[0].lon); return; }}
     msg('נמצאו כמה מקומות - לבחור את הנכון:');
     var box=document.createElement('div'); box.className='res';
     rs.forEach(function(x){{ var b=document.createElement('button'); b.type='button'; b.className='tb'; b.textContent=x.display_name;
       b.onclick=function(){{ $('sRes').innerHTML=''; setPin(+x.lat,+x.lon); }}; box.appendChild(b); }});
     $('sRes').appendChild(box); }}).catch(function(){{ msg('החיפוש נכשל, נסו שוב.',true); }}); }};
 $('sGeo').onclick=function(){{ msg('מאתר מיקום...');
   navigator.geolocation.getCurrentPosition(function(p){{ setPin(p.coords.latitude,p.coords.longitude); }},
     function(){{ msg('לא הצלחתי לקבל מיקום. אפשר לכתוב כתובת.',true); }},{{enableHighAccuracy:true}}); }};
 $('sSave').onclick=function(){{ var body={{alert_mode:$('sAlerts').checked?'smart':'off'}};
   if(!(ME && ME.owner)){{
     if(pin){{ body.lat=pin[0]; body.lon=pin[1]; body.addr=$('sAddr').value; }}
     else if(!(ME && ME.has_home)){{ msg('קודם למצוא את הבית במפה (כתובת ו"למצוא במפה").',true); return; }} }}
   msg('שומר...');
   api('save',body).then(function(r){{
     if(r.ok){{ if(pin){{ ME.has_home=true; ME.lat=pin[0]; ME.lon=pin[1]; ME.addr=body.addr; }} showMe();
       msg('✅ נשמר.'+(pin && !(ME && ME.owner)?' הדף של הבית שלך ייבנה תוך כ-10 דקות, והאתר יעבור אליו לבד.':'')); }}
     else msg(r.error=='out_of_area'?'❌ המקום מחוץ לגוש דן ולירושלים.':'שגיאה: '+(r.error||''),true); }}); }};
 $('sOut').onclick=function(){{ if(TOKEN) api('logout').catch(function(){{}}); try{{localStorage.removeItem('fc_token'); localStorage.removeItem('fc_mypage'); localStorage.removeItem('fc_me')}}catch(err){{}} if(SB) SB.auth.signOut();
   ME=null; TOKEN=null; JWT=null; showMe(); $('hello').textContent=''; }};
 var ST={{ok:'✅ מאושר',pending:'⏳ ממתין',no:'🚫 חסום'}};
 $('cSave').onclick=function(){{ $('cMsg').textContent='שומר...';
   api('admin_cfg',{{qa_per_day:3, month_usd:+$('cUsd').value}}).then(function(r){{ $('cMsg').textContent = r.ok ? '✅ נשמר (בבוט תוך כ-5 דקות)' : 'ערכים לא תקינים'; }})
   .catch(function(){{ $('cMsg').textContent='שגיאה'; }}); }};
 function loadTrip(){{ api('admin_trip_get').then(function(r){{ if(r && typeof r.plan=='string') $('tPlan').value=r.plan; }}); }}
 if($('tSave')) $('tSave').onclick=function(){{ api('admin_trip',{{plan:$('tPlan').value}}).then(function(r){{
   $('tMsg').textContent = r.ok ? '✅ נשמר. הלשונית ✈️ טיול תופיע תוך כ-10-15 דקות' : 'לא נשמר'; }}); }};
 function loadAdm(){{ loadTrip(); api('admin_list').then(function(r){{ var L_=$('admList'); L_.innerHTML='';
   if(r.cfg){{ $('cUsd').value=r.cfg.month_usd;
     $('cSpent').textContent='הוצאה החודש על שאלות של משתמשים: $'+r.spent+' מתוך $'+r.cfg.month_usd+' (השאלות שלך לא נספרות).'; }}
   if(!r.users||!r.users.length){{ L_.textContent='אין עדיין משתמשים.'; return; }}
   r.users.forEach(function(u){{ var d=document.createElement('div'); d.className='au';
     var t=document.createElement('div'); t.innerHTML='<b></b> · <span></span><br><span class="mute"></span>';
     t.children[0].textContent=u.name; t.children[1].textContent=ST[u.status]||u.status;
     t.children[3].textContent=u.email+' · '+(u.home?('🏠 '+(u.addr||'יש בית')+(u.region?' ('+(u.region=='jlm'?'ירושלים':'גוש דן')+')':'')):'בלי בית עדיין')
       +' · '+(u.telegram?'📲 טלגרם':'בלי טלגרם')+' · שאלות היום '+u.qa_today+' · החודש $'+u.usd_month;
     d.appendChild(t);
     var q=document.createElement('label'); q.className='mute'; q.textContent='שאלות ביום: ';
     var qi=document.createElement('input'); qi.type='number'; qi.min=0; qi.max=500; qi.value=u.qa_per_day; qi.style.width='4em';
     qi.onchange=function(){{ api('admin_quota',{{id:u.id,qa_per_day:+qi.value}}).then(function(x){{ q.firstChild.textContent = x.ok ? 'שאלות ביום ✅ ' : 'שאלות ביום ❌ '; }}); }};
     q.appendChild(qi); d.appendChild(q);
     d.appendChild(document.createElement('br'));
     function btn(txt,f){{ var b=document.createElement('button'); b.type='button'; b.className='tb'; b.textContent=txt; b.onclick=f; d.appendChild(b); }}
     if(u.status!='ok') btn('✅ לאשר',function(){{ api('admin_set',{{id:u.id,status:'ok'}}).then(loadAdm); }});
     if(u.status!='no') btn('🚫 לחסום',function(){{ api('admin_set',{{id:u.id,status:'no'}}).then(loadAdm); }});
     btn('📍 כתובת',function(){{ var a=prompt('כתובת של '+u.name+' (רחוב, מספר ועיר):', u.addr||''); if(!a) return;
       fetch('https://nominatim.openstreetmap.org/search?format=json&countrycodes=il&limit=1&accept-language=he&q='+encodeURIComponent(a))
       .then(function(r){{return r.json()}}).then(function(R){{ if(!R.length){{ alert('לא נמצאה כתובת כזו'); return; }}
         var lat=+R[0].lat, lon=+R[0].lon; if(!areaOf(lat,lon)){{ alert('הכתובת מחוץ לגוש דן ולירושלים'); return; }}
         if(!confirm('נמצא: '+R[0].display_name+' - לשמור?')) return;
         api('admin_home',{{id:u.id,lat:lat,lon:lon,addr:a}}).then(function(x){{ if(x.ok) loadAdm(); else alert('שגיאה'); }}); }})
       .catch(function(){{ alert('שגיאה בחיפוש הכתובת'); }}); }});
     if(u.page) btn('📄 הדף',function(){{ window.open(url(u.page),'_blank'); }});
     btn('🗑 למחוק',function(){{ if(confirm('למחוק את '+u.name+'? (אפשר להירשם מחדש)')) api('admin_del',{{id:u.id}}).then(loadAdm); }});
     L_.appendChild(d); }}); }}).catch(function(){{ $('admList').textContent='שגיאה בטעינה'; }}); }}
 $('ask').onclick=function(){{ var q=$('q').value.trim(); if(!q) return; $('ans').textContent='חושב...';
   api('ask',{{q:q}}).then(function(r){{ $('ans').textContent=r.answer||r.error||''; if(ME && ME.qa_left>0){{ME.qa_left--; showMe();}} }})
   .catch(function(){{ $('ans').textContent='שגיאה בחיבור. נסה/י שוב.'; }}); }};
 function reload(){{ if(document.querySelector('details[open]:not(#radar)') || playing) return;
   location.replace(location.pathname+'?v='+Date.now()); }}
 function check(){{ fetch('version.json?'+Date.now(),{{cache:'no-store'}}).then(function(r){{return r.json()}})
   .then(function(v){{ if(v.gen>gen) reload(); }}).catch(function(){{}}); }}
 setInterval(check, 60*1000);
 document.addEventListener('visibilitychange',function(){{ if(!document.hidden) check(); }});
 var built=false, det=document.getElementById('radar'), playing=false;
 if(window.innerWidth>=1000) det.open=true;
 function build(){{ if(!det.open||built) return; built=true;
  var map=L.map('map').setView([31.95,34.95],8);
  L.tileLayer('https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png',{{maxZoom:12,attribution:'© OpenStreetMap'}}).addTo(map);
  MAP=map; addDots();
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
           '<meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Cache-Control" content="no-cache">'
           '<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
           '<link href="https://fonts.googleapis.com/css2?family=Heebo:wght@400;600;700;800&display=swap" rel="stylesheet">'
           '<link rel="manifest" href="manifest.webmanifest"><link rel="icon" type="image/png" href="favicon-48.png">'
           '<link rel="apple-touch-icon" href="apple-touch-icon.png"><meta name="theme-color" content="#2a7fc8">'
           '<meta name="apple-mobile-web-app-capable" content="yes"><meta name="mobile-web-app-capable" content="yes">'
           '<meta name="apple-mobile-web-app-title" content="&rlm;חזאי AI">'
           f'<title>&rlm;חזאי AI של אביתר</title><style>{CSS}</style></head><body><main>{"".join(P)}'
           f'<div class="layout"><div class="col">{"".join(A)}</div><div class="col wide">{"".join(B)}</div></div>'
           f'<div class="row2">{"".join(E)}</div>'
           f'<div class="more">{"".join(D)}</div></main>{js}</body></html>')
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc)
    with open(os.path.join(os.path.dirname(path), "version.json"), "w") as f:
        json.dump({"gen": int(now.timestamp())}, f)
