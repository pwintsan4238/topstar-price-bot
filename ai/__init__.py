"""AI sales assistant for Top Star Mobile. bot.py calls configure() once and intercept() from handle_text()."""
import logging
import os
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import memory as mem
from . import settings
from .deps import B, cfg, configure
from .scope import BUSY_REPLY, HANDOFF_ACK


def _say(chat_id, text):
    """Send straight through Telegram (not the webhook's inline outbox) so the target chat is always exact."""
    B.tg("sendMessage", chat_id=chat_id, text=text, parse_mode="HTML", disable_web_page_preview=True)

log = logging.getLogger("bot.ai")
_bypass = threading.local()
_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="ai")
_chat_locks = {}
_hits = {}
ADMIN_CMDS = {"/reply", "/resume", "/handoffs", "/aistatus", "/docs", "/deldoc", "/forget", "/setgemini", "/aimode"}

__all__ = ["configure", "intercept", "handle_media"]


def _allowed(chat_id):
    c = cfg()
    return not c.test_ids or chat_id in c.test_ids or chat_id == c.admin_id


def _rate_ok(chat_id):
    now = time.time()
    q = [t for t in _hits.get(chat_id, []) if now - t < 60]
    q.append(now)
    _hits[chat_id] = q
    return len(q) <= cfg().rate_per_min


def _locked(chat_id, fn, *a):
    lock = _chat_locks.setdefault(chat_id, threading.Lock())
    with lock:  # one conversation turn at a time per customer
        fn(*a)


def intercept(chat_id, text, cmd=""):
    """Return True when the AI layer handled this message (the caller must then stop)."""
    if getattr(_bypass, "on", False):
        return False
    c = cfg()
    if not c.enabled:
        return False
    if cmd in ADMIN_CMDS and chat_id == c.admin_id:
        _admin_command(chat_id, cmd, text)
        return True
    if cmd or not _allowed(chat_id):
        return False  # other slash commands and non-allowed chats keep the original behaviour
    if mem.in_handoff(chat_id):
        mem.add_message(chat_id, "user", text)
        if c.admin_id:
            B.tg("sendMessage", chat_id=c.admin_id, parse_mode="HTML",
                 text=f"💬 <b>{chat_id}</b>: {B.esc(text[:800])}\n<code>/reply {chat_id} …</code>")
        if mem.handoff_should_ack(chat_id):
            _say(chat_id, HANDOFF_ACK)
        return True
    if not _rate_ok(chat_id):
        _say(chat_id, BUSY_REPLY)
        return True
    from . import agent
    _pool.submit(_locked, chat_id, agent.run_turn, chat_id, text)
    return True


def _admin_command(chat_id, cmd, text):
    parts = text.split(None, 2)
    arg = parts[1] if len(parts) > 1 else ""
    if cmd == "/reply" and len(parts) == 3 and arg.lstrip("-").isdigit():
        _say(int(arg), B.esc(parts[2]))
        mem.add_message(int(arg), "assistant", "[staff] " + parts[2])
        _say(chat_id, f"✅ Sent to {arg}")
    elif cmd == "/resume" and arg.lstrip("-").isdigit():
        _say(chat_id, "✅ AI resumed for " + arg if mem.clear_handoff(int(arg)) else "No active handoff for " + arg)
    elif cmd == "/handoffs":
        hs = mem.handoffs()
        _say(chat_id, "\n".join(f"• {h['chat_id']}: {B.esc(h['reason'])}" for h in hs) or "No active handoffs.")
    elif cmd == "/docs":
        ds = mem.list_docs()
        _say(chat_id, "\n".join(f"• {d['name']} ({d['chunks']} parts)" for d in ds) or
               "No documents yet. Send a PDF, Word or Excel file to this chat to add one.")
    elif cmd == "/deldoc" and arg:
        _say(chat_id, f"Removed {mem.delete_doc(text.split(None, 1)[1].strip())} document(s).")
    elif cmd == "/forget" and arg.lstrip("-").isdigit():
        mem.forget_chat(int(arg))
        _say(chat_id, f"Deleted saved conversation for {arg}.")
    elif cmd == "/setgemini" and arg:
        settings.save(cfg().db_path, gemini_key=arg.strip(), provider="gemini")
        try:
            from .gemini import GeminiClient
            r = GeminiClient().messages.create(max_tokens=16, messages=[{"role": "user", "content": "Say OK"}])
            _say(chat_id, "✅ Gemini key saved and working. AI mode = gemini.\n⚠️ Please DELETE your message containing the key from this chat now.")
        except Exception as e:
            _say(chat_id, f"⚠️ Key saved but the test call failed: {B.esc(str(e)[:200])}\nCheck the key, then send /setgemini again. Delete your key message from this chat.")
    elif cmd == "/aimode" and arg in ("claude", "gemini", "mock"):
        settings.save(cfg().db_path, provider=arg)
        _say(chat_id, f"✅ AI mode = {arg}")
    elif cmd == "/aistatus":
        c = cfg()
        _say(chat_id, f"AI on · provider {c.provider} · model {c.gemini_model if c.provider == 'gemini' else c.model} · docs {len(mem.list_docs())} · "
                        f"handoffs {len(mem.handoffs())} · testers {sorted(cfg().test_ids) or 'everyone'}")
    else:
        _say(chat_id, "Admin commands: /reply <id> <text> · /resume <id> · /handoffs · /docs · /deldoc <name> · /forget <id> · /setgemini <key> · /aimode claude|gemini|mock · /aistatus")


def handle_media(msg):
    """Admin uploads: documents are indexed; caption 'catalog' stores a PDF catalog; photo with caption 'photo <No>' sets a product photo."""
    c = cfg()
    chat_id = msg["chat"]["id"]
    if not c.enabled or chat_id != c.admin_id:
        return False
    try:
        if msg.get("photo"):
            cap = (msg.get("caption") or "").strip().lower()
            if cap.startswith("photo ") and cap.split()[1].isdigit():
                no = cap.split()[1]
                mem.set_photo(no, msg["photo"][-1]["file_id"])
                _say(chat_id, f"✅ Photo saved for product No. {no}")
            else:
                _say(chat_id, "To set a product photo, send the photo with caption: photo <No> (e.g. photo 3)")
            return True
        d = msg.get("document")
        if not d:
            return False
        name = d.get("file_name") or "document"
        from . import docs
        ext = os.path.splitext(name)[1].lower()
        if ext not in docs.ALLOWED:
            _say(chat_id, "Unsupported file. Send PDF, Word (.docx), Excel (.xlsx) or text.")
            return True
        if d.get("file_size", 0) > c.max_upload_mb * 1048576:
            _say(chat_id, f"File too large (max {c.max_upload_mb} MB).")
            return True
        cap = (msg.get("caption") or "").strip()
        if cap.lower().startswith("catalog"):
            mem.set_catalog((cap[7:].strip() or name), d["file_id"])
            _say(chat_id, f"✅ Catalog saved: {cap[7:].strip() or name}. Customers can now receive it.")
            if ext != ".pdf":
                return True
        import requests
        info = requests.get(f"{B.api}/getFile", params={"file_id": d["file_id"]}, timeout=30).json()["result"]
        raw = requests.get(f"https://api.telegram.org/file/bot{B.bot_token}/{info['file_path']}", timeout=60)
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tf:
            tf.write(raw.content)
        try:
            text = docs.extract_text(tf.name, name)
        finally:
            os.unlink(tf.name)
        chunks = docs.chunk_text(text)
        if not chunks:
            _say(chat_id, "I could not find any text in that file (scanned image PDFs are not supported).")
            return True
        mem.add_doc(name, ext.lstrip("."), chunks)
        _say(chat_id, f"✅ Added “{B.esc(name)}” to the knowledge base ({len(chunks)} parts). The AI can now search it.")
    except Exception as e:
        log.exception("media handling failed")
        _say(chat_id, f"❌ Could not process that file: {B.esc(str(e)[:150])}")
    return True
