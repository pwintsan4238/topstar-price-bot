#!/usr/bin/env bash
# One-shot installer for Ubuntu/Debian VPS. Run as root:
#   curl -fsSL https://raw.githubusercontent.com/pwintsan4238/topstar-price-bot/main/deploy/vps-install.sh | sudo bash -s -- <BOT_TOKEN> [ADMIN_CHAT_ID]
set -euo pipefail
TOKEN="${1:-${BOT_TOKEN:-}}"
ADMIN="${2:-${ADMIN_CHAT_ID:-0}}"
DIR=/opt/topstar-price-bot
BRANCH="${BRANCH:-main}"
[ -n "$TOKEN" ] || { echo "Usage: vps-install.sh <BOT_TOKEN> [ADMIN_CHAT_ID]"; exit 1; }

apt-get update -y && apt-get install -y git python3 python3-venv
if [ -d "$DIR/.git" ]; then git -C "$DIR" fetch -q origin "$BRANCH" && git -C "$DIR" checkout -q -B "$BRANCH" FETCH_HEAD; else git clone -q -b "$BRANCH" https://github.com/pwintsan4238/topstar-price-bot "$DIR"; fi
python3 -m venv "$DIR/venv"
"$DIR/venv/bin/pip" install -q -r "$DIR/requirements.txt"

umask 077
cat > "$DIR/.env" <<ENV
BOT_TOKEN=$TOKEN
ADMIN_CHAT_ID=$ADMIN
MODE=polling
ENV

cat > /etc/systemd/system/topstar-bot.service <<UNIT
[Unit]
Description=Top Star Mobile Telegram bot
After=network-online.target
Wants=network-online.target

[Service]
WorkingDirectory=$DIR
EnvironmentFile=$DIR/.env
ExecStart=$DIR/venv/bin/python bot.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable --now topstar-bot
systemctl restart topstar-bot
sleep 3
systemctl --no-pager status topstar-bot | head -15
echo "Done. Logs: journalctl -u topstar-bot -f"
