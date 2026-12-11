# Top Star Mobile price bot

Telegram bot that answers phone price questions from the shop's Google Sheet ("All Price List" tab).
Customers type a model or brand (e.g. `Note 14`, `17 C 8+256`, `Honor`) and get retail price, warranty, colours and stock.

Edit the Google Sheet and the bot picks up changes within 5 minutes (or send `/reload`).

## Deploy (Render)
Web service, Python. Build `pip install -r requirements.txt`, start `gunicorn bot:app --workers 1 --threads 4 --timeout 60`.
Env vars: `BOT_TOKEN` (required). Optional: `SHEET_ID`, `SHEET_NAME`, `SHOW_WHOLESALE=true`, `CONTACT_TEXT`, `MAX_RESULTS`.
The webhook is set automatically on start from Render's `RENDER_EXTERNAL_URL`.
The sheet must be shared "Anyone with the link can view".
