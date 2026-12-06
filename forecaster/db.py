"""Supabase (friends & family store). Used only when SUPABASE_SERVICE_KEY is set
(the workflow fetches it with the access token); otherwise friends live in
data/users.json as before. Tables: see supabase/schema.sql."""
import hashlib
import json
import os
from datetime import datetime

import requests

from . import config

URL = "https://ptjqqkuydysokdeyimbp.supabase.co"


def enabled():
    return bool(os.environ.get("SUPABASE_SERVICE_KEY"))


def _h(extra=None):
    k = os.environ.get("SUPABASE_SERVICE_KEY", "")
    h = {"apikey": k, "Content-Type": "application/json"}
    if k.startswith("eyJ"):                    # legacy JWT keys also go in Authorization
        h["Authorization"] = f"Bearer {k}"
    h.update(extra or {})
    return h


def _req(method, path, body=None, extra=None):
    r = requests.request(method, f"{URL}/rest/v1/{path}", headers=_h(extra),
                         data=json.dumps(body) if body is not None else None, timeout=30)
    if r.status_code >= 300:
        raise RuntimeError(f"supabase {method} {path}: {r.status_code} {r.text[:200]}")
    return r.json() if r.text else None


def load_users():
    """-> {profile id: record + page + chat + email}"""
    out = {}
    for row in _req("GET", "profiles?select=id,chat,email,rec,page") or []:
        rec = dict(row.get("rec") or {})
        rec.update(page=row.get("page"), chat=row.get("chat"), email=row.get("email"))
        out[row["id"]] = rec
    return out


def create(chat=None, rec=None):
    """new person (from Telegram) -> profile id"""
    rows = _req("POST", "profiles?select=id", {"chat": chat, "rec": rec or {}},
                {"Prefer": "return=representation"})
    return rows[0]["id"]


def merge(pid, patch):
    _req("POST", "rpc/merge_profile", {"p_id": pid, "p_patch": patch})


def set_cols(pid, **cols):
    _req("PATCH", f"profiles?id=eq.{pid}", cols, {"Prefer": "return=minimal"})


def web_token(pid, token):
    """a site login for one more device (older devices stay signed in)."""
    _req("POST", "web_tokens", {"hash": hashlib.sha256(token.encode()).hexdigest(), "pid": pid},
         {"Prefer": "return=minimal"})


def add_usage(pid, usd, kind, via="telegram"):
    _req("POST", "qa_usage", {"pid": pid, "usd": usd, "kind": kind, "via": via},
         {"Prefer": "return=minimal"})


def _day_start():
    d = datetime.now(config.TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    return d.isoformat()


def count_today(pid):
    return len(_req("GET", f"qa_usage?pid=eq.{pid}&t=gte.{requests.utils.quote(_day_start())}&select=id") or [])


def friend_spend_month():
    m = datetime.now(config.TZ).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    rows = _req("GET", f"qa_usage?kind=eq.qa_friend&t=gte.{requests.utils.quote(m.isoformat())}&select=usd") or []
    return sum(float(r.get("usd") or 0) for r in rows)


_cfg = {"t": 0, "v": None}


def get_cfg():
    """quotas the owner sets in the site's admin (contexts row "cfg"), cached 5 min."""
    import time, json
    d = {"qa_per_day": 3, "month_usd": 15.0}
    if not enabled():
        return d
    if _cfg["v"] is None or time.time() - _cfg["t"] > 300:
        try:
            r = _req("GET", "contexts?key=eq.cfg&select=body") or []
            _cfg["v"] = {**d, **(json.loads(r[0]["body"]) if r and r[0].get("body") else {})}
        except Exception as ex:
            print("cfg failed:", ex)
            _cfg["v"] = _cfg["v"] or d
        _cfg["t"] = time.time()
    return _cfg["v"]


def drop_duplicate(keep_pid, dup_pid):
    """a Telegram-only profile of someone who also signed up on the site: move its
    question usage to the site profile and delete it."""
    _req("PATCH", f"qa_usage?pid=eq.{dup_pid}", {"pid": keep_pid}, {"Prefer": "return=minimal"})
    _req("DELETE", f"profiles?id=eq.{dup_pid}", None, {"Prefer": "return=minimal"})


def put_contexts(items):
    """items: {key: text} -> upsert into contexts (read by the web function for the chat)."""
    rows = [{"key": k, "body": v, "updated_at": datetime.now(config.TZ).isoformat()} for k, v in items.items()]
    _req("POST", "contexts?on_conflict=key", rows,
         {"Prefer": "resolution=merge-duplicates,return=minimal"})


def get_context(key):
    """-> (body, updated_at iso) or (None, None)"""
    rows = _req("GET", f"contexts?key=eq.{key}&select=body,updated_at")
    return (rows[0]["body"], rows[0]["updated_at"]) if rows else (None, None)
