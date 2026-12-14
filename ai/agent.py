"""One customer turn: history + facts -> Claude (with tools) -> reply. Falls back to the original bot on any AI failure."""
import json
import logging
import re
import threading
import time

from . import memory as mem
from . import prompt, tools
from .deps import B, cfg
from .scope import OUT_OF_SCOPE_REPLY

log = logging.getLogger("bot.ai")
_client = None
_last_alert = 0.0


def get_client():
    global _client
    c = cfg()
    if c.mock:
        from .mock import MockClaude
        return MockClaude()
    if c.provider == "gemini":
        from .gemini import GeminiClient
        return GeminiClient()
    if _client is None:
        import anthropic
        _client = anthropic.Anthropic(api_key=c.api_key, timeout=40.0, max_retries=1)
    return _client


def _messages_for_api(chat_id, n):
    out = []
    for role, text in mem.history(chat_id, n):
        if out and out[-1]["role"] == role:
            out[-1]["content"] += "\n" + text
        else:
            out.append({"role": role, "content": text})
    while out and out[0]["role"] != "user":
        out.pop(0)
    return out


def _blocks(content):
    res = []
    for b in content:
        if b.type == "text":
            res.append({"type": "text", "text": b.text})
        elif b.type == "tool_use":
            blk = {"type": "tool_use", "id": b.id, "name": b.name, "input": b.input}
            if getattr(b, "sig", None):  # Gemini: thought signature must be echoed back with the function call
                blk["_sig"] = b.sig
            res.append(blk)
    return res


def _clean(text):
    text = re.sub(r"\*\*|__|`+", "", text)
    return text.strip()


def _alert_admin(err):
    global _last_alert
    admin = cfg().admin_id
    if admin and time.time() - _last_alert > 3600:
        _last_alert = time.time()
        B.tg("sendMessage", chat_id=admin, text=f"⚠️ AI unavailable ({err}). Customers are getting the normal price-search replies. Check the AI key / quota (see /aistatus).")


def respond(chat_id, user_text):
    """Returns the reply text to send, or None when a tool already sent everything / handoff happened."""
    c = cfg()
    mem.add_message(chat_id, "user", user_text)
    messages = _messages_for_api(chat_id, c.history_turns)
    system = [{"type": "text", "text": prompt.build_system(), "cache_control": {"type": "ephemeral"}}]
    fb = prompt.facts_block(mem.facts(chat_id))
    if fb:
        system.append({"type": "text", "text": fb})
    ctx = {"chat_id": chat_id}
    client = get_client()
    for _ in range(c.max_rounds):
        resp = client.messages.create(model=c.model, max_tokens=700, system=system, tools=tools.TOOLS, messages=messages)
        uses = [b for b in resp.content if b.type == "tool_use"]
        if any(b.name == "out_of_scope" for b in uses):  # deterministic: model text is discarded
            mem.add_message(chat_id, "assistant", OUT_OF_SCOPE_REPLY)
            return OUT_OF_SCOPE_REPLY
        if not uses:
            text = _clean("".join(b.text for b in resp.content if b.type == "text"))
            if text:
                mem.add_message(chat_id, "assistant", text)
            return text or None
        results = []
        for b in uses:
            out = tools.run_tool(b.name, b.input, ctx)
            results.append({"type": "tool_result", "tool_use_id": b.id, "content": json.dumps(out, ensure_ascii=False)})
        messages.append({"role": "assistant", "content": _blocks(resp.content)})
        messages.append({"role": "user", "content": results})
    # too many tool rounds: do not guess
    tools.run_tool("escalate_to_human", {"reason": "AI could not finish", "summary": user_text[:300]}, ctx)
    return "ဝန်ထမ်းထံ လွှဲပေးထားပါပြီရှင့်။ မကြာမီ ဆက်သွယ်ပေးပါမည်။"


def run_turn(chat_id, user_text):
    """Worker-thread entry: typing indicator -> respond -> send; on failure use the original handler."""
    try:
        B.tg("sendChatAction", chat_id=chat_id, action="typing")
        text = respond(chat_id, user_text)
        if text:
            B.send(chat_id, B.esc(text))
    except Exception as e:
        name = type(e).__name__
        log.error("AI failed (%s): %s", name, str(e)[:200].replace(cfg().api_key or "\0", "***"))
        _alert_admin(name)
        from . import _bypass
        _bypass.on = True
        try:
            B.handle_text(chat_id, user_text)  # original keyword search / FAQ
        finally:
            _bypass.on = False
