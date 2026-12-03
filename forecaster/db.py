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
    """-> {chat id (str): record + page}"""
    out = {}
    for row in _req("GET", "profiles?select=chat,rec,page") or []:
        rec = dict(row.get("rec") or {})
        rec["page"] = row.get("page")
        out[str(row["chat"])] = rec
    return out


def merge(cid, patch):
    _req("POST", "rpc/merge_profile", {"p_chat": int(cid), "p_patch": patch})


def set_cols(cid, **cols):
    _req("PATCH", f"profiles?chat=eq.{int(cid)}", cols, {"Prefer": "return=minimal"})


def web_token(cid, token):
    set_cols(cid, web_hash=hashlib.sha256(token.encode()).hexdigest())


def add_usage(cid, usd, kind, via="telegram"):
    _req("POST", "qa_usage", {"chat": int(cid), "usd": usd, "kind": kind, "via": via},
         {"Prefer": "return=minimal"})


def _day_start():
    d = datetime.now(config.TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    return d.isoformat()


def count_today(cid):
    return len(_req("GET", f"qa_usage?chat=eq.{int(cid)}&t=gte.{requests.utils.quote(_day_start())}&select=id") or [])


def friend_spend_month():
    m = datetime.now(config.TZ).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    rows = _req("GET", f"qa_usage?kind=eq.qa_friend&t=gte.{requests.utils.quote(m.isoformat())}&select=usd") or []
    return sum(float(r.get("usd") or 0) for r in rows)


def put_contexts(items):
    """items: {key: text} -> upsert into contexts (read by the web function for the chat)."""
    rows = [{"key": k, "body": v, "updated_at": datetime.now(config.TZ).isoformat()} for k, v in items.items()]
    _req("POST", "contexts?on_conflict=key", rows,
         {"Prefer": "resolution=merge-duplicates,return=minimal"})
