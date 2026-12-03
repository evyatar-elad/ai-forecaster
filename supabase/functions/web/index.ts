// The forecaster's tiny server: the only place the Anthropic key lives (server secret).
// A person is identified by the personal link the Telegram bot gave them (#t=<token>);
// we keep only sha256(token). Actions: me, save (home / alerts), ask (chat, with quotas).
// Secrets: ANTHROPIC_API_KEY (+ SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY provided by Supabase).
import Anthropic from "npm:@anthropic-ai/sdk@1.6.0";

const ORIGIN = "https://evyatar-elad.github.io";
const MODEL = "claude-opus-5-5";
const FRIEND_PER_DAY = 3;
const OWNER_PER_DAY = 40;
const FRIEND_MONTH_USD = 15;

const cors = {
  "Access-Control-Allow-Origin": ORIGIN,
  "Access-Control-Allow-Headers": "content-type",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { ...cors, "Content-Type": "application/json" } });

const URL_ = Deno.env.get("SUPABASE_URL")!;
const KEY = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
const H = { apikey: KEY, Authorization: `Bearer ${KEY}`, "Content-Type": "application/json" };

async function rest(path: string, init: RequestInit = {}) {
  const r = await fetch(`${URL_}/rest/v1/${path}`, { ...init, headers: { ...H, ...(init.headers || {}) } });
  if (!r.ok) throw new Error(`db ${r.status}: ${await r.text()}`);
  const t = await r.text();
  return t ? JSON.parse(t) : null;
}

async function sha256(s: string) {
  const b = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return [...new Uint8Array(b)].map((x) => x.toString(16).padStart(2, "0")).join("");
}

function israelDayStart(): string {
  const now = new Date();
  const d = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Jerusalem" }).format(now); // YYYY-MM-DD
  return new Date(`${d}T00:00:00+02:00`).toISOString();
}

function monthStart(): string {
  const d = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Jerusalem" }).format(new Date());
  return new Date(`${d.slice(0, 7)}-01T00:00:00+02:00`).toISOString();
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors });
  let body: any;
  try { body = await req.json(); } catch { return json({ error: "bad request" }, 400); }
  const token = String(body.token || "");
  if (token.length < 20) return json({ error: "no_token" }, 401);
  const rows = await rest(`profiles?web_hash=eq.${await sha256(token)}&select=chat,rec,page`);
  if (!rows?.length) return json({ error: "bad_token" }, 401);
  const p = rows[0];
  const rec = p.rec || {};
  if (rec.status !== "ok") return json({ error: "not_approved" }, 403);
  const owner = !!rec.owner;

  if (body.action === "me") {
    const used = await rest(`qa_usage?chat=eq.${p.chat}&t=gte.${israelDayStart()}&select=id`);
    return json({
      name: rec.name, label: rec.label, page: owner ? "home" : (p.page ? `u${p.page}` : null),
      lat: rec.lat, lon: rec.lon, alert_mode: rec.alert_mode || "smart", owner,
      qa_left: Math.max(0, (owner ? OWNER_PER_DAY : FRIEND_PER_DAY) - (used?.length || 0)),
    });
  }

  if (body.action === "save") {
    const patch: Record<string, unknown> = {};
    if (typeof body.lat === "number" && typeof body.lon === "number"
        && body.lat > 29 && body.lat < 34 && body.lon > 34 && body.lon < 36) {
      patch.lat = Math.round(body.lat * 100) / 100;
      patch.lon = Math.round(body.lon * 100) / 100;
    }
    if (typeof body.label === "string" && body.label.trim()) patch.label = body.label.trim().slice(0, 40);
    if (body.alert_mode === "smart" || body.alert_mode === "off") patch.alert_mode = body.alert_mode;
    if (!Object.keys(patch).length) return json({ error: "nothing to save" }, 400);
    await rest("rpc/merge_profile", { method: "POST", body: JSON.stringify({ p_chat: p.chat, p_patch: patch }) });
    return json({ ok: true });
  }

  if (body.action === "ask") {
    const q = String(body.q || "").trim().slice(0, 600);
    if (!q) return json({ error: "empty" }, 400);
    const used = await rest(`qa_usage?chat=eq.${p.chat}&t=gte.${israelDayStart()}&select=id`);
    const cap = owner ? OWNER_PER_DAY : FRIEND_PER_DAY;
    if ((used?.length || 0) >= cap) return json({ answer: `הגעת למכסת השאלות להיום (${cap}).` });
    if (!owner) {
      const spent = await rest(`qa_usage?kind=eq.qa_friend&t=gte.${monthStart()}&select=usd`);
      const sum = (spent || []).reduce((a: number, r: any) => a + Number(r.usd || 0), 0);
      if (sum >= FRIEND_MONTH_USD) return json({ answer: "השאלות החופשיות נגמרו לחודש הזה 🙂" });
    }
    const placeKey = owner ? "home" : `u${p.page}`;
    const ctx = await rest(`contexts?key=in.(qa_system,digest,fc,tl:${placeKey})&select=key,body`);
    const C: Record<string, string> = {};
    for (const r of ctx || []) C[r.key] = r.body;
    if (!C.qa_system || !C[`tl:${placeKey}`]) return json({ answer: "עוד אין לי נתונים לבית שלך, נסה/י בעוד כמה דקות." });
    const hist = (rec.qa_hist || []).filter((h: any) => Date.now() / 1000 - h.t < 7200).slice(-4);
    const now = new Intl.DateTimeFormat("he-IL", { timeZone: "Asia/Jerusalem", dateStyle: "full", timeStyle: "short" }).format(new Date());
    const content = `Now: ${now}.\n\nLatest forecast (JSON):\n${C.fc || "{}"}`
      + `\n\nציר הזמן הרשמי:\n${C[`tl:${placeKey}`]}\n\nData:\n${C.digest || ""}\n\n`
      + (hist.length ? "Earlier in this chat (oldest first):\n" + hist.map((h: any) => `Q: ${h.q}\nA: ${h.a}`).join("\n") + "\n\n" : "")
      + (owner ? "" : `השואל/ת הוא/היא ${rec.name}, חבר/ה של אביתר (לא אביתר). פנה/י אליו/ה בשמו/ה. המקום בציר הזמן הוא הבית שלו/ה.\n`)
      + `ההודעה:\n${q}`;
    const client = new Anthropic({ apiKey: Deno.env.get("ANTHROPIC_API_KEY")! });
    let answer = "";
    let usd = 0;
    try {
      const r: any = await client.messages.create({
        model: MODEL, max_tokens: 4000, system: C.qa_system,
        // @ts-ignore output_config is a current API field
        output_config: { effort: "low" },
        messages: [{ role: "user", content }],
      });
      answer = (r.content || []).filter((b: any) => b.type === "text").map((b: any) => b.text).join("").trim();
      usd = Math.round(((r.usage?.input_tokens || 0) * 4 + (r.usage?.output_tokens || 0) * 20) / 1e6 * 10000) / 10000;
    } catch (e) {
      return json({ answer: "שגיאה זמנית בחיבור לחזאי, נסה/י שוב עוד כמה דקות." });
    }
    await rest("qa_usage", { method: "POST", body: JSON.stringify({ chat: p.chat, usd, kind: owner ? "qa" : "qa_friend", via: "web" }) });
    const newHist = [...hist, { t: Math.floor(Date.now() / 1000), q: q.slice(0, 500), a: answer.slice(0, 800) }].slice(-4);
    await rest("rpc/merge_profile", { method: "POST", body: JSON.stringify({ p_chat: p.chat, p_patch: { qa_hist: newHist } }) });
    return json({ answer: answer || "לא הצלחתי לנסח תשובה." });
  }
  return json({ error: "unknown action" }, 400);
});
