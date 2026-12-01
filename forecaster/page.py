"""Static web page (GitHub Pages, docs/index.html)."""
import html
from datetime import datetime

from . import config
from .analysis import _local, rain_class
from .analysis import episodes
from .messages import CONF_HE, RAIN_HE, day_name, radar_line

e = html.escape
COLORS = {"none": "var(--dry)", "drizzle": "#a6dcff", "light": "#5fb4ff", "moderate": "#1f6fe0",
          "heavy": "#ff9f1a", "torrential": "#e0201b", "showers": "#8fc8ff"}

CSS = """
:root{--bg:#f6f7f9;--card:#fff;--ink:#1b1f24;--mute:#5d6875;--line:#e3e7ec;--dry:#eef1f4;--acc:#1f6fe0;--warn:#fff4e0;--bad:#ffe8e6}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#111418;--card:#1a1f25;--ink:#e8ecf0;--mute:#9aa6b2;--line:#2c333b;--dry:#232a31;--acc:#5fa2ff;--warn:#3a2f1a;--bad:#3d1f1d}}
:root[data-theme="dark"]{--bg:#111418;--card:#1a1f25;--ink:#e8ecf0;--mute:#9aa6b2;--line:#2c333b;--dry:#232a31;--acc:#5fa2ff;--warn:#3a2f1a;--bad:#3d1f1d}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 system-ui,-apple-system,"Segoe UI",Arial,sans-serif}
main{max-width:980px;margin:0 auto;padding:16px}
h1{font-size:1.5rem;margin:.2rem 0}
h2{font-size:1.15rem;margin:0 0 .6rem}
h3{font-size:1rem;margin:.8rem 0 .3rem}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin:12px 0}
.mute{color:var(--mute);font-size:.88rem}
.head{font-size:1.15rem;font-weight:700}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px}
.loc{border:1px solid var(--line);border-radius:10px;padding:8px 10px}
.loc.wet{background:var(--warn)}
.loc b{display:block}
.tl{display:flex;gap:1px;margin:6px 0 2px;direction:ltr}
.tl div{flex:1;height:30px;border-radius:2px;position:relative}
.tl .now{outline:2px solid var(--ink)}
.tlx{display:flex;justify-content:space-between;direction:ltr;font-size:.72rem;color:var(--mute)}
.legend span{display:inline-block;margin-inline-end:10px;font-size:.8rem}
.legend i{display:inline-block;width:12px;height:12px;border-radius:2px;vertical-align:middle;margin-inline-end:4px}
.adv{display:grid;grid-template-columns:auto 1fr;gap:2px 8px;margin-top:8px}
img{max-width:100%;height:auto;border-radius:8px}
table{border-collapse:collapse;font-size:.8rem;direction:ltr;width:100%}
td,th{border-bottom:1px solid var(--line);padding:3px 4px;text-align:center}
.scroll{overflow-x:auto}
#map{height:380px;border-radius:10px}
#stale{display:none;background:var(--bad);border:1px solid #d33;padding:8px 12px;border-radius:10px}
details summary{cursor:pointer;font-weight:600}
.periods li{margin:2px 0}
"""


def _tl_cell(h, now_iso):
    p = h["p"]
    if p < 0.2:
        key = "none"
    elif p < 0.5:
        key = "showers"
    else:
        key = rain_class(max(h["mm"] or 0, 0.2))[0]
    op = 1 if key == "none" else 0.35 + 0.65 * min(1, p)
    t = h["t"][11:16]
    tip = f"{t}: {round(p*100)}% {RAIN_HE.get(key,'')} {h['mm']} מ\"מ/ש', {h['temp']}°"
    cls = ' class="now"' if h["t"][:13] == now_iso[:13] else ""
    return f'<div{cls} title="{e(tip)}" style="background:{COLORS[key]};opacity:{op:.2f}"></div>'


def timeline(outlook, now_iso, hours=48):
    hs = outlook[:hours]
    if not hs:
        return ""
    cells = "".join(_tl_cell(h, now_iso) for h in hs)
    marks = []
    for i, h in enumerate(hs):
        if i % 6 == 0:
            marks.append(f"<span>{h['t'][11:13]}</span>")
    return f'<div class="tl">{cells}</div><div class="tlx">{"".join(marks)}</div>'


def radar_strip(loc_radar):
    cells = []
    for f in loc_radar["past"][-12:]:
        k = rain_class(f["rate"])[0]
        cells.append(f'<div title="{_local(f["t"]):%H:%M} {f["rate"]}" style="background:{COLORS[k]};opacity:.55"></div>')
    for i, f in enumerate(loc_radar["future"]):
        k = rain_class(f["rate"])[0]
        cls = ' class="now"' if i == 0 else ""
        cells.append(f'<div{cls} title="{_local(f["t"]):%H:%M} {f["rate"]}" style="background:{COLORS[k]}"></div>')
    return f'<div class="tl" style="height:18px">{"".join(cells)}</div><div class="tlx"><span>-2h</span><span>now</span><span>+2h</span></div>'


def legend():
    items = [("none", "יבש"), ("showers", "אולי מקלחות"), ("drizzle", "טפטוף"), ("light", "קל"),
             ("moderate", "גשם"), ("heavy", "חזק"), ("torrential", "עז")]
    return '<div class="legend">' + "".join(
        f'<span><i style="background:{COLORS[k]}"></i>{t}</span>' for k, t in items) + "</div>"


def models_table(outlook, hours=48):
    if not outlook:
        return ""
    names = list(outlook[0]["models"].keys())
    rows = []
    for i in range(0, min(hours, len(outlook)), 3):
        grp = outlook[i:i + 3]
        tot = {m: round(sum((g["models"].get(m) or 0) for g in grp), 1) for m in names}
        tds = "".join(f'<td style="background:{"#5fb4ff55" if v >= 0.5 else "transparent"}">{v if v else "·"}</td>'
                      for v in tot.values())
        rows.append(f"<tr><th>{grp[0]['t'][8:10]}/{grp[0]['t'][5:7]} {grp[0]['t'][11:13]}h</th>{tds}"
                    f"<td>{round(max(g['p'] for g in grp)*100)}%</td></tr>")
    head = "".join(f"<th>{n}</th>" for n in names)
    return (f'<div class="scroll"><table><tr><th>3h</th>{head}<th>P</th></tr>{"".join(rows)}</table></div>'
            f'<p class="mute">מ"מ ב-3 שעות לפי כל מודל. P = הסתברות לגשם (מודלים + אנסמבלים).</p>')


def build(path, an, fc, fc_meta, radar_data, now, status):
    now_iso = now.strftime("%Y-%m-%dT%H:00")
    parts = []
    parts.append('<div id="stale">⚠️ הדף לא התעדכן כבר זמן רב - ייתכן שיש תקלה בבוט.</div>')
    parts.append(f'<h1>🌦 החזאי האישי</h1><div class="mute">עודכן {now:%H:%M} {day_name(now)}'
                 + (f' · מכ"ם {_local(radar_data["time"]):%H:%M}' if radar_data else "")
                 + (f' · ניתוח AI {_local(fc_meta["t"]):%H:%M}' if fc_meta else "") + "</div>")
    if status:
        parts.append(f'<div class="card" style="background:var(--warn)">{e(status)}</div>')

    # radar now, per location
    if radar_data:
        locs = []
        for k, loc in an["locations"].items():
            r = loc["radar"]
            st = radar_line(r)
            if not r["raining"] and not r["start"] and r["nearest_km"] is not None and r["nearest_km"] < 80:
                st += f" · הגשם הקרוב במרחק {r['nearest_km']:.0f} ק\"מ"
            wet = " wet" if r["raining"] or r["start"] else ""
            locs.append(f'<div class="loc{wet}"><b>{e(loc["name"])}</b><span class="mute">{e(st)}</span>'
                        f'{radar_strip(radar_data["locations"][k])}</div>')
        m = radar_data["motion"]
        parts.append(f'<div class="card"><h2>📡 עכשיו ובשעתיים הקרובות (מכ"ם)</h2><div class="grid">{"".join(locs)}</div>'
                     f'<p class="mute">תנועת התאים: {m["speed_kmh"]} קמ"ש, מכיוון {m["from_deg"]}°. '
                     f'החיזוי לשעתיים = הזזת הגשם שבמכ"ם לפי התנועה שלו (pysteps).</p></div>')

    if fc:
        parts.append(f'<div class="card"><div class="head">{e(fc["headline"])}</div>'
                     f'<p>{e(fc.get("why", ""))}</p><p class="mute">ודאות {CONF_HE.get(fc["confidence"], "")}: '
                     f'{e(fc.get("confidence_text", ""))}</p></div>')
    for reg, regname in config.REGIONS.items():
        ai = next((r for r in (fc or {}).get("regions", []) if r["region"] == reg), None)
        rep = next(k for k, v in config.LOCATIONS.items() if v[3] == reg)
        adv = an["locations"][rep]["advice"] or {}
        roll = an["regions"][reg]["outlook"]
        body = [f"<h2>{e(regname)}</h2>", legend(), timeline(roll, now_iso)]
        eps = episodes(roll, 48)
        if eps:
            li = []
            for ep in eps[:8]:
                d0 = datetime.fromisoformat(ep["start"])
                endh = (int(ep["end"][11:13]) + 1) % 24
                kind = "ממטרים לסירוגין" if ep["showery"] else ep["cls"]
                strong = ", לפעמים חזק" if ep["heavy"] >= 0.15 else ""
                li.append(f"<li><b>{day_name(d0)} {ep['start'][11:16]}-{endh:02d}:00</b> {kind}{strong} "
                          f"({round(ep['p']*100)}%)</li>")
            body.append(f'<h3>מתי גשם (לפי המודלים)</h3><ul class="periods">{"".join(li)}</ul>')
        else:
            body.append("<p>☀️ בלי גשם ב-48 השעות הקרובות לפי המודלים.</p>")
        if ai:
            body.append(f"<h3>עכשיו</h3><p>{e(ai['now'])}</p><h3>היום</h3><p>{e(ai['today'])}</p>"
                        f"<h3>בלילה</h3><p>{e(ai['tonight'])}</p><h3>מחר</h3><p>{e(ai['tomorrow'])}</p>")
            lis = "".join(f"<li><b>{e(p['start'])}-{e(p['end'])}</b> {e(RAIN_HE.get(p['rain'], p['rain']))}"
                          f"{' (' + str(p['prob']) + '%)' if p['rain'] != 'none' else ''} - {e(p['text'])}</li>"
                          for p in ai["periods"])
            body.append(f'<h3>ציר זמן</h3><ul class="periods">{lis}</ul>')
            bike, walk, cloth = ai["bike"], ai["walk"], ai["clothing"]
        else:
            bike, walk, cloth = adv.get("bike", ""), adv.get("walk", ""), adv.get("clothing", "")
        body.append(f'<div class="adv"><span>🚲</span><span>{e(bike)}</span><span>☂️</span><span>{e(walk)}</span>'
                    f'<span>👕</span><span>{e(cloth)}</span></div>')
        body.append(f"<details><summary>השוואת מודלים</summary>{models_table(an['regions'][reg]['outlook'])}</details>")
        parts.append(f'<div class="card">{"".join(body)}</div>')
    if fc:
        parts.append(f'<div class="card"><h2>הימים הבאים</h2><p>{e(fc["next_days"])}</p>'
                     + (f'<details><summary>למה (הסבר מקצועי)</summary><p>{e(fc["tech"])}</p></details>'
                        if fc.get("tech") else "") + '</div>')

    parts.append('<div class="card"><h2>מפת מכ"ם חיה</h2><div id="map"></div>'
                 '<p class="mute">שכבת מכ"ם: RainViewer, תמונות של השעתיים האחרונות בלופ.</p>'
                 '<h3>החיזוי שלנו מהמכ"ם</h3><img src="radar.png" alt="מכ&quot;ם ותחזית לשעתיים"></div>')
    parts.append('<div class="card"><h2>מפה סינופטית</h2><img src="synoptic.png" alt="מפה סינופטית">'
                 '<p class="mute">מצוירת אצלנו מנתוני ECMWF: לחץ בגובה פני הים (שחור), גובה 500 hPa (כחול מקווקו), '
                 'טמפרטורה ב-850 hPa (צבע).</p></div>')
    parts.append("""<div class="card"><details><summary>איך זה עובד</summary>
<ul>
<li><b>0-2 שעות:</b> מכ"ם. כל 5-10 דקות הבוט מוריד את תמונות המכ"ם של השעתיים האחרונות, מחשב לאן ובאיזו מהירות הגשם זז, ומזיז אותו קדימה. לכל נקודה נבדק גם רדיוס של 3 ק"מ.</li>
<li><b>2-72 שעות:</b> 7 מודלים (ECMWF, ECMWF-AI, ICON, GFS, UKMO, ARPEGE, JMA) זה לצד זה, ועוד אנסמבלים (ECMWF ENS, GEFS, ICON-EPS) שמהם יוצאת הסתברות אמיתית.</li>
<li><b>פרשנות:</b> 4 פעמים ביום Claude מקבל את המספרים הגולמיים, המפות הסינופטיות שאנחנו מציירים ואת המכ"ם, ומנתח כמו חזאי: מה המצב, איזה מודל סביר, ומה זה אומר לאופניים, מטריה ובגדים. הוא לא מקבל תחזיות של אף אתר.</li>
<li><b>בהמשך:</b> השוואה של התחזיות למדידות בתחנות השירות המטאורולוגי, כדי ללמוד איזה מודל צודק באיזה מצב.</li>
</ul></details></div>""")

    gen = int(now.timestamp())
    js = f"""
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js"></script>
<script>
(function(){{
 var gen={gen}; if(Date.now()/1000-gen>3*3600) document.getElementById('stale').style.display='block';
 setTimeout(function(){{location.reload()}}, 5*60*1000);
 try {{
  var map=L.map('map').setView([31.95,34.95],8);
  L.tileLayer('https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png',{{maxZoom:12,attribution:'© OpenStreetMap'}}).addTo(map);
  var pts={[[v[1], v[2]] for v in config.LOCATIONS.values()]};
  pts.forEach(function(p){{L.circleMarker(p,{{radius:4,color:'#000'}}).addTo(map)}});
  fetch('https://api.rainviewer.com/public/weather-maps.json').then(r=>r.json()).then(function(d){{
    var frames=d.radar.past, layers=frames.map(function(f){{return L.tileLayer(d.host+f.path+'/256/{{z}}/{{x}}/{{y}}/2/1_0.png',{{opacity:0,maxNativeZoom:7,maxZoom:12,attribution:'RainViewer'}}).addTo(map)}});
    var i=0; setInterval(function(){{layers.forEach(function(l,j){{l.setOpacity(j==i?0.75:0)}}); i=(i+1)%layers.length;}},700);
  }});
 }} catch(err) {{}}
}})();
</script>"""
    doc = (f'<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8">'
           f'<meta name="viewport" content="width=device-width,initial-scale=1">'
           f'<title>החזאי האישי</title><style>{CSS}</style></head><body><main>{"".join(parts)}</main>{js}</body></html>')
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc)
