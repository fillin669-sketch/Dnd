"""Telegram-бот для игры.

Запуск:  TELEGRAM_BOT_TOKEN=... python bot.py

Переменные окружения:
  TELEGRAM_BOT_TOKEN   токен от @BotFather (обязательно)
  ANTHROPIC_API_KEY    ключ Claude — включает режим мастера-ИИ
  DND_BOT_MODE         режим новой игры по умолчанию: ai или offline
                       (по умолчанию ai, если есть ключ Claude)
  TELEGRAM_AI_USERS    id пользователей через запятую, которым доступен мастер-ИИ
                       (если не задано — доступен всем; ИИ тратит ваш баланс API!)
  DND_MODEL, DND_EFFORT  модель и глубина размышлений мастера-ИИ
  DND_BOT_DATA         папка для сохранений (по умолчанию saves/bot)
"""

import asyncio
import contextlib
import html
import logging
import os

from .sessions import SessionManager

log = logging.getLogger("dnd_bot")

MAX_MESSAGE = 3800  # лимит Telegram — 4096 символов, оставляем запас на разметку

COMMANDS = [
    ("new", "Начать новую игру"),
    ("help", "Как играть"),
    ("status", "Лист персонажа"),
    ("inventory", "Инвентарь"),
    ("hint", "Подсказка"),
    ("mode", "Режим: /mode ai или /mode offline"),
]

HELP_TEXT = [
    "Как играть",
    "Пишите действия героя обычными словами — как сказали бы мастеру за столом:",
    "«осмотреться», «спросить трактирщицу о гоблинах», «купить факел», «иду на север»,",
    "«атакую волка мечом», «подкрасться к часовому», «станцевать на столе».",
    "Можно несколько действий сразу: «взять ключ и открыть сундук».",
    "На любое действие игра ответит — если нужно, бросит кубик d20.",
    "",
    "/new — новая игра, /status — персонаж, /inventory — сумка, /hint — подсказка,",
    "/mode ai | offline — режим следующей игры (мастер-ИИ или встроенное приключение).",
]


# ---------------------------------------------------------------------- оформление
def format_line(line: str) -> str:
    stripped = line.strip()
    text = html.escape(line)
    if not stripped:
        return ""
    if stripped.startswith("==") and stripped.endswith("=="):
        return f"<b>📍 {html.escape(stripped.strip('= '))}</b>"
    if stripped.startswith("["):
        return f"<i>🎲 {html.escape(stripped.strip('[]'))}</i>"
    if stripped.startswith("(") and stripped.endswith(")"):
        return f"<i>{html.escape(stripped)}</i>"
    if stripped.startswith(("★", "⚔", "☠")):
        return f"<b>{text.strip()}</b>"
    if stripped.startswith("›"):
        return f"<b>{text.strip()}</b>"
    return text.strip()


def render(lines: list[str], footer: str | None = None) -> list[str]:
    """Превращает строки игры в одно или несколько HTML-сообщений Telegram."""
    parts = [format_line(line) for line in lines]
    # Схлопываем повторяющиеся пустые строки.
    cleaned: list[str] = []
    for p in parts:
        if p == "" and (not cleaned or cleaned[-1] == ""):
            continue
        cleaned.append(p)
    while cleaned and cleaned[-1] == "":
        cleaned.pop()
    if footer:
        cleaned += ["", f"<code>{html.escape(footer)}</code>"]
    messages, current = [], ""
    for p in cleaned:
        candidate = f"{current}\n{p}" if current else p
        if len(candidate) > MAX_MESSAGE and current:
            messages.append(current)
            current = p
        else:
            current = candidate
    if current:
        messages.append(current)
    return messages or ["…"]


# ---------------------------------------------------------------------- бот
def build_manager() -> SessionManager:
    ai_client = None
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        try:
            import anthropic
            ai_client = anthropic.Anthropic()
        except ImportError:
            log.warning("Пакет anthropic не установлен — мастер-ИИ отключён.")
    allowed_env = os.environ.get("TELEGRAM_AI_USERS", "").strip()
    ai_allowed = None
    if allowed_env:
        allowed = {u.strip() for u in allowed_env.split(",") if u.strip()}
        ai_allowed = lambda user_id: str(user_id) in allowed  # noqa: E731
    default_mode = os.environ.get("DND_BOT_MODE") or ("ai" if ai_client else "offline")
    return SessionManager(
        data_dir=os.environ.get("DND_BOT_DATA", "saves/bot"),
        default_mode=default_mode,
        ai_client=ai_client,
        ai_model=os.environ.get("DND_MODEL", "claude-opus-5-5"),
        ai_effort=os.environ.get("DND_EFFORT", "low"),
        ai_allowed=ai_allowed,
    )


class DnDBot:
    def __init__(self, manager: SessionManager):
        self.manager = manager
        self._locks: dict[int, asyncio.Lock] = {}

    def _lock(self, chat_id: int) -> asyncio.Lock:
        return self._locks.setdefault(chat_id, asyncio.Lock())

    async def _send(self, update, lines: list[str], chat_id: int) -> None:
        from telegram.constants import ParseMode
        for msg in render(lines, self.manager.status_line(chat_id)):
            await update.effective_message.reply_text(msg, parse_mode=ParseMode.HTML)

    async def _run(self, update, context, func, *args) -> None:
        """Выполняет игровой ход в отдельном потоке (запрос к ИИ может идти долго)."""
        from telegram.constants import ChatAction
        chat_id = update.effective_chat.id

        async def typing():
            while True:
                with contextlib.suppress(Exception):
                    await context.bot.send_chat_action(chat_id, ChatAction.TYPING)
                await asyncio.sleep(4)

        async with self._lock(chat_id):
            task = asyncio.create_task(typing())
            try:
                lines = await asyncio.to_thread(func, *args)
            except Exception:  # noqa: BLE001
                log.exception("Ошибка хода в чате %s", chat_id)
                lines = ["Что-то пошло не так в глубинах подземелья. Попробуйте ещё раз или начните заново: /new"]
            finally:
                task.cancel()
            await self._send(update, lines, chat_id)

    # ------------------------------------------------------------------ обработчики
    async def cmd_start(self, update, context) -> None:
        chat_id = update.effective_chat.id
        user_id = update.effective_user.id if update.effective_user else None
        existing = self.manager.get(chat_id)
        if existing and existing.stage == "play" and update.effective_message.text.startswith("/start"):
            await self._send(update, ["С возвращением! Ваша игра продолжается — пишите, что делаете.",
                                      "Начать заново: /new"], chat_id)
            return
        await self._run(update, context, self.manager.start, chat_id, user_id)

    async def cmd_new(self, update, context) -> None:
        user_id = update.effective_user.id if update.effective_user else None
        await self._run(update, context, self.manager.start, update.effective_chat.id, user_id)

    async def cmd_help(self, update, context) -> None:
        await self._send(update, HELP_TEXT, update.effective_chat.id)

    async def cmd_mode(self, update, context) -> None:
        chat_id = update.effective_chat.id
        user_id = update.effective_user.id if update.effective_user else None
        arg = (context.args[0].lower() if context.args else "")
        if arg not in ("ai", "offline", "ии", "офлайн"):
            ai = "доступен" if self.manager.ai_available(user_id) else "недоступен"
            await self._send(update, ["Режимы: /mode ai — мастер-ИИ (Claude), /mode offline — встроенное приключение.",
                                      f"Мастер-ИИ для вас сейчас {ai}."], chat_id)
            return
        mode = "ai" if arg in ("ai", "ии") else "offline"
        await self._run(update, context, self.manager.start, chat_id, user_id, mode)

    def _as_text(self, text: str):
        async def handler(update, context):
            chat_id = update.effective_chat.id
            user_id = update.effective_user.id if update.effective_user else None
            await self._run(update, context, self.manager.process, chat_id, text, user_id)
        return handler

    async def on_text(self, update, context) -> None:
        chat_id = update.effective_chat.id
        user_id = update.effective_user.id if update.effective_user else None
        text = update.effective_message.text or ""
        await self._run(update, context, self.manager.process, chat_id, text, user_id)

    async def on_error(self, update, context) -> None:
        log.error("Ошибка Telegram: %s", context.error)

    # ------------------------------------------------------------------ сборка
    def build_application(self, token: str):
        from telegram import BotCommand
        from telegram.ext import Application, CommandHandler, MessageHandler, filters

        async def post_init(app):
            await app.bot.set_my_commands([BotCommand(c, d) for c, d in COMMANDS])

        app = Application.builder().token(token).concurrent_updates(True).post_init(post_init).build()
        app.add_handler(CommandHandler("start", self.cmd_start))
        app.add_handler(CommandHandler("new", self.cmd_new))
        app.add_handler(CommandHandler("help", self.cmd_help))
        app.add_handler(CommandHandler("mode", self.cmd_mode))
        app.add_handler(CommandHandler("status", self._as_text("статус")))
        app.add_handler(CommandHandler("inventory", self._as_text("инвентарь")))
        app.add_handler(CommandHandler("hint", self._as_text("подсказка")))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.on_text))
        app.add_error_handler(self.on_error)
        return app


def main() -> None:
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise SystemExit("Задайте токен бота: TELEGRAM_BOT_TOKEN=... (получить у @BotFather)")
    manager = build_manager()
    log.info("Режим по умолчанию: %s; мастер-ИИ: %s", manager.default_mode, "есть" if manager.ai_client else "нет")
    bot = DnDBot(manager)
    app = bot.build_application(token)
    from telegram import Update
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)


if __name__ == "__main__":
    main()
