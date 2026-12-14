"""Google Gemini adapter that looks like the Anthropic client (client.messages.create), so agent.py stays unchanged.
Uses plain REST (no extra dependency). Free-tier key: https://aistudio.google.com/apikey"""
import json
import uuid
from types import SimpleNamespace

import requests

from .deps import cfg

URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def _schema(s):
    """Anthropic/JSON-schema -> Gemini schema (uppercase types, no unsupported keys)."""
    if not isinstance(s, dict):
        return s
    out = {}
    for k, v in s.items():
        if k in ("additionalProperties", "default", "title"):
            continue
        if k == "type" and isinstance(v, str):
            out[k] = v.upper()
        elif k == "properties":
            out[k] = {pk: _schema(pv) for pk, pv in v.items()}
        elif k == "items":
            out[k] = _schema(v)
        else:
            out[k] = v
    return out


def _tools(tools):
    decls = []
    for t in tools or []:
        d = {"name": t["name"], "description": t.get("description", "")}
        sch = t.get("input_schema") or {}
        if sch.get("properties"):
            d["parameters"] = _schema(sch)
        decls.append(d)
    return [{"functionDeclarations": decls}] if decls else None


def _contents(messages):
    names = {}
    out = []
    for m in messages:
        role = "model" if m["role"] == "assistant" else "user"
        c = m["content"]
        if isinstance(c, str):
            if c.strip():
                out.append({"role": role, "parts": [{"text": c}]})
            continue
        parts = []
        for b in c:
            t = b["type"]
            if t == "text" and b.get("text"):
                parts.append({"text": b["text"]})
            elif t == "tool_use":
                names[b["id"]] = b["name"]
                part = {"functionCall": {"name": b["name"], "args": b.get("input") or {}}}
                if b.get("_sig"):
                    part["thoughtSignature"] = b["_sig"]
                parts.append(part)
            elif t == "tool_result":
                try:
                    resp = json.loads(b["content"])
                except Exception:
                    resp = {"result": b["content"]}
                if not isinstance(resp, dict):
                    resp = {"result": resp}
                parts.append({"functionResponse": {"name": names.get(b["tool_use_id"], "tool"), "response": resp}})
        if parts:
            out.append({"role": role, "parts": parts})
    return out


class _Messages:
    def create(self, model=None, max_tokens=700, system=None, tools=None, messages=None, **_):
        c = cfg()
        if not c.gemini_key:
            raise RuntimeError("GEMINI_API_KEY not set")
        sys_text = "\n\n".join(b["text"] for b in (system or []) if b.get("text"))
        body = {"contents": _contents(messages or []),
                "generationConfig": {"maxOutputTokens": max(max_tokens, 1024), "temperature": 0.4,
                                     "thinkingConfig": {"thinkingBudget": 0}}}
        if sys_text:
            body["systemInstruction"] = {"parts": [{"text": sys_text}]}
        tl = _tools(tools)
        if tl:
            body["tools"] = tl
            body["toolConfig"] = {"functionCallingConfig": {"mode": "AUTO"}}
        r = requests.post(URL.format(model=c.gemini_model), json=body, timeout=40,
                          headers={"x-goog-api-key": c.gemini_key, "content-type": "application/json"})
        if r.status_code != 200:
            raise RuntimeError(f"Gemini HTTP {r.status_code}: {" ".join(r.text.split())[:400]}")
        data = r.json()
        cand = (data.get("candidates") or [{}])[0]
        blocks = []
        for p in (cand.get("content") or {}).get("parts", []):
            if "text" in p and not p.get("thought"):
                blocks.append(SimpleNamespace(type="text", text=p["text"]))
            elif "functionCall" in p:
                fc = p["functionCall"]
                blocks.append(SimpleNamespace(type="tool_use", id="gem_" + uuid.uuid4().hex[:12], name=fc["name"],
                                              input=fc.get("args") or {}, sig=p.get("thoughtSignature") or p.get("thought_signature")))
        if not blocks and cand.get("finishReason") in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST"):
            raise RuntimeError("Gemini blocked the answer")
        return SimpleNamespace(content=blocks, stop_reason="tool_use" if any(b.type == "tool_use" for b in blocks) else "end_turn")


class GeminiClient:
    def __init__(self):
        self.messages = _Messages()
