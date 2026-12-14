"""Golden tests: the ORIGINAL bot's behaviour. Must pass before and after the AI upgrade (AI disabled)."""
import json
from conftest import update_text, post


def reply(client, text, chat=111):
    r = post(client, update_text(chat, text))
    assert r and r["method"] == "sendMessage", r
    return r["text"]


def test_start_and_help(client):
    t = reply(client, "/start")
    assert "Top Star Mobile" in t and "/brands" in t and "Call 09-000" in t
    assert reply(client, "/help").startswith("👋")


def test_faq_keyword(client):
    assert "KBZPay" in reply(client, "kbz pay ရလား")
    assert "WELCOME5" in reply(client, "promo code")
    assert "အခမဲ့" in reply(client, "delivery")


def test_faq_menu_and_callback(client):
    r = post(client, update_text(111, "/faq"))
    kb = r["reply_markup"]["inline_keyboard"]
    assert len(kb) == 3 and kb[0][0]["callback_data"] == "faq:0"
    cb = {"callback_query": {"id": "1", "data": "faq:1", "message": {"chat": {"id": 111}}}}
    assert "ပို့ဆောင်ခ" in post(client, cb)["text"]


def test_search_model_price(client):
    t = reply(client, "Note 14")
    assert "Note 14 5G" in t and "350,000 Ks" in t and "Note 14 Pro 5G" in t
    assert "300,000" not in t  # wholesale hidden (SHOW_WHOLESALE=false)


def test_search_ram_rom_and_brand(client):
    assert "result(s)" in reply(client, "17 C 8+256")
    assert "Honor X7c" in reply(client, "Honor")


def test_no_match(client):
    assert "No match" in reply(client, "zzzzqqq")


def test_brands_and_reload(client):
    r = post(client, update_text(111, "/brands"))
    assert "Honor" in r["text"] and r["reply_markup"]["keyboard"]
    assert "Reloaded 6 items" in reply(client, "/reload")
    assert "111" in reply(client, "/id")


def test_miniapp_order_notifies_admin(client, net):
    order = {"id": "A1", "items": [{"name": "Note 14 5G", "price": 350000, "qty": 2}], "subtotal": 700000,
             "delivery": 0, "total": 700000, "payment": "COD",
             "customer": {"name": "Aye", "phone": "0991", "zone": "Yangon", "address": "St 1"}}
    upd = {"message": {"chat": {"id": 111}, "from": {"id": 111, "username": "cust"},
                       "web_app_data": {"data": json.dumps(order)}}}
    r = post(client, upd)
    assert "အော်ဒါ လက်ခံရရှိပါပြီ" in r["text"] and "1,400,000" not in r["text"] and "700,000 Ks" in r["text"]
    admin = [p for p in net.sent() if p["chat_id"] == 999]
    assert admin and "New order from @cust" in admin[0]["text"]
