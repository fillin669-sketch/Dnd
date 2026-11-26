#!/usr/bin/env bash
# Установка Telegram-бота на сервер с Ubuntu/Debian как системной службы.
# Запускать из папки с кодом бота:  sudo bash deploy/setup_vps.sh
# Повторный запуск безопасен: обновит зависимости и перезапустит бота.
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVICE=dnd-bot
ENV_FILE=/etc/${SERVICE}.env
BOT_USER=dndbot

if [[ $EUID -ne 0 ]]; then
  echo "Запустите через sudo: sudo bash deploy/setup_vps.sh" >&2
  exit 1
fi

echo "==> Устанавливаю Python и git"
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip git >/dev/null

if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
  echo "Нужен Python 3.10 или новее (есть $(python3 --version)). Возьмите Ubuntu 22.04 или новее." >&2
  exit 1
fi

echo "==> Создаю пользователя ${BOT_USER}"
id -u "$BOT_USER" >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin "$BOT_USER"

echo "==> Ставлю зависимости в ${APP_DIR}/venv"
python3 -m venv "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install -q --upgrade pip
"$APP_DIR/venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "==> Настройка (ввод скрыт и не попадает в историю команд)"
  read -rsp "Токен бота от @BotFather: " TOKEN; echo
  if [[ -z "$TOKEN" ]]; then echo "Токен обязателен." >&2; exit 1; fi
  read -rsp "Ключ ANTHROPIC_API_KEY (Enter — без ИИ-мастера): " AKEY; echo
  read -rp "Telegram id, кому доступен ИИ-мастер, через запятую (Enter — всем): " AI_USERS
  umask 077
  echo "TELEGRAM_BOT_TOKEN=${TOKEN}" > "$ENV_FILE"
  if [[ -n "$AKEY" ]]; then echo "ANTHROPIC_API_KEY=${AKEY}" >> "$ENV_FILE"; fi
  if [[ -n "$AI_USERS" ]]; then echo "TELEGRAM_AI_USERS=${AI_USERS}" >> "$ENV_FILE"; fi
  chmod 600 "$ENV_FILE"
  echo "Настройки сохранены в ${ENV_FILE} (поменять: sudo nano ${ENV_FILE})"
fi

chmod -R a+rX "$APP_DIR"
if ! runuser -u "$BOT_USER" -- test -r "$APP_DIR/bot.py"; then
  echo "Пользователь ${BOT_USER} не может прочитать ${APP_DIR}." >&2
  echo "Положите код в /opt:  sudo git clone <адрес репозитория> /opt/dnd-bot" >&2
  exit 1
fi

echo "==> Создаю службу ${SERVICE}"
cat > /etc/systemd/system/${SERVICE}.service <<UNIT
[Unit]
Description=D&D Telegram bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${BOT_USER}
WorkingDirectory=${APP_DIR}
EnvironmentFile=${ENV_FILE}
Environment=DND_BOT_DATA=/var/lib/${SERVICE}
Environment=PYTHONUNBUFFERED=1
StateDirectory=${SERVICE}
ExecStart=${APP_DIR}/venv/bin/python bot.py
Restart=always
RestartSec=5
NoNewPrivileges=true
ProtectSystem=full
PrivateTmp=true

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable --now "$SERVICE" >/dev/null
systemctl restart "$SERVICE"
sleep 3

if systemctl is-active --quiet "$SERVICE"; then
  echo
  echo "Готово! Бот запущен и будет сам подниматься после перезагрузки сервера."
  echo "Логи:        sudo journalctl -u ${SERVICE} -f"
  echo "Перезапуск:  sudo systemctl restart ${SERVICE}"
  echo "Обновление:  sudo bash deploy/update.sh"
else
  echo "Бот не запустился. Последние строки лога:" >&2
  journalctl -u "$SERVICE" -n 30 --no-pager >&2
  exit 1
fi
