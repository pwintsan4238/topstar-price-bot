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

## AI sales assistant (optional, off by default)

The `ai/` package adds a Claude-powered sales assistant on top of the existing bot. With `AI_ENABLED` unset/false the bot behaves exactly as before.

| Variable | Purpose |
|---|---|
| `AI_ENABLED` | `true` to turn the assistant on |
| `AI_TEST_CHAT_IDS` | Comma-separated chat IDs. When set, only these chats (plus the admin) get the AI; everyone else keeps the old replies |
| `ANTHROPIC_API_KEY` | Anthropic API key (needs API credit) |
| `CLAUDE_MODEL` | default `claude-sonnet-5-5` |
| `AI_MOCK` | `true` = built-in fake AI for testing without credit (not smart; do not use for customers) |
| `AI_DB_PATH` | SQLite file for memory/documents (default `data/ai.db`) |

What it does: answers phone/price/stock questions from the live sheet via tool calls, recommends by budget, collects orders (customer must confirm; prices come from the sheet), sends product photos and PDF catalogs, searches uploaded documents, remembers customers, and hands off to a human admin. Off-topic questions get a fixed "not relevant, please ask again" reply. If the AI fails, the bot falls back to the original keyword search.

Admin chat (`ADMIN_CHAT_ID`): `/reply <id> <text>`, `/resume <id>`, `/handoffs`, `/docs`, `/deldoc <name>`, `/forget <id>`, `/aistatus`.
Admin uploads: send a PDF/Word/Excel/txt file to index it; caption `catalog <name>` to make a PDF the customer catalog; send a photo with caption `photo <No>` to set a product photo.

Tests: `python3 -m pytest tests -q`

### Free Gemini option
Set `AI_PROVIDER=gemini` and `GEMINI_API_KEY` (free key: https://aistudio.google.com/apikey), or from the admin Telegram chat send `/setgemini <key>` (saved in `data/ai_settings.json`, mode 600). Switch any time with `/aimode claude|gemini|mock`.
