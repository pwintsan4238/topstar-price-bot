"""
Top Star Mobile — Telegram bot that opens the Mini App and receives orders.

pip install python-telegram-bot==21.6
set env vars:  BOT_TOKEN, WEBAPP_URL (https URL of webapp/index.html), ADMIN_CHAT_ID (your chat id)
python bot.py
"""
import json
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from telegram import (InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton,
                      ReplyKeyboardMarkup, Update, WebAppInfo)
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler,
                          ContextTypes, MessageHandler, filters)

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)  # httpx logs URLs that contain the bot token
log = logging.getLogger("shopbot")

FAQ_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "faq.json")

BOT_TOKEN = os.environ["BOT_TOKEN"]
WEBAPP_URL = os.environ["WEBAPP_URL"]
ADMIN_CHAT_ID = int(os.environ.get("ADMIN_CHAT_ID", "0"))


class _Health(BaseHTTPRequestHandler):
    """Tiny HTTP server so Render sees an open port and UptimeRobot can ping /health."""

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"ok")

    do_HEAD = do_GET  # UptimeRobot's free plan may use HEAD

    def log_message(self, *args):  # keep logs quiet
        pass


def start_health_server():
    port = int(os.environ.get("PORT", "0"))
    if not port:  # running locally, no need
        return
    server = HTTPServer(("0.0.0.0", port), _Health)
    threading.Thread(target=server.serve_forever, daemon=True).start()


def load_faq() -> list:
    try:
        with open(FAQ_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:  # missing or broken file must never stop the bot
        log.warning("faq.json not loaded: %s", e)
        return []


def find_faq(text: str):
    """Return the first FAQ entry whose keyword appears in the customer's message."""
    t = text.lower()
    for item in load_faq():
        if any(k.lower() in t for k in item.get("keywords", [])):
            return item
    return None


async def faq_menu(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    faq = load_faq()
    if not faq:
        await update.message.reply_text("FAQ မရှိသေးပါ။")
        return
    buttons = [[InlineKeyboardButton(item["q"], callback_data=f"faq:{i}")] for i, item in enumerate(faq)]
    await update.message.reply_text("မေးလေ့ရှိသော မေးခွန်းများ 👇", reply_markup=InlineKeyboardMarkup(buttons))


async def faq_answer(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    faq = load_faq()
    try:
        item = faq[int(q.data.split(":")[1])]
    except (IndexError, ValueError):
        return
    await q.message.reply_text(f"❓ {item['q']}\n\n{item['a']}")


async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    item = find_faq(update.message.text or "")
    if item:
        await update.message.reply_text(item["a"])
    else:
        await update.message.reply_text("မေးခွန်းများကြည့်ရန် /faq ကို နှိပ်ပါ။ ဈေးဝယ်ရန် /start ကို နှိပ်ပါ။")


async def my_id(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(f"Your chat ID: {update.effective_chat.id}")


def ks(n: int) -> str:
    return f"{n:,} Ks"


async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    # tg.sendData() only works when the Mini App is opened from a *reply keyboard* button.
    kb = ReplyKeyboardMarkup(
        [[KeyboardButton("🛍️ ဆိုင်ကို ဖွင့်မည်", web_app=WebAppInfo(url=WEBAPP_URL))]],
        resize_keyboard=True,
    )
    await update.message.reply_text(
        "မင်္ဂလာပါ 🙏 Top Star Mobile မှ ကြိုဆိုပါတယ်။\n"
        "အောက်က ခလုတ်ကို နှိပ်ပြီး ပစ္စည်းများ ကြည့်ရှု မှာယူနိုင်ပါတယ်။",
        reply_markup=kb,
    )


async def on_order(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    order = json.loads(update.effective_message.web_app_data.data)
    c = order["customer"]
    lines = "\n".join(
        f"• {i['name']}" + (f" ({i['option']})" if i.get("option") else "")
        + f" × {i['qty']} = {ks(i['price'] * i['qty'])}"
        for i in order["items"]
    )
    discount = (
        f"Promo {order['promo']}: -{ks(order['discount'])}\n" if order.get("discount") else ""
    )
    text = (
        f"🧾 Order #{order['id']}\n\n{lines}\n\n"
        f"ပစ္စည်းတန်ဖိုး: {ks(order['subtotal'])}\n"
        f"{discount}"
        f"ပို့ဆောင်ခ: {ks(order['delivery']) if order['delivery'] else 'အခမဲ့'}\n"
        f"စုစုပေါင်း: {ks(order['total'])}\n"
        f"ငွေပေးချေမှု: {order['payment']}\n\n"
        f"👤 {c['name']}\n📞 {c['phone']}\n📍 {c.get('zone', '')} — {c['address']}"
        + (f"\n📝 {c['note']}" if c.get("note") else "")
    )
    await update.effective_message.reply_text(
        "✅ အော်ဒါ လက်ခံရရှိပါပြီ။ မကြာမီ ဆက်သွယ်ပေးပါမည်။\n\n" + text
    )
    if ADMIN_CHAT_ID:
        u = update.effective_user
        who = f"@{u.username}" if u.username else f"id {u.id}"
        await ctx.bot.send_message(ADMIN_CHAT_ID, f"🔔 New order from {who}\n\n{text}")


def main():
    start_health_server()
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("faq", faq_menu))
    app.add_handler(CommandHandler("id", my_id))
    app.add_handler(CallbackQueryHandler(faq_answer, pattern=r"^faq:"))
    app.add_handler(MessageHandler(filters.StatusUpdate.WEB_APP_DATA, on_order))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    log.info("Bot starting (polling)")
    app.run_polling(drop_pending_updates=False)


if __name__ == "__main__":
    main()
