#!/usr/bin/env bash
# Обновить бота до свежей версии кода и перезапустить:  sudo bash deploy/update.sh
set -euo pipefail
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$APP_DIR"
if [[ -d .git ]]; then
  git pull --ff-only
fi
"$APP_DIR/venv/bin/pip" install -q -r requirements.txt
systemctl restart dnd-bot
sleep 3
systemctl is-active --quiet dnd-bot && echo "Бот обновлён и работает." || { journalctl -u dnd-bot -n 30 --no-pager; exit 1; }
