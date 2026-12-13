# Top Star Mobile price bot

Telegram bot that answers phone price questions from the shop's Google Sheet ("All Price List" tab).
Customers type a model or brand (e.g. `Note 14`, `17 C 8+256`, `Honor`) and get retail price, warranty, colours and stock.

Edit the Google Sheet and the bot picks up changes within 5 minutes (or send `/reload`).

## Deploy (Render)
Web service, Python. Build `pip install -r requirements.txt`, start `gunicorn bot:app --workers 1 --threads 4 --timeout 60`.
Env vars: `BOT_TOKEN` (required). Optional: `SHEET_ID`, `SHEET_NAME`, `SHOW_WHOLESALE=true`, `CONTACT_TEXT`, `MAX_RESULTS`.
The webhook is set automatically on start from Render's `RENDER_EXTERNAL_URL`.
The sheet must be shared "Anyone with the link can view".

## Deploy (VPS, Ubuntu/Debian)
Runs in polling mode (`MODE=polling`): no domain, HTTPS or open port needed. As root on the VPS:
```bash
curl -fsSL https://raw.githubusercontent.com/pwintsan4238/topstar-price-bot/main/deploy/vps-install.sh | bash -s -- <BOT_TOKEN> [ADMIN_CHAT_ID]
```
It installs to `/opt/topstar-price-bot`, creates the `topstar-bot` systemd service and starts it. Re-run to update.
Logs: `journalctl -u topstar-bot -f`. Note: polling removes any webhook, so stop the Render service to avoid the two fighting.
