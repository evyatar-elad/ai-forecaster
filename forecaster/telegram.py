"""Telegram: send messages, learn the chat id from the first message the user
sent the bot, and read simple commands (/now, /tlv, /jlm, /help)."""
import os

import requests

API = "https://api.telegram.org/bot{token}/{method}"


def _token():
    return os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()


def call(method, **params):
    tok = _token()
    if not tok:
        return None
    try:
        r = requests.post(API.format(token=tok, method=method), json=params, timeout=60)
    except requests.RequestException as ex:
        print(f"telegram {method}: {ex}")
        return None
    try:
        data = r.json()
    except ValueError:
        return None
    if not data.get("ok"):
        print(f"telegram {method}: {data.get('description')}")
        return None
    return data["result"]


def poll(state, wait=0):
    """-> list of messages from the owner. Learns the chat id. wait = long-poll seconds."""
    if not _token():
        if wait:
            import time
            time.sleep(wait)
        return []
    res = call("getUpdates", offset=state.get("tg_offset", 0), timeout=wait,
               allowed_updates=["message", "callback_query"])
    cmds = []
    for u in res or []:
        state["tg_offset"] = u["update_id"] + 1
        cq = u.get("callback_query")
        if cq:                                 # a button under a message ("it rains here")
            chat = ((cq.get("message") or {}).get("chat") or {}).get("id")
            call("answerCallbackQuery", callback_query_id=cq["id"], text="תודה, נרשם")
            if chat and chat == state.get("tg_chat") and cq.get("data"):
                cmds.append("#btn:" + cq["data"])
            continue
        msg = u.get("message") or {}
        chat = (msg.get("chat") or {}).get("id")
        if chat is None:
            continue
        if not state.get("tg_chat"):
            state["tg_chat"] = chat           # first person to talk to the bot = owner
        if chat != state["tg_chat"]:
            continue                          # ignore strangers
        txt = (msg.get("text") or "").strip()
        if txt:
            cmds.append(txt)
    return cmds


REPORT_BUTTONS = {"inline_keyboard": [[
    {"text": "⛈ יורד חזק אצלי", "callback_data": "rep:heavy"},
    {"text": "🌦 יורד קצת", "callback_data": "rep:light"},
    {"text": "☀️ יבש אצלי", "callback_data": "rep:dry"}]]}


def send(state, text, silent=False, buttons=False):
    chat = state.get("tg_chat")
    if not chat:
        print("telegram: no chat yet (send the bot a message)\n" + text)
        return False
    for chunk in _chunks(text):
        extra = {"reply_markup": REPORT_BUTTONS} if buttons else {}
        ok = call("sendMessage", chat_id=chat, text=chunk, parse_mode="HTML",
                  disable_web_page_preview=True, disable_notification=silent, **extra)
        if ok is None:
            return False
    return True


def send_photo(state, path, caption=""):
    chat = state.get("tg_chat")
    tok = _token()
    if not chat or not tok or not os.path.exists(path):
        return False
    with open(path, "rb") as f:
        r = requests.post(API.format(token=tok, method="sendPhoto"),
                          data={"chat_id": chat, "caption": caption[:1000], "parse_mode": "HTML",
                                "disable_notification": True},
                          files={"photo": f}, timeout=60)
    return r.ok


def _chunks(text, n=3900):
    while len(text) > n:
        cut = text.rfind("\n", 0, n)
        cut = cut if cut > 0 else n
        yield text[:cut]
        text = text[cut:]
    yield text
