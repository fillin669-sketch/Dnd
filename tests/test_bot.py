import asyncio
from types import SimpleNamespace

from dnd_game.sessions import SessionManager
from dnd_game.telegram_bot import MAX_MESSAGE, DnDBot, render
from tests.test_game import FakeClient, LuckyRandom


def manager(tmp_path, **kw):
    return SessionManager(data_dir=str(tmp_path), **kw)


def join(lines):
    return "\n".join(lines)


def test_full_session_flow(tmp_path):
    m = manager(tmp_path)
    assert "Как зовут" in join(m.process(1, "привет"))  # первое сообщение начинает игру
    assert "Кем будет" in join(m.process(1, "Арья"))
    assert "Не понимаю".lower() in join(m.process(1, "дракон-повар")).lower()
    out = join(m.process(1, "я ловкий плут"))
    assert "Таверна" in out and m.get(1).stage == "play"
    out = join(m.process(1, "спросить марту, что случилось"))
    assert "Амулет" in out
    assert m.status_line(1).startswith("❤️")


def test_chats_are_independent(tmp_path):
    m = manager(tmp_path)
    for chat in (1, 2):
        m.process(chat, "старт")
        m.process(chat, f"Герой{chat}")
        m.process(chat, "воин")
    m.process(1, "выйти на улицу")
    assert m.get(1).game.room_id == "square"
    assert m.get(2).game.room_id == "tavern"


def test_session_survives_restart(tmp_path):
    m = manager(tmp_path)
    m.process(7, "старт")
    m.process(7, "Борис")
    m.process(7, "маг")
    m.process(7, "купить факел")
    m.process(7, "выйти на улицу")
    m2 = manager(tmp_path)  # «перезапуск бота»
    s = m2.get(7)
    assert s.stage == "play" and s.game.room_id == "square" and "torch" in s.game.p["inventory"]
    assert "Площадь" in join(m2.process(7, "осмотреться"))


def test_quit_and_new_game(tmp_path):
    m = manager(tmp_path)
    m.process(3, "старт")
    m.process(3, "Ия")
    m.process(3, "воин")
    out = join(m.process(3, "выйти из игры"))
    assert "/new" in out and m.get(3).stage == "over"
    assert "/new" in join(m.process(3, "атаковать"))
    assert "Как зовут" in join(m.start(3))


def test_ai_mode_falls_back_without_client(tmp_path):
    m = manager(tmp_path, default_mode="ai")
    out = join(m.start(5))
    assert "недоступен" in out and m.get(5).mode == "offline"


def test_ai_mode_with_allowlist(tmp_path):
    payload = {"narration": "Туман расступается.", "check": "", "hp_change": 0, "gold_change": 0,
               "items_gained": [], "items_lost": [], "location": "Болота",
               "victory": False, "game_over": False}
    client = FakeClient(payload)
    m = manager(tmp_path, default_mode="ai", ai_client=client, ai_allowed=lambda uid: uid == 42)
    assert m.get(9) is None
    m.start(9, user_id=1)
    assert m.get(9).mode == "offline"  # чужому пользователю — офлайн
    m.start(9, user_id=42)
    m.process(9, "Лис", 42)
    out = join(m.process(9, "плут", 42))
    assert "Туман расступается." in out and m.get(9).mode == "ai"
    m.get(9).game.rng = LuckyRandom()
    m.process(9, "иду сквозь туман", 42)
    m2 = manager(tmp_path, default_mode="ai", ai_client=client)
    assert m2.get(9).game.location == "Болота"
    assert len(m2.get(9).game.messages) == 4


def test_render_escapes_and_splits():
    msgs = render(["== Таверна <Котёл> ==", "  [Атака: 15+5 = 20 — успех]", "", "", "Текст & ещё"], footer="❤️ 5/10")
    assert len(msgs) == 1
    m = msgs[0]
    assert "<b>📍 Таверна &lt;Котёл&gt;</b>" in m and "<i>🎲 Атака" in m and "&amp;" in m and "\n\n\n" not in m
    long = render(["слово " * 200] * 30)
    assert len(long) > 1 and all(len(x) <= MAX_MESSAGE for x in long)


class FakeMessage:
    def __init__(self, text, sent):
        self.text = text
        self.sent = sent

    async def reply_text(self, text, parse_mode=None):
        self.sent.append((text, parse_mode))


def fake_update(text, sent, chat_id=100, user_id=1):
    return SimpleNamespace(effective_chat=SimpleNamespace(id=chat_id),
                           effective_user=SimpleNamespace(id=user_id),
                           effective_message=FakeMessage(text, sent))


def fake_context(args=None):
    async def send_chat_action(*a, **k):
        return True
    return SimpleNamespace(bot=SimpleNamespace(send_chat_action=send_chat_action), args=args or [])


def test_telegram_handlers(tmp_path):
    bot = DnDBot(manager(tmp_path))
    sent = []

    async def scenario():
        await bot.cmd_start(fake_update("/start", sent), fake_context())
        await bot.on_text(fake_update("Гимли", sent), fake_context())
        await bot.on_text(fake_update("воин", sent), fake_context())
        await bot.on_text(fake_update("подойти к трактирщице", sent), fake_context())
        await bot._as_text("статус")(fake_update("/status", sent), fake_context())
        await bot.cmd_start(fake_update("/start", sent), fake_context())

    asyncio.run(scenario())
    texts = [t for t, _ in sent]
    assert all(mode == "HTML" for _, mode in sent)
    assert "Как зовут" in texts[0]
    assert any("Марта" in t for t in texts)
    assert any("Воин 1 уровня" in t for t in texts)
    assert "С возвращением" in texts[-1]


def test_application_builds(tmp_path):
    bot = DnDBot(manager(tmp_path))
    app = bot.build_application("123456:TEST-TOKEN")
    assert app.handlers
