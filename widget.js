// חזאי AI של אביתר - iPhone widget for the Scriptable app (https://scriptable.app)
// Setup: Scriptable -> new script -> paste this file -> add a Scriptable widget to the home screen
// -> long press -> Edit Widget -> Script: this one, Parameter: the link from the site's settings
// (or leave it empty for central Tel Aviv). Tapping the widget opens the site.
const SITE = "https://weather.evyatar-elad.com/";
let url = (args.widgetParameter || "").trim() || SITE + "api/home.json";
if (!/^https?:/.test(url)) url = SITE + "api/" + url.replace(/\.json$/, "") + ".json";

const D = await new Request(url).loadJSON();
const W = new ListWidget();
W.backgroundColor = Color.dynamic(new Color("#f4f7fb"), new Color("#10161f"));
const FG = Color.dynamic(new Color("#16202c"), new Color("#e8eef6"));
const MUTE = Color.dynamic(new Color("#5d6b7c"), new Color("#9aa8b8"));
const BLUE = new Color("#2f7de1");
W.url = (D.source && D.source.url) || SITE;
W.setPadding(12, 14, 10, 14);
W.refreshAfterDate = new Date(Date.now() + 15 * 60 * 1000);

function txt(parent, s, size, color, bold) {
  const t = parent.addText(s);
  t.font = bold ? Font.boldSystemFont(size) : Font.systemFont(size);
  t.textColor = color || FG;
  t.rightAlignText();
  return t;
}
const ICON = { none: "☀️", drizzle: "🌦️", light: "🌦️", moderate: "🌧️", heavy: "⛈️", violent: "⛈️" };
function icon(h){ var d=new Date(h.start), hr=+h.start.slice(11,13)+0.5, c=Math.cos(2*Math.PI*((d-new Date(d.getFullYear(),0,1))/864e5+10)/365); var night=hr>=18.25-1.55*c||hr<6.05+0.55*c; if(h.rain && h.rain!='none') return ICON[h.rain]||'🌧️'; if(night) return h.cloud!=null&&h.cloud>=75 ? '☁️' : '🌙'; return h.cloud==null||h.cloud<40 ? '☀️' : h.cloud<75 ? '⛅️' : '☁️'; }
const hours = (D.hours || []).filter(h => new Date(h.end) > new Date());
const h0 = hours[0] || {};

const top = W.addStack(); top.centerAlignContent();
top.addSpacer();
const tt = top.addStack(); tt.layoutVertically();
txt(tt, D.place || "", 12, MUTE);
txt(tt, (h0.temp != null ? Math.round(h0.temp) + "°" : "") + (h0.feels != null ? "  מרגיש " + Math.round(h0.feels) + "°" : ""), 20, FG, true);
W.addSpacer(4);
txt(W, (D.now && D.now.head) || "", 13, FG, true).lineLimit = 3;

if (config.widgetFamily !== "small") {
  W.addSpacer(6);
  const row = W.addStack();
  const pick = []; const seen = new Set();
  for (const h of hours) {                       // one cell per clock hour, the next 6
    const k = h.start.slice(0, 13);
    if (seen.has(k)) continue; seen.add(k); pick.push(h);
    if (pick.length >= 6) break;
  }
  pick.reverse();                                // right to left
  pick.forEach((h, i) => {
    if (i) row.addSpacer();
    const c = row.addStack(); c.layoutVertically(); c.centerAlignContent();
    const a = c.addText(h.start.slice(11, 16)); a.font = Font.systemFont(10); a.textColor = MUTE;
    const b = c.addText(icon(h)); b.font = Font.systemFont(14);
    const d = c.addText(h.temp != null ? Math.round(h.temp) + "°" : "-"); d.font = Font.boldSystemFont(11); d.textColor = FG;
    const e = c.addText(h.chance != null ? h.chance + "%" : "מכ\"ם"); e.font = Font.systemFont(9); e.textColor = BLUE;
  });
}
W.addSpacer();
const cr = W.addStack(); cr.addSpacer();
const ct = cr.addText("חזאי AI של אביתר · " + new Date(D.updated).toTimeString().slice(0, 5));
ct.font = Font.systemFont(9); ct.textColor = MUTE;

if (config.runsInWidget) Script.setWidget(W); else await W.presentMedium();
Script.complete();
