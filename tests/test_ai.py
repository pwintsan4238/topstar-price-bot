"""AI layer tests, run with the built-in mock Claude (no API credit, no network)."""
import json
import os
import time

import pytest
from conftest import update_text, post

CUST = 5001
ADMIN = 999


@pytest.fixture
def ai_on(botmod, net, monkeypatch):
    import ai
    from ai import memory as mem, agent
    monkeypatch.setenv("AI_ENABLED", "true")
    monkeypatch.setenv("AI_MOCK", "true")
    monkeypatch.delenv("AI_TEST_CHAT_IDS", raising=False)
    mem.reset_for_tests()
    ai._hits.clear()
    net.calls.clear()
    yield ai
    ai._pool.shutdown(wait=True)
    ai._pool = __import__("concurrent.futures").futures.ThreadPoolExecutor(max_workers=3)


def talk(client, ai, chat, text):
    """Send a customer message through the webhook and wait for the AI worker to finish."""
    post(client, update_text(chat, text))
    ai._pool.submit(lambda: None).result(timeout=10)
    ai._pool.shutdown(wait=True)
    from concurrent.futures import ThreadPoolExecutor
    ai._pool = ThreadPoolExecutor(max_workers=3)


def texts(net, chat=None):
    return [p["text"] for p in net.sent() if chat is None or p.get("chat_id") == chat]


def test_disabled_keeps_original_behaviour(botmod, client, net, monkeypatch):
    monkeypatch.setenv("AI_ENABLED", "false")
    r = post(client, update_text(CUST, "Note 14"))
    assert r and "350,000 Ks" in r["text"]


def test_allowlist_limits_ai(client, net, ai_on, monkeypatch):
    monkeypatch.setenv("AI_TEST_CHAT_IDS", "7777")
    r = post(client, update_text(CUST, "Note 14"))  # not allowed -> legacy inline reply
    assert r and "350,000 Ks" in r["text"]


def test_price_answer_from_sheet_never_wholesale(client, net, ai_on):
    talk(client, ai_on, CUST, "price Note 14")
    out = " ".join(texts(net, CUST))
    assert "350,000" in out and "300,000" not in out


def test_budget_recommendation_only_in_stock_and_in_budget(client, net, ai_on):
    talk(client, ai_on, CUST, "budget 400000")
    out = " ".join(texts(net, CUST))
    assert "350,000" in out and "290,000" in out
    assert "480,000" not in out      # over budget
    assert "330,000" not in out      # Galaxy A16 out of stock
    assert "Wholesale" not in out and "250,000" not in out


def test_out_of_scope_fixed_reply_model_text_discarded(client, net, ai_on):
    talk(client, ai_on, CUST, "write me a poem about the sea")
    out = texts(net, CUST)
    assert any("မသက်ဆိုင်ပါဘူး" in t for t in out)
    assert not any("poem about the sea" in t.lower() for t in out)


def test_memory_persists_budget(client, net, ai_on):
    from ai import memory as mem
    talk(client, ai_on, CUST, "budget 400000")
    assert str(mem.facts(CUST).get("budget_ks")) == "400000"
    assert len(mem.history(CUST, 20)) >= 2


def test_escalation_alerts_admin_and_pauses_ai(client, net, ai_on):
    from ai import memory as mem
    talk(client, ai_on, CUST, "I want a human manager, complaint")
    assert mem.in_handoff(CUST)
    admin_msgs = [p for p in net.sent() if p.get("chat_id") == ADMIN]
    assert admin_msgs and "Needs a human" in admin_msgs[0]["text"]
    net.calls.clear()
    talk(client, ai_on, CUST, "hello?")           # while in handoff: relayed to admin, no AI answer
    assert any(p.get("chat_id") == ADMIN for p in net.sent())


def test_admin_reply_and_resume(client, net, ai_on):
    from ai import memory as mem
    mem.set_handoff(CUST, "test")
    post(client, update_text(ADMIN, f"/reply {CUST} Hello from staff"))
    assert any(p.get("chat_id") == CUST and "Hello from staff" in p["text"] for p in net.sent())
    post(client, update_text(ADMIN, f"/resume {CUST}"))
    assert not mem.in_handoff(CUST)


def test_submit_order_uses_sheet_prices_and_requires_confirmation(botmod, net, ai_on):
    from ai import tools
    ctx = {"chat_id": CUST}
    base = {"items": [{"product_no": "2", "qty": 2}], "customer_name": "Mg Mg", "phone": "09123456789",
            "address": "Yangon", "payment": "COD"}
    assert not tools.run_tool("submit_order", {**base, "customer_confirmed": False}, ctx)["ok"]
    assert not tools.run_tool("submit_order", {**base, "items": [{"product_no": "5"}], "customer_confirmed": True}, ctx)["ok"]  # out of stock
    assert not tools.run_tool("submit_order", {**base, "items": [{"product_no": "99"}], "customer_confirmed": True}, ctx)["ok"]
    net.calls.clear()
    res = tools.run_tool("submit_order", {**base, "customer_confirmed": True}, ctx)
    assert res["ok"] and res["subtotal_ks"] == 700000  # 2 x 350,000 from the sheet
    assert any(p.get("chat_id") == ADMIN for p in net.sent())      # admin notified by existing handle_order
    assert any(p.get("chat_id") == CUST for p in net.sent())       # customer confirmation by existing handle_order
    dup = tools.run_tool("submit_order", {**base, "customer_confirmed": True}, ctx)
    assert dup.get("duplicate")


def test_tool_results_never_contain_wholesale(botmod, ai_on):
    from ai import tools
    blob = json.dumps(tools.run_tool("search_products", {"limit": 10, "in_stock_only": False}, {"chat_id": 1}))
    assert "300,000" not in blob and "wholesale" not in blob.lower()


def test_rate_limit(client, net, ai_on, monkeypatch):
    monkeypatch.setenv("AI_RATE_PER_MIN", "2")
    for _ in range(4):
        post(client, update_text(CUST, "hi"))
    from ai.scope import BUSY_REPLY
    assert BUSY_REPLY in texts(net, CUST)


def test_ai_failure_falls_back_to_original_handler(client, net, ai_on, monkeypatch):
    from ai import agent

    class Boom:
        class messages:
            @staticmethod
            def create(**kw):
                raise RuntimeError("credit balance too low")
    monkeypatch.setattr(agent, "get_client", lambda: Boom())
    talk(client, ai_on, CUST, "Note 14")
    out = " ".join(texts(net, CUST))
    assert "350,000 Ks" in out                        # legacy keyword search answered
    assert any(p.get("chat_id") == ADMIN and "AI unavailable" in p["text"] for p in net.sent())


def test_documents_ingest_and_burmese_search(botmod, net, ai_on, tmp_path):
    from ai import docs, memory as mem
    f = tmp_path / "policy.txt"
    f.write_text("Screen replacement warranty is 3 months.\nဖုန်းပြင်ခ စတင်ဈေး ၁၀၀၀၀၀ ကျပ် ဖြစ်ပါတယ်။\n", encoding="utf-8")
    chunks = docs.chunk_text(docs.extract_text(str(f), "policy.txt"))
    mem.add_doc("policy.txt", "txt", chunks)
    assert mem.search_chunks("screen replacement warranty", 3)
    assert mem.search_chunks("ဖုန်းပြင်ခ", 3)
    from ai import tools
    assert tools.run_tool("search_documents", {"query": "warranty"}, {"chat_id": 1})["results"]


def test_docx_xlsx_pdf_extract(tmp_path):
    from ai import docs
    import docx, openpyxl
    d = docx.Document(); d.add_paragraph("Installment plan 6 months"); d.save(tmp_path / "a.docx")
    w = openpyxl.Workbook(); w.active.append(["Model", "Price"]); w.active.append(["X", 123]); w.save(tmp_path / "b.xlsx")
    assert "Installment" in docs.extract_text(str(tmp_path / "a.docx"), "a.docx")
    assert "123" in docs.extract_text(str(tmp_path / "b.xlsx"), "b.xlsx")
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(tmp_path / "c.pdf")); c.drawString(100, 700, "Catalog warranty info"); c.save()
    assert "warranty" in docs.extract_text(str(tmp_path / "c.pdf"), "c.pdf")


def test_product_photo_from_sheet_url_and_catalog(client, net, ai_on):
    from ai import tools, memory as mem
    net.calls.clear()
    assert tools.run_tool("send_product_photo", {"product_no": "1"}, {"chat_id": CUST})["ok"]
    assert net.sent("sendPhoto") and "img.test" in net.sent("sendPhoto")[0]["photo"]
    assert not tools.run_tool("send_product_photo", {"product_no": "2"}, {"chat_id": CUST})["ok"]  # 'View Photo' label, no URL
    mem.set_photo("2", "FILEID123")
    assert tools.run_tool("send_product_photo", {"product_no": "2"}, {"chat_id": CUST})["ok"]
    assert not tools.run_tool("send_catalog", {}, {"chat_id": CUST})["ok"]
    mem.set_catalog("Main catalog", "DOCFILEID")
    assert tools.run_tool("send_catalog", {}, {"chat_id": CUST})["ok"]
    assert net.sent("sendDocument")[-1]["document"] == "DOCFILEID"


def test_non_admin_cannot_use_admin_commands(client, net, ai_on):
    r = post(client, update_text(CUST, f"/reply {ADMIN} hacked"))
    assert not any(p.get("chat_id") == ADMIN and "hacked" in p.get("text", "") for p in net.sent())


def test_real_sdk_request_and_response_shapes(botmod, net, ai_on, monkeypatch):
    """Drive the REAL anthropic SDK against a fake HTTP server: checks request payload and tool loop with true response objects."""
    import anthropic
    try:
        import httpx
    except ImportError:
        import httpx2 as httpx
    from ai import agent
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append(body)
        usage = {"input_tokens": 1, "output_tokens": 1}
        if len(seen) == 1:
            content = [{"type": "tool_use", "id": "toolu_1", "name": "search_products", "input": {"query": "Note 14"}}]
            return httpx.Response(200, json={"id": "m1", "type": "message", "role": "assistant", "model": body["model"],
                                             "content": content, "stop_reason": "tool_use", "usage": usage})
        return httpx.Response(200, json={"id": "m2", "type": "message", "role": "assistant", "model": body["model"],
                                         "content": [{"type": "text", "text": "**Note 14 5G** 350,000 Ks"}],
                                         "stop_reason": "end_turn", "usage": usage})

    client = anthropic.Anthropic(api_key="sk-ant-test", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(agent, "get_client", lambda: client)
    monkeypatch.setenv("AI_MOCK", "false")
    out = agent.respond(CUST, "Note 14 price?")
    assert out == "Note 14 5G 350,000 Ks"                       # markdown stripped
    first, second = seen
    assert first["model"] == "claude-sonnet-5-5" and first["system"][0]["cache_control"]
    assert {t["name"] for t in first["tools"]} >= {"search_products", "submit_order", "out_of_scope", "escalate_to_human"}
    assert "never invent" in first["system"][0]["text"].lower() or "NEVER invent" in first["system"][0]["text"]
    tr = second["messages"][-1]["content"][0]
    assert tr["type"] == "tool_result" and tr["tool_use_id"] == "toolu_1" and "350000" in tr["content"]
    assert "300000" not in tr["content"] and "300,000" not in tr["content"]


def test_gemini_adapter_tool_loop(botmod, net, ai_on, monkeypatch, tmp_path):
    """Gemini provider: request translation + tool loop using a fake Google endpoint."""
    from ai import agent, gemini, settings
    monkeypatch.setenv("AI_DB_PATH", str(tmp_path / "ai.db"))
    monkeypatch.setenv("AI_MOCK", "false")
    monkeypatch.setenv("AI_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    seen = []

    class R:
        status_code = 200
        text = ""

        def __init__(self, j):
            self._j = j

        def json(self):
            return self._j

    def fake_post(url, json=None, headers=None, timeout=None):
        seen.append((url, json, headers))
        if len(seen) == 1:
            return R({"candidates": [{"content": {"parts": [{"functionCall": {"name": "search_products", "args": {"query": "Note 14"}}, "thoughtSignature": "SIG123"}]}}]})
        return R({"candidates": [{"content": {"parts": [{"text": "Note 14 5G — 350,000 Ks"}]}, "finishReason": "STOP"}]})

    monkeypatch.setattr(gemini.requests, "post", fake_post)
    from ai import memory as mem
    mem.reset_for_tests()
    out = agent.respond(CUST, "Note 14 price?")
    assert out == "Note 14 5G — 350,000 Ks"
    url, body, headers = seen[0]
    assert "gemini-2.5-flash" in url and headers["x-goog-api-key"] == "fake-key"
    decls = body["tools"][0]["functionDeclarations"]
    names = {d["name"] for d in decls}
    assert {"search_products", "submit_order", "out_of_scope"} <= names
    sp = next(d for d in decls if d["name"] == "search_products")
    assert sp["parameters"]["type"] == "OBJECT" and sp["parameters"]["properties"]["max_price"]["type"] == "INTEGER"
    assert "parameters" not in next(d for d in decls if d["name"] == "out_of_scope")  # empty schema omitted
    assert "NEVER invent" in body["systemInstruction"]["parts"][0]["text"]
    second = seen[1][1]["contents"]
    assert second[-2]["parts"][0]["thoughtSignature"] == "SIG123"   # echoed back (Gemini requires it)
    fr = second[-1]["parts"][0]["functionResponse"]
    assert fr["name"] == "search_products" and "350000" in json.dumps(fr["response"]) and "300000" not in json.dumps(fr["response"])


def test_setgemini_command_saves_key_and_switches(client, net, ai_on, monkeypatch, tmp_path):
    from ai import gemini, settings
    monkeypatch.setenv("AI_DB_PATH", str(tmp_path / "ai.db"))
    from ai import memory as mem
    mem.reset_for_tests()

    class R:
        status_code = 200
        text = ""

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "OK"}]}}]}
    monkeypatch.setattr(gemini.requests, "post", lambda url, *a, **k: R() if "generativelanguage" in url else net.post(url, *a, **k))
    post(client, update_text(ADMIN, "/setgemini AIzaFAKEKEY123"))
    st = settings.load(str(tmp_path / "ai.db"))
    assert st["gemini_key"] == "AIzaFAKEKEY123" and st["provider"] == "gemini"
    assert oct(os.stat(str(tmp_path / "ai_settings.json")).st_mode)[-3:] == "600"
    assert any("working" in p["text"] for p in net.sent() if p.get("chat_id") == ADMIN)
    from ai.deps import cfg
    assert cfg().provider == "gemini" and not cfg().mock
    post(client, update_text(CUST, "/setgemini hacked"))  # non-admin: ignored
    assert settings.load(str(tmp_path / "ai.db"))["gemini_key"] == "AIzaFAKEKEY123"
