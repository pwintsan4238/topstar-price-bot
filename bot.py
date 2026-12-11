"""Top Star Mobile price bot: Telegram webhook bot that answers price questions from a Google Sheet."""
import csv
import io
import logging
import os
import re
import threading
import time

import socket

import requests
import urllib3.util.connection as _urllib3_conn
from flask import Flask, jsonify, request

# Render's outbound IPv6 to Telegram can hang; force IPv4.
_urllib3_conn.allowed_gai_family = lambda: socket.AF_INET

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("bot")

BOT_TOKEN = os.environ["BOT_TOKEN"]
SHEET_ID = os.environ.get("SHEET_ID", "1hHgU6zd5u8ree4q6xFGJNDdH5lMoXH6-mjH-7nb5cKI")
SHEET_NAME = os.environ.get("SHEET_NAME", "All Price List")
CACHE_SECONDS = int(os.environ.get("CACHE_SECONDS", "300"))
MAX_RESULTS = int(os.environ.get("MAX_RESULTS", "15"))
SHOW_WHOLESALE = os.environ.get("SHOW_WHOLESALE", "false").lower() == "true"
CONTACT_TEXT = os.environ.get("CONTACT_TEXT", "")
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET") or re.sub(r"[^A-Za-z0-9]", "", BOT_TOKEN)[-32:]
PUBLIC_URL = os.environ.get("PUBLIC_URL") or os.environ.get("RENDER_EXTERNAL_URL", "")

API = f"https://api.telegram.org/bot{BOT_TOKEN}"
CSV_URL = (
    f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/gviz/tq?tqx=out:csv&sheet="
    + requests.utils.quote(SHEET_NAME)
)

app = Flask(__name__)
_cache = {"rows": [], "at": 0.0}
_lock = threading.Lock()


# ---------- sheet ----------
def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9+]", "", s.lower())


def load_rows(force: bool = False):
    with _lock:
        if not force and _cache["rows"] and time.time() - _cache["at"] < CACHE_SECONDS:
            return _cache["rows"]
        try:
            r = requests.get(CSV_URL, timeout=20)
            r.raise_for_status()
            reader = csv.reader(io.StringIO(r.content.decode("utf-8")))
            rows = []
            for rec in reader:
                if len(rec) < 9:
                    continue
                no, brand, warranty, model, mem, colors, wholesale, retail, stock = rec[:9]
                desc = rec[9] if len(rec) > 9 else ""
                if not model.strip() or not no.strip().isdigit():
                    continue
                rows.append(
                    dict(no=no, brand=brand.strip(), warranty=warranty.strip(), model=model.strip(),
                         mem=mem.strip(), colors=colors.strip(), wholesale=wholesale.strip(),
                         retail=retail.strip(), stock=stock.strip(), desc=desc.strip())
                )
                rows[-1]["key"] = _norm(" ".join([brand, warranty, model, mem]))
                rows[-1]["model_key"] = _norm(model)
            if rows:
                _cache.update(rows=rows, at=time.time())
                log.info("Loaded %d rows from sheet", len(rows))
        except Exception as e:  # keep serving the last good copy
            log.exception("Sheet load failed: %s", e)
        return _cache["rows"]


def search(query: str):
    rows = load_rows()
    words = [w for w in (_norm(t) for t in query.split()) if w]
    if not words:
        return []
    hits = [r for r in rows if all(w in r["key"] for w in words)]
    q = _norm(query)
    hits.sort(key=lambda r: (r["model_key"] != q, not r["model_key"].startswith(q), int(r["no"])))
    return hits


def brands():
    seen = []
    for r in load_rows():
        if r["brand"] not in seen:
            seen.append(r["brand"])
    return seen


# ---------- formatting ----------
def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def fmt_row(r, detail=False):
    lines = [f"📱 <b>{esc(r['brand'])} — {esc(r['model'])}</b> ({esc(r['mem'])})",
             f"💰 <b>{esc(r['retail'])} Ks</b>"]
    if SHOW_WHOLESALE and r["wholesale"] not in ("", "-"):
        lines.append(f"🏷 Wholesale: {esc(r['wholesale'])} Ks")
    lines.append(f"🛡 {esc(r['warranty'])} · 📦 {esc(r['stock'])}")
    if r["colors"]:
        lines.append(f"🎨 {esc(r['colors'])}")
    if detail and r["desc"]:
        lines.append(f"ℹ️ {esc(r['desc'])}")
    return "\n".join(lines)


WELCOME = (
    "👋 <b>Top Star Mobile</b> price bot\n"
    "ဖုန်းမော်ဒယ် (သို့) Brand နာမည်ကို ရိုက်ပို့ပါ။\n\n"
    "Type a phone model or brand to get the price, e.g.\n"
    "• <code>Note 14</code>\n• <code>17 C 8+256</code>\n• <code>Honor</code>\n\n"
    "/brands – list all brands\n/help – how to use"
)


# ---------- telegram ----------
def tg(method, **payload):
    try:
        r = requests.post(f"{API}/{method}", json=payload, timeout=20)
        if not r.ok:
            log.warning("%s failed: %s", method, r.text[:300])
        return r
    except Exception as e:
        log.exception("Telegram %s error: %s", method, e)


_outbox = threading.local()


def send(chat_id, text, **extra):
    """Queue reply messages; the webhook returns the first one inline, the rest go out in background."""
    box = getattr(_outbox, "msgs", None)
    msgs = []
    chunk = ""
    for part in text.split("\n\n"):  # Telegram limit is 4096 chars
        if chunk and len(chunk) + len(part) + 2 > 3900:
            msgs.append(chunk)
            chunk = ""
        chunk = f"{chunk}\n\n{part}" if chunk else part
    if chunk:
        msgs.append(chunk)
    for m in msgs:
        payload = dict(chat_id=chat_id, text=m, parse_mode="HTML", disable_web_page_preview=True, **extra)
        if box is not None:
            box.append(payload)
        else:
            tg("sendMessage", **payload)


def handle_text(chat_id, text):
    t = text.strip()
    cmd = t.split()[0].split("@")[0].lower() if t.startswith("/") else ""
    if cmd in ("/start", "/help"):
        send(chat_id, WELCOME + (f"\n\n📞 {esc(CONTACT_TEXT)}" if CONTACT_TEXT else ""))
        return
    if cmd == "/brands":
        b = brands()
        kb = [[{"text": x.split("/")[0].replace("Official", "").strip() or x}] for x in b]
        send(chat_id, "🏷 <b>Brands</b>\n" + "\n".join(f"• {esc(x)}" for x in b) +
             "\n\nTap a brand or type a model name.",
             reply_markup={"keyboard": kb, "resize_keyboard": True, "one_time_keyboard": True})
        return
    if cmd == "/reload":
        n = len(load_rows(force=True))
        send(chat_id, f"🔄 Reloaded {n} items from the price list.")
        return
    if cmd:
        t = t[len(t.split()[0]):].strip()
        if not t:
            send(chat_id, WELCOME)
            return

    hits = search(t)
    if not hits:
        send(chat_id, f"❌ No match for <b>{esc(t)}</b>.\nTry a shorter name (e.g. <code>Note 14</code>) or /brands.")
        return
    detail = len(hits) <= 3
    shown = hits[:MAX_RESULTS]
    head = f"🔎 <b>{len(hits)}</b> result(s) for <b>{esc(t)}</b>"
    if len(hits) > MAX_RESULTS:
        head += f" (showing first {MAX_RESULTS} — add RAM/ROM like 8+256 to narrow)"
    send(chat_id, head + "\n\n" + "\n\n".join(fmt_row(r, detail) for r in shown) +
         (f"\n\n📞 {esc(CONTACT_TEXT)}" if CONTACT_TEXT else ""))


@app.post(f"/webhook/{WEBHOOK_SECRET}")
def webhook():
    upd = request.get_json(silent=True) or {}
    msg = upd.get("message") or upd.get("edited_message")
    _outbox.msgs = []
    if msg and msg.get("text"):
        try:
            log.info("msg from %s: %s", msg["chat"].get("id"), msg["text"][:80])
            handle_text(msg["chat"]["id"], msg["text"])
        except Exception:
            log.exception("handler error")
    msgs, _outbox.msgs = _outbox.msgs, None
    if not msgs:
        return "ok"
    if len(msgs) > 1:
        rest = msgs[1:]
        threading.Thread(target=lambda: [tg("sendMessage", **m) for m in rest], daemon=True).start()
    # Reply inline in the webhook response: no outbound call needed.
    return jsonify(method="sendMessage", **msgs[0])


@app.get("/")
def health():
    return {"ok": True, "items": len(_cache["rows"])}


def set_webhook():
    if not PUBLIC_URL:
        log.warning("No PUBLIC_URL / RENDER_EXTERNAL_URL; webhook not set")
        return
    url = f"{PUBLIC_URL.rstrip('/')}/webhook/{WEBHOOK_SECRET}"
    r = tg("setWebhook", url=url, allowed_updates=["message", "edited_message"], drop_pending_updates=True)
    tg("setMyCommands", commands=[
        {"command": "start", "description": "How to search prices"},
        {"command": "brands", "description": "List all brands"},
        {"command": "help", "description": "Help"},
    ])
    log.info("setWebhook -> %s", r.text if r is not None else "error")


threading.Thread(target=set_webhook, daemon=True).start()
threading.Thread(target=load_rows, daemon=True).start()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
