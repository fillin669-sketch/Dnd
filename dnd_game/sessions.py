"""Игровые сессии для чат-ботов: у каждого чата своя игра.

Модуль не зависит от Telegram: принимает текст, возвращает строки ответа.
Состояние каждого чата сохраняется в JSON, поэтому игра переживает
перезапуск бота.
"""

import json
import os
import threading
from dataclasses import dataclass, field

from .character import CLASSES, create_player, detect_class
from .engine import Game

CLASS_PROMPT = [
    "Кем будет ваш герой? Опишите своими словами — например, «я воин с мечом» или «хочу быть магом».",
    "",
    *[f"• {c['name']} — {c['desc']}" for c in CLASSES.values()],
]


@dataclass
class Session:
    stage: str = "name"  # name → class → play → over
    name: str = ""
    mode: str = "offline"  # offline | ai
    game: object = None
    extra: dict = field(default_factory=dict)


class SessionManager:
    def __init__(self, data_dir: str = "saves/bot", default_mode: str = "offline",
                 ai_client=None, ai_model: str = "claude-opus-5-5", ai_effort: str = "low",
                 ai_allowed=None):
        self.data_dir = data_dir
        self.default_mode = default_mode
        self.ai_client = ai_client
        self.ai_model = ai_model
        self.ai_effort = ai_effort
        # ai_allowed(user_id) -> bool; None — разрешено всем, если есть клиент
        self.ai_allowed = ai_allowed
        self._sessions: dict[str, Session] = {}
        self._lock = threading.Lock()
        os.makedirs(data_dir, exist_ok=True)

    # ------------------------------------------------------------------ режимы
    def ai_available(self, user_id=None) -> bool:
        if self.ai_client is None:
            return False
        return self.ai_allowed is None or self.ai_allowed(user_id)

    # ------------------------------------------------------------------ хранение
    def _path(self, chat_id) -> str:
        return os.path.join(self.data_dir, f"{chat_id}.json")

    def get(self, chat_id) -> Session | None:
        key = str(chat_id)
        with self._lock:
            if key in self._sessions:
                return self._sessions[key]
        session = self._load(chat_id)
        if session:
            with self._lock:
                self._sessions[key] = session
        return session

    def _load(self, chat_id) -> Session | None:
        try:
            with open(self._path(chat_id), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError):
            return None
        s = Session(stage=data["stage"], name=data.get("name", ""), mode=data.get("mode", "offline"))
        state = data.get("game")
        if state is not None:
            if s.mode == "ai":
                if self.ai_client is None:
                    return None  # мастер-ИИ сейчас недоступен — начнём заново
                from .ai_master import AIGame
                s.game = AIGame.from_dict(state, client=self.ai_client)
            else:
                s.game = Game(player=state["player"], state=state)
                s.game.save_path = self._path(chat_id) + ".manual"
        return s

    def save(self, chat_id) -> None:
        s = self.get(chat_id)
        if s is None:
            return
        state = None
        if s.game is not None:
            state = s.game.to_dict() if s.mode == "ai" else s.game.s
        data = {"stage": s.stage, "name": s.name, "mode": s.mode, "game": state}
        tmp = self._path(chat_id) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, self._path(chat_id))

    # ------------------------------------------------------------------ сценарий
    def start(self, chat_id, user_id=None, mode: str | None = None) -> list[str]:
        """Новая игра: спрашиваем имя героя."""
        mode = mode or self.default_mode
        out = []
        if mode == "ai" and not self.ai_available(user_id):
            mode = "offline"
            out.append("Мастер-ИИ сейчас недоступен, играем во встроенное приключение «Амулет Рассвета».")
        with self._lock:
            self._sessions[str(chat_id)] = Session(mode=mode)
        self.save(chat_id)
        title = "Мастер-ИИ придумает для вас мир и сюжет." if mode == "ai" else "Приключение: «Амулет Рассвета»."
        out += [
            "⚔️ Подземелья и Драконы",
            title,
            "Здесь нет кнопок с вариантами: просто пишите, что делает ваш герой, своими словами.",
            "",
            "Как зовут вашего героя?",
        ]
        return out

    def process(self, chat_id, text: str, user_id=None) -> list[str]:
        s = self.get(chat_id)
        if s is None:
            return self.start(chat_id, user_id)
        text = (text or "").strip()
        try:
            if s.stage == "name":
                return self._on_name(chat_id, s, text)
            if s.stage == "class":
                return self._on_class(chat_id, s, text)
            if s.stage == "over":
                return ["Игра окончена. Чтобы начать новую, отправьте /new."]
            return self._on_play(chat_id, s, text)
        finally:
            self.save(chat_id)

    def _on_name(self, chat_id, s: Session, text: str) -> list[str]:
        if not text:
            return ["Как зовут вашего героя?"]
        s.name = text[:40]
        s.stage = "class"
        return [f"Отличное имя — {s.name}!", "", *CLASS_PROMPT]

    def _on_class(self, chat_id, s: Session, text: str) -> list[str]:
        cls_id = detect_class(text)
        if cls_id is None:
            return ["Хм, не понимаю, кто это. Воин, маг или плут? Можно ответить «любой»."]
        player = create_player(s.name, cls_id)
        s.stage = "play"
        head = [f"Итак, {player['name']}, {CLASSES[cls_id]['name'].lower()}. Да начнётся приключение!", ""]
        if s.mode == "ai":
            from .ai_master import AIGame
            s.game = AIGame(player, model=self.ai_model, effort=self.ai_effort, client=self.ai_client)
            return head + s.game.start()
        s.game = Game(player)
        s.game.save_path = self._path(chat_id) + ".manual"
        return head + s.game.intro()

    def _on_play(self, chat_id, s: Session, text: str) -> list[str]:
        game = s.game
        out = game.handle(text)
        if game.quit_requested:
            s.stage = "over"
            out = out + ["", "Чтобы начать заново, отправьте /new."]
        elif game.over:
            s.stage = "over"
            out = out + ["", "Сыграть ещё раз — /new."]
        return out

    def status_line(self, chat_id) -> str | None:
        s = self.get(chat_id)
        if s is None or s.stage != "play" or s.game is None:
            return None
        p = s.game.player if s.mode == "ai" else s.game.p
        return f"❤️ {max(0, p['hp'])}/{p['max_hp']} · 💰 {p['gold']}"
