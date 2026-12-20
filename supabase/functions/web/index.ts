// The forecaster's tiny server: the only place the Anthropic key lives (server secret).
// Who is asking: a Google sign-in (Supabase Auth JWT -> email) or a personal link from the
// Telegram bot (#t=<token>, we keep only its sha256).
// Actions: me (also signs up new Google users as "pending"), save (home / alerts),
// tglink (code to connect Telegram), ask (chat, with quotas).
// Secrets: ANTHROPIC_API_KEY (+ SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY provided by Supabase).
import Anthropic from "npm:@anthropic-ai/sdk@1.6.0";

const ORIGINS = ["https://evyatar-elad.github.io", "https://weather.evyatar-elad.com"];
const MODEL = "claude-opus-5-5";
const OWNER_PER_DAY = 40;
// quotas set by the owner in the site's admin (contexts row "cfg"); defaults below
const CFG_DEFAULT = { qa_per_day: 3, month_usd: 15 };
const ALL_USED = "השאלות החופשיות של כל המשתמשים נגמרו לחודש הזה, ויחזרו ב-1 בחודש. התחזית, ההתראות והאתר ממשיכים לעבוד כרגיל 🙂";

let cors: Record<string, string> = {};
function setCors(req: Request) {
  const o = req.headers.get("origin") || "";
  cors = {
    "Access-Control-Allow-Origin": ORIGINS.includes(o) ? o : ORIGINS[0],
    "Access-Control-Allow-Headers": "content-type",
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Vary": "Origin",
  };
}
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { ...cors, "Content-Type": "application/json" } });

// the two areas the forecaster covers (km from the centre)
const AREAS = [
  { key: "dan", name: "גוש דן", lat: 32.07, lon: 34.80, km: 12 },
  { key: "jlm", name: "ירושלים", lat: 31.78, lon: 35.20, km: 9 },
];
function km(a: number, b: number, c: number, d: number) {
  const r = Math.PI / 180, x = (d - b) * r * Math.cos((a + c) / 2 * r), y = (c - a) * r;
  return 6371 * Math.sqrt(x * x + y * y);
}
const areaOf = (lat: number, lon: number) => AREAS.find((A) => km(lat, lon, A.lat, A.lon) <= A.km) || null;

// Telegram (the bot's token, server secret): tell the owner about a sign-up right away
async function tg(chat: number | string | null, text: string, markup?: unknown) {
  const tok = Deno.env.get("TELEGRAM_BOT_TOKEN");
  if (!tok || !chat) return false;
  try {
    const r = await fetch(`https://api.telegram.org/bot${tok}/sendMessage`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ chat_id: chat, text, parse_mode: "HTML", ...(markup ? { reply_markup: markup } : {}) }),
    });
    return r.ok;
  } catch { return false; }
}
const esc = (s: string) => String(s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
async function ownerChat() {
  const rows = await rest(`profiles?rec->>owner=eq.true&select=chat`);
  return rows?.find((r: any) => r.chat)?.chat || null;
}
async function askOwner(p: any) {
  const name = p.rec?.name || "";
  const ok = await tg(await ownerChat(), `👋 ${esc(name)} · ${esc(p.email || "")} מבקש/ת להצטרף לחזאי. לאשר?`,
    { inline_keyboard: [[{ text: "✅ לאשר", callback_data: `ok:${p.id}` }, { text: "❌ לא", callback_data: `no:${p.id}` }]] });
  if (ok) await merge(p.id, { notified: true });
}

const URL_ = Deno.env.get("SUPABASE_URL")!;
const KEY = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
// new-style keys (sb_secret_...) are not JWTs: send them only as apikey
const H: Record<string, string> = KEY.startsWith("eyJ")
  ? { apikey: KEY, Authorization: `Bearer ${KEY}`, "Content-Type": "application/json" }
  : { apikey: KEY, "Content-Type": "application/json" };

async function rest(path: string, init: RequestInit = {}) {
  const r = await fetch(`${URL_}/rest/v1/${path}`, { ...init, headers: { ...H, ...(init.headers || {}) } });
  if (!r.ok) throw new Error(`db ${r.status}: ${await r.text()}`);
  const t = await r.text();
  return t ? JSON.parse(t) : null;
}
async function getCfg() {
  try {
    const r = await rest("contexts?key=eq.cfg&select=body");
    return { ...CFG_DEFAULT, ...(r?.[0]?.body ? JSON.parse(r[0].body) : {}) };
  } catch { return { ...CFG_DEFAULT }; }
}
async function monthSpent() {
  const spent = await rest(`qa_usage?kind=eq.qa_friend&t=gte.${monthStart()}&select=usd`);
  return (spent || []).reduce((a: number, r: any) => a + Number(r.usd || 0), 0);
}
const merge = (id: string, patch: Record<string, unknown>) =>
  rest("rpc/merge_profile", { method: "POST", body: JSON.stringify({ p_id: id, p_patch: patch }) });

async function sha256(s: string) {
  const b = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return [...new Uint8Array(b)].map((x) => x.toString(16).padStart(2, "0")).join("");
}
function ilDate() { return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Jerusalem" }).format(new Date()); }
const dayStart = () => new Date(`${ilDate()}T00:00:00+02:00`).toISOString();
const monthStart = () => new Date(`${ilDate().slice(0, 7)}-01T00:00:00+02:00`).toISOString();

async function who(body: any): Promise<{ p?: any; status?: number; error?: string }> {
  const sel = "select=id,chat,email,rec,page";
  const token = String(body.token || "");
  if (token.length >= 20) {                 // the device's own login first (stays until sign-out)
    const h = await sha256(token);
    const t = await rest(`web_tokens?hash=eq.${h}&select=pid`);
    const rows = t?.length ? await rest(`profiles?id=eq.${t[0].pid}&${sel}`)
                           : await rest(`profiles?web_hash=eq.${h}&${sel}`);
    if (rows?.length) return { p: rows[0] };
    if (!body.jwt) return { status: 401, error: "bad_token" };
  }
  if (body.jwt) {
    const r = await fetch(`${URL_}/auth/v1/user`, { headers: { apikey: KEY, Authorization: `Bearer ${body.jwt}` } });
    if (!r.ok) return { status: 401, error: "bad_login" };
    const u = await r.json();
    const email = String(u.email || "").toLowerCase();
    if (!email) return { status: 401, error: "bad_login" };
    let rows = await rest(`profiles?email=eq.${encodeURIComponent(email)}&${sel}`);
    if (!rows?.length) {           // first Google sign-in: a pending request for the owner
      const name = (u.user_metadata?.full_name || u.user_metadata?.name || email.split("@")[0]).split(" ")[0];
      rows = await rest(`profiles?${sel}`, {
        method: "POST", headers: { Prefer: "return=representation" },
        body: JSON.stringify({ email, rec: { status: "pending", name, via: "google", t: Math.floor(Date.now() / 1000) } }),
      });
      if (rows?.[0]) await askOwner(rows[0]);
    }
    return { p: rows[0] };
  }
  return { status: 401, error: "no_login" };
}

Deno.serve(async (req) => {
  setCors(req);
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors });
  let body: any;
  try { body = await req.json(); } catch { return json({ error: "bad request" }, 400); }
  if (body.action === "now") {             // public: the live "now" lines of one page (no personal data)
    const key = String(body.key || "");
    if (!/^(home|katamon|u[0-9a-f]{16})$/.test(key)) return json({ error: "bad key" }, 400);
    const r = await rest(`contexts?key=eq.now:${key}&select=body`);
    return json(r?.[0]?.body ? JSON.parse(r[0].body) : {});
  }
  let w;
  try { w = await who(body); } catch (e) {
    console.error("who failed", String(e));
    return json({ error: "server_error" }, 500);
  }
  if (!w.p) return json({ error: w.error }, w.status || 401);
  const p = w.p;
  const rec = p.rec || {};
  const owner = !!rec.owner;
  const page = owner ? "home" : (p.page && rec.lat != null ? `u${p.page}` : null);   // a page is built only once there is a home

  if (body.action === "session") {          // a long-lived login for this device
    const b = new Uint8Array(32); crypto.getRandomValues(b);
    const tok = btoa(String.fromCharCode(...b)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
    await rest("web_tokens", { method: "POST", body: JSON.stringify({ hash: await sha256(tok), pid: p.id }) });
    return json({ token: tok });
  }
  if (body.action === "logout") {           // this device only
    const token = String(body.token || "");
    if (token.length >= 20) await rest(`web_tokens?hash=eq.${await sha256(token)}`, { method: "DELETE" });
    return json({ ok: true });
  }
  if (body.action === "me") {
    const used = await rest(`qa_usage?pid=eq.${p.id}&t=gte.${dayStart()}&select=id`);
    const cfg = await getCfg();
    const all_used = !owner && (await monthSpent()) >= cfg.month_usd;
    let trip = false;
    if (owner) {
      const r = await rest("contexts?key=eq.trip_html&select=body");
      trip = !!r?.[0]?.body;
    }
    return json({ all_used, trip,
      status: rec.status, name: rec.name, label: rec.label, page, owner,
      has_home: owner || rec.lat != null, addr: rec.addr || "", lat: rec.lat ?? null, lon: rec.lon ?? null, telegram: !!p.chat, alert_mode: rec.alert_mode || "smart",
      qa_left: all_used ? 0 : Math.max(0, (owner ? OWNER_PER_DAY : (rec.qa_per_day ?? cfg.qa_per_day)) - (used?.length || 0)),
    });
  }
  if (rec.status !== "ok") return json({ error: "not_approved" }, 403);

  if (body.action === "save") {
    const patch: Record<string, unknown> = {};
    if (typeof body.lat === "number" && typeof body.lon === "number") {
      const A = areaOf(body.lat, body.lon);
      if (!A) return json({ error: "out_of_area" }, 400);
      patch.lat = Math.round(body.lat * 100) / 100;     // ~1 km: enough for the radar, not an address
      patch.lon = Math.round(body.lon * 100) / 100;
      patch.region = A.key;
    }
    if (typeof body.addr === "string" && body.addr.trim()) patch.addr = body.addr.trim().slice(0, 80);
    if (body.alert_mode === "smart" || body.alert_mode === "off") patch.alert_mode = body.alert_mode;
    if (!Object.keys(patch).length) return json({ error: "nothing to save" }, 400);
    await merge(p.id, patch);
    return json({ ok: true });
  }

  if (body.action === "trip") {             // the owner's trip abroad (private: never in the repo/site files)
    if (!owner) return json({ error: "not_owner" }, 403);
    const r = await rest("contexts?key=eq.trip_html&select=body,updated_at");
    return json({ html: r?.[0]?.body || "", t: r?.[0]?.updated_at || null });
  }
  if (body.action?.startsWith("admin")) {
    if (!owner) return json({ error: "not_owner" }, 403);
    if (body.action === "admin_trip_get") {
      const r = await rest("contexts?key=eq.trip_plan&select=body");
      return json({ plan: r?.[0]?.body || "" });
    }
    if (body.action === "admin_trip") {         // plan lines, read by the bot within ~10 minutes
      const plan = String(body.plan || "").slice(0, 3000);
      await rest("contexts?on_conflict=key", { method: "POST", headers: { Prefer: "resolution=merge-duplicates,return=minimal" },
        body: JSON.stringify([{ key: "trip_plan", body: plan, updated_at: new Date().toISOString() }]) });
      return json({ ok: true });
    }
    if (body.action === "admin_cfg") {
      const n = Math.round(Number(body.qa_per_day)), usd = Number(body.month_usd);
      if (!(n >= 0 && n <= 50) || !(usd >= 0 && usd <= 500)) return json({ error: "bad values" }, 400);
      await rest("contexts?on_conflict=key", { method: "POST", headers: { Prefer: "resolution=merge-duplicates,return=minimal" },
        body: JSON.stringify([{ key: "cfg", body: JSON.stringify({ qa_per_day: n, month_usd: usd }), updated_at: new Date().toISOString() }]) });
      return json({ ok: true });
    }
    if (body.action === "admin_list") {
      const rows = await rest("profiles?select=id,chat,email,rec,page&order=updated_at.desc");
      const used = await rest(`qa_usage?t=gte.${monthStart()}&select=pid,usd,t`);
      const ds = dayStart();
      const cfg = await getCfg();
      const spent = Math.round((await monthSpent()) * 100) / 100;
      return json({ cfg, spent, users: (rows || []).filter((r: any) => !r.rec?.owner).map((r: any) => ({
        id: r.id, name: r.rec?.name || "", email: r.email || "", status: r.rec?.status || "",
        addr: r.rec?.addr || r.rec?.label || "", home: r.rec?.lat != null, region: r.rec?.region || "",
        telegram: !!r.chat, page: r.page ? `u${r.page}` : null, qa_per_day: r.rec?.qa_per_day ?? cfg.qa_per_day, sun: !!r.rec?.sun,
        qa_today: (used || []).filter((u: any) => u.pid === r.id && u.t >= ds).length,
        usd_month: Math.round((used || []).filter((u: any) => u.pid === r.id).reduce((a: number, u: any) => a + Number(u.usd || 0), 0) * 100) / 100,
      })) });
    }
    const id = String(body.id || "");
    if (!/^[0-9a-f-]{36}$/.test(id)) return json({ error: "bad id" }, 400);
    const rows = await rest(`profiles?id=eq.${id}&select=id,chat,rec,page`);
    const u = rows?.[0];
    if (!u || u.rec?.owner) return json({ error: "not found" }, 404);
    if (body.action === "admin_set" && (body.status === "ok" || body.status === "no")) {
      await merge(id, { status: body.status, notified: true });
      if (body.status === "ok" && !u.page) {
        const pg = [...crypto.getRandomValues(new Uint8Array(8))].map((x) => x.toString(16).padStart(2, "0")).join("");
        await rest(`profiles?id=eq.${id}`, { method: "PATCH", headers: { Prefer: "return=minimal" }, body: JSON.stringify({ page: pg }) });
      }
      if (body.status === "ok") await tg(u.chat, `🎉 ${esc(u.rec?.name || "")}, אביתר אישר! ברוכ/ה הבא/ה לחזאי.`);
      return json({ ok: true });
    }
    if (body.action === "admin_quota") {         // this person's questions per day
      const n = Math.round(Number(body.qa_per_day));
      if (!(n >= 0 && n <= 500)) return json({ error: "bad value" }, 400);
      await merge(id, { qa_per_day: n });
      return json({ ok: true });
    }
    if (body.action === "admin_extra") {         // extra lines on this person's page (sun hours)
      await merge(id, { sun: !!body.sun });
      return json({ ok: true });
    }
    if (body.action === "admin_home") {          // the owner sets someone's home by hand
      const lat = Number(body.lat), lon = Number(body.lon);
      const a = areaOf(lat, lon);
      if (!a) return json({ error: "out_of_area" }, 400);
      await merge(id, { lat: Math.round(lat * 100) / 100, lon: Math.round(lon * 100) / 100,
                        region: a.key, addr: String(body.addr || "").slice(0, 80) });
      return json({ ok: true });
    }
    if (body.action === "admin_del") {
      await rest(`qa_usage?pid=eq.${id}`, { method: "DELETE" });
      await rest(`profiles?id=eq.${id}`, { method: "DELETE" });
      return json({ ok: true });
    }
    return json({ error: "unknown action" }, 400);
  }

  if (body.action === "tglink") {           // one-time code: t.me/<bot>?start=link_<code>
    const code = crypto.randomUUID().replace(/-/g, "").slice(0, 16);
    await merge(p.id, { tg_code: code, tg_code_t: Math.floor(Date.now() / 1000) });
    return json({ code });
  }

  if (body.action === "ask") {
    const q = String(body.q || "").trim().slice(0, 600);
    if (!q) return json({ error: "empty" }, 400);
    const used = await rest(`qa_usage?pid=eq.${p.id}&t=gte.${dayStart()}&select=id`);
    const cfg = await getCfg();
    const cap = owner ? OWNER_PER_DAY : (rec.qa_per_day ?? cfg.qa_per_day);
    if (!owner && (await monthSpent()) >= cfg.month_usd) return json({ answer: ALL_USED });
    if ((used?.length || 0) >= cap) return json({ answer: `הגעת למכסת השאלות להיום (${cap}). מחר אפשר לשאול שוב.` });
    if (!page) return json({ answer: "קודם צריך להגדיר בית (⚙️ הגדרות)." });
    const ctx = await rest(`contexts?key=in.(qa_system,digest,fc,tl:${page})&select=key,body`);
    const C: Record<string, string> = {};
    for (const r of ctx || []) C[r.key] = r.body;
    if (!C.qa_system || !C[`tl:${page}`]) return json({ answer: "עוד אין לי נתונים לבית שלך, נסה/י בעוד כמה דקות." });
    const hist = (rec.qa_hist || []).filter((h: any) => Date.now() / 1000 - h.t < 7200).slice(-4);
    const now = new Intl.DateTimeFormat("he-IL", { timeZone: "Asia/Jerusalem", dateStyle: "full", timeStyle: "short" }).format(new Date());
    const content = `Now: ${now}.\n\nLatest forecast (JSON):\n${C.fc || "{}"}`
      + `\n\nציר הזמן הרשמי:\n${C[`tl:${page}`]}\n\nData:\n${C.digest || ""}\n\n`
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
      // a spent workspace limit / credit comes back as a 400: say it plainly (18/12)
      const msg = String((e as any)?.message || e);
      const m = msg.match(/regain access on (\d{4})-(\d{2})-(\d{2})/);
      const when = m ? ` ותחזור ב-${+m[3]}/${+m[2]}` : "";
      if (/usage limit|credit balance/i.test(msg)) {
        const what = /usage limit/i.test(msg) ? "המכסה החודשית של החזאי (ה-AI) נגמרה" : "נגמרה היתרה בחשבון של החזאי (ה-AI)";
        return json({ answer: `${what}${when}. התחזית באתר ממשיכה לעבוד (מכ"ם ותוכנות החיזוי, בלי הניתוח של החזאי), אבל אי אפשר לשאול שאלות חופשיות עד אז.` });
      }
      return json({ answer: "שגיאה זמנית בחיבור לחזאי, נסה/י שוב עוד כמה דקות." });
    }
    await rest("qa_usage", { method: "POST", body: JSON.stringify({ pid: p.id, usd, kind: owner ? "qa" : "qa_friend", via: "web" }) });
    const newHist = [...hist, { t: Math.floor(Date.now() / 1000), q: q.slice(0, 500), a: answer.slice(0, 800) }].slice(-4);
    await merge(p.id, { qa_hist: newHist });
    return json({ answer: answer || "לא הצלחתי לנסח תשובה." });
  }
  return json({ error: "unknown action" }, 400);
});
