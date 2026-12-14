"""Test harness: loads bot.py with fake Telegram + fake Google Sheet (no network)."""
import importlib
import json
import os
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

SAMPLE_CSV = (
    "TOP STAR MOBILE — MASTER PHONE PRICE LIST,,,,,,,,,,\n"
    "No,Brand,Warranty,Model,Memory,Colors,Wholesale,Retail,Stock,Description,Product Photo\n"
    '1,Xiaomi / Redmi,CEIR Paid,Redmi 14 C,4+128,Black / Blue,"150,000","180,000",In Stock,Budget phone,https://img.test/r14c.jpg\n'
    '2,Xiaomi / Redmi,CEIR Paid,Note 14 5G,8+256,Black,"300,000","350,000",In Stock,,View Photo\n'
    '3,Xiaomi / Redmi,CEIR Paid,Note 14 Pro 5G,8+256,Purple,"420,000","480,000",Few Stock,AMOLED,\n'
    '4,Honor,1 Year Warranty,Honor X7c,8+256,Green,"330,000","390,000",In Stock (Price Up),,\n'
    '5,Samsung,Global / Inter,Galaxy A16,6+128,Gray,"280,000","330,000",Out of Stock,,\n'
    '6,Xiaomi / Redmi,CEIR Paid,17 C,8+256,Black,"250,000","290,000",In Stock,,\n'
    "55 Models,,,,,,,,,,\n"
)


class FakeResp:
    def __init__(self, text="", js=None, status=200):
        self.text, self.status_code, self._js = text, status, js or {"ok": True}
        self.ok = status < 400
        self.content = text.encode("utf-8")

    def json(self):
        return self._js

    def raise_for_status(self):
        pass


class Net:
    """Records every Telegram call; serves the sample sheet."""

    def __init__(self):
        self.calls = []  # (method, payload)

    def post(self, url, json=None, **kw):
        self.calls.append((url.rsplit("/", 1)[-1], json or {}))
        return FakeResp(js={"ok": True, "result": {}})

    def get(self, url, **kw):
        return FakeResp(text=SAMPLE_CSV)

    def sent(self, method="sendMessage"):
        return [p for m, p in self.calls if m == method]


@pytest.fixture(scope="session")
def net():
    return Net()


@pytest.fixture(scope="session")
def botmod(net, tmp_path_factory):
    import requests

    os.environ.update(BOT_TOKEN="123456:TESTTOKEN", ADMIN_CHAT_ID="999", CONTACT_TEXT="Call 09-000",
                      WEBHOOK_SECRET="testsecret", PUBLIC_URL="",
                      AI_DB_PATH=str(tmp_path_factory.mktemp("db") / "ai.db"))
    requests.post, requests.get = net.post, net.get
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    mod.load_rows(force=True)
    return mod


@pytest.fixture
def client(botmod, net):
    net.calls.clear()
    return botmod.app.test_client()


def update_text(chat_id, text, uid=None):
    return {"message": {"chat": {"id": chat_id}, "from": {"id": uid or chat_id, "username": "cust"}, "text": text}}


def post(client, upd):
    r = client.post("/webhook/testsecret", json=upd)
    try:
        return r.get_json(silent=True) if r.data not in (b"ok", b"") else None
    except Exception:
        return None
