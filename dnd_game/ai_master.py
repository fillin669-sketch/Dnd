"""Режим «Мастер-ИИ»: на любое действие отвечает Claude.

Программа ведёт лист персонажа и бросает кубики, а Claude — рассказчик и
судья: решает, нужна ли проверка, какая сложность, и описывает последствия.
Ответ приходит в строгом JSON (structured outputs), поэтому изменения
здоровья, золота и инвентаря применяются автоматически.
"""

import json
import os
import random

from . import dice
from .character import ABILITY_NAMES, PROFICIENCY, armor_class, class_name
from .parser import detect_intent
from .textutil import signed, tokenize
from .world import ITEMS

# Модели, которые поддерживают серверный откат при отказе (fallbacks="default").
FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-fable-5-2", "claude-fable-5-1", "claude-sonnet-5-5"}

SYSTEM_PROMPT = """Ты — опытный и азартный мастер подземелий (Dungeon Master) настольной игры в духе Dungeons & Dragons 5e. Ведёшь игру на русском языке для одного игрока.

Как устроена игра:
- Игрок пишет действия своего героя свободным текстом — никаких готовых вариантов. На КАЖДОЕ действие ты отвечаешь: описываешь, что происходит, как реагируют мир, персонажи и враги. Не отвечай «не понимаю» — пойми намерение и разыграй его. Даже бессмысленное или странное действие получает правдоподобную, интересную реакцию мира.
- Никогда не предлагай списки вариантов и не нумеруй выборы. Заканчивай ответ открыто — например, «Что вы делаете?» — игрок сам решает, что дальше.
- Герой может только то, что ему под силу. Невозможное заканчивается правдоподобной неудачей или последствием, а не отказом. Игрок управляет только своим героем: слова и поступки других персонажей решаешь ты.
- Если игрок пишет несколько действий подряд, разыграй их по порядку, но враги тоже успевают действовать.

Кубики (их бросает программа — ты их не выдумываешь):
- В каждом сообщении есть «Кубики этого хода». Если исход действия неочевиден, назначь Сложность (СЛ 5–25), прибавь к d20 игрока модификатор подходящей характеристики (+2 мастерства, если класс в этом обучен) и честно определи исход. 1 на d20 — всегда провал, 20 — всегда успех. Если проверка не нужна — не используй бросок.
- Атаки героя: d20 + модификатор + 2 против КД врага. Урон бери из готовых бросков урона (+ модификатор характеристики).
- Атаки врагов: «d20 врага» против КД героя, урон — из готовых бросков.
- Кратко опиши проверку в поле check, например: «Ловкость, СЛ 13: 14 + 3 = 17 — успех». Если проверки не было — пустая строка.

Ресурсы:
- Лист персонажа ведёт программа: в каждом сообщении ты получаешь актуальный. Все изменения передавай через поля JSON: hp_change (урон — отрицательное число, лечение — положительное), gold_change, items_gained, items_lost (названия предметов по-русски, как в инвентаре).
- Не давай герою слишком много добычи и не убивай одним ударом без причины. Держи баланс: опасно, но честно.
- Поле location — короткое название текущего места.
- victory = true, только когда главная цель приключения достигнута и история завершена. game_over = true — только если история закончилась иначе (не смертью: смерть программа отследит сама).

Стиль: живо, атмосферно, с юмором там, где он уместен. 60–180 слов на ответ. Обращайся к игроку на «вы». Создай запоминающихся персонажей и цельный сюжет с главной целью."""

SCHEMA = {
    "type": "object",
    "properties": {
        "narration": {"type": "string", "description": "Описание того, что произошло, для игрока."},
        "check": {"type": "string", "description": "Краткая запись проверки или атаки; пустая строка, если её не было."},
        "hp_change": {"type": "integer"},
        "gold_change": {"type": "integer"},
        "items_gained": {"type": "array", "items": {"type": "string"}},
        "items_lost": {"type": "array", "items": {"type": "string"}},
        "location": {"type": "string"},
        "victory": {"type": "boolean"},
        "game_over": {"type": "boolean"},
    },
    "required": ["narration", "check", "hp_change", "gold_change", "items_gained", "items_lost", "location", "victory", "game_over"],
    "additionalProperties": False,
}

LOCAL_INTENTS = {"quit", "help", "inventory", "status", "save", "load"}


class AIGame:
    def __init__(self, player: dict, model: str = "claude-opus-5-5", effort: str = "low",
                 client=None, rng: random.Random | None = None):
        if client is None:
            import anthropic
            client = anthropic.Anthropic()
        self.client = client
        self.model = model
        self.effort = effort
        self.rng = rng or random.Random()
        self.player = dict(player)
        # В ИИ-режиме инвентарь — просто названия предметов.
        self.player["inventory"] = [ITEMS[i]["name"] if i in ITEMS else i for i in player["inventory"]]
        self.location = "Начало пути"
        self.messages: list[dict] = []
        self.over = False
        self.quit_requested = False
        self.save_path = "saves/ai_save.json"
        self.pending_note = ""

    # ------------------------------------------------------------------ сохранение
    def to_dict(self) -> dict:
        return {"player": self.player, "location": self.location, "messages": self.messages,
                "model": self.model, "effort": self.effort, "over": self.over, "pending_note": self.pending_note}

    @classmethod
    def from_dict(cls, data: dict, client=None) -> "AIGame":
        game = cls.__new__(cls)
        if client is None:
            import anthropic
            client = anthropic.Anthropic()
        game.client = client
        game.rng = random.Random()
        game.model = data.get("model", "claude-opus-5-5")
        game.effort = data.get("effort", "low")
        game.player = data["player"]
        game.location = data.get("location", "")
        game.messages = data.get("messages", [])
        game.over = data.get("over", False)
        game.pending_note = data.get("pending_note", "")
        game.quit_requested = False
        game.save_path = "saves/ai_save.json"
        return game

    # ------------------------------------------------------------------ лист персонажа
    def sheet(self) -> str:
        p = self.player
        abil = ", ".join(f"{ABILITY_NAMES[k]} {signed(v)}" for k, v in p["abilities"].items())
        inv = ", ".join(p["inventory"]) or "пусто"
        bonus = f" (+{p['weapon_bonus']} к урону)" if p.get("weapon_bonus") else ""
        lines = [
            f"Имя: {p['name']}. Класс: {class_name(p)}, уровень {p['level']}. Бонус мастерства: +{PROFICIENCY}.",
            f"Здоровье: {p['hp']}/{p['max_hp']}. КД: {armor_class(p)}. Золото: {p['gold']}.",
            f"Характеристики: {abil}.",
            f"Оружие: {p['weapon']['name']} ({p['weapon']['dice']}){bonus}.",
            f"Инвентарь: {inv}.",
            f"Место: {self.location}.",
        ]
        if p["cls"] == "mage":
            lines.append("Заклинания: Огненная стрела (1d10, сколько угодно), Свет, Огненный шар (3d6, тратит ячейку). "
                         f"Ячейки: {p['spell_slots']}/{p['max_spell_slots']}.")
        if p["cls"] == "rogue":
            lines.append("Особенности плута: скрытая атака +1d6 при преимуществе, обучен скрытности, взлому, обману.")
        if p["cls"] == "warrior":
            lines.append("Особенности воина: обучен атлетике и запугиванию, тяжёлая броня.")
        return "\n".join(lines)

    def dice_line(self) -> str:
        r = lambda e: dice.roll(e, self.rng)[0]  # noqa: E731
        return (f"d20 игрока: {self.rng.randint(1, 20)}; d20 врага: {self.rng.randint(1, 20)}; "
                f"запасной d20: {self.rng.randint(1, 20)}. Броски урона: d4={r('1d4')}, d6={r('1d6')}, "
                f"d8={r('1d8')}, d10={r('1d10')}, d12={r('1d12')}, 2d6={r('2d6')}, 3d6={r('3d6')}.")

    # ------------------------------------------------------------------ ходы
    def start(self) -> list[str]:
        opening = ("Начни новое приключение. Придумай мир, завязку и главную цель — что-то, что можно завершить "
                   "за час-полтора игры. Начни с яркой сцены, где герой оказывается в гуще событий.")
        return self._turn(opening, show_dice=False)

    def handle(self, text: str) -> list[str]:
        if self.over:
            return ["Игра окончена."]
        text = text.strip()
        if not text:
            return ["Вы замираете в нерешительности. Напишите, что делает ваш герой."]
        tokens = tokenize(text)
        intent, _ = detect_intent(tokens)
        if intent in LOCAL_INTENTS and len(tokens) <= 3:
            return self._local(intent)
        return self._turn(text)

    def _turn(self, action: str, show_dice: bool = True) -> list[str]:
        note = f"\n[Примечание программы] {self.pending_note}" if self.pending_note else ""
        content = (f"[Лист персонажа]\n{self.sheet()}\n\n[Кубики этого хода]\n{self.dice_line()}{note}\n\n"
                   f"[Действие игрока]\n{action}")
        self.messages.append({"role": "user", "content": content})
        try:
            response = self._request()
        except Exception as e:  # noqa: BLE001 — сообщаем игроку и даём повторить ход
            self.messages.pop()
            return [f"(Мастер на минуту отвлёкся: {self._describe_error(e)}. Попробуйте ещё раз.)"]

        if response.stop_reason == "refusal":
            self.messages.pop()
            return ["Мастер качает головой: такую сцену он вести не будет. Попробуйте другое действие."]

        text = next((b.text for b in response.content if getattr(b, "type", None) == "text"), "")
        self.messages.append({"role": "assistant", "content": [self._block_to_dict(b) for b in response.content]})
        self.pending_note = ""
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return [text or "Мастер молчит. Попробуйте ещё раз."]
        return self._apply(data)

    def _request(self):
        kwargs = dict(
            model=self.model,
            max_tokens=16000,
            system=SYSTEM_PROMPT,
            messages=self.messages,
            cache_control={"type": "ephemeral"},
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": SCHEMA}},
        )
        if self.model in FALLBACK_MODELS:
            return self.client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
        return self.client.messages.create(**kwargs)

    @staticmethod
    def _block_to_dict(block):
        if isinstance(block, dict):
            return block
        return block.to_dict()

    @staticmethod
    def _describe_error(e: Exception) -> str:
        try:
            import anthropic
        except ImportError:
            return str(e)
        if isinstance(e, anthropic.AuthenticationError):
            return "неверный ключ API (ANTHROPIC_API_KEY)"
        if isinstance(e, anthropic.RateLimitError):
            return "слишком много запросов, подождите немного"
        if isinstance(e, anthropic.APIConnectionError):
            return "нет связи с сервером"
        if isinstance(e, anthropic.APIStatusError):
            return f"ошибка сервера {e.status_code}"
        return str(e)

    def _apply(self, data: dict) -> list[str]:
        out: list[str] = []
        p = self.player
        if data.get("location"):
            if data["location"] != self.location:
                out.append(f"== {data['location']} ==")
            self.location = data["location"]
        if data.get("check"):
            out.append(f"  [{data['check']}]")
        out.append(data.get("narration", ""))

        gold = int(data.get("gold_change") or 0)
        if gold:
            p["gold"] = max(0, p["gold"] + gold)
            out.append(f"  ({signed(gold)} золотых, всего {p['gold']})")
        for item in data.get("items_gained") or []:
            p["inventory"].append(item)
            out.append(f"  (Получено: {item})")
        for item in data.get("items_lost") or []:
            match = next((i for i in p["inventory"] if i.lower() == item.lower()), None)
            match = match or next((i for i in p["inventory"] if item.lower() in i.lower() or i.lower() in item.lower()), None)
            if match:
                p["inventory"].remove(match)
                out.append(f"  (Потеряно: {match})")

        hp = int(data.get("hp_change") or 0)
        hp = max(-(p["max_hp"] + 10), min(p["max_hp"], hp))
        if hp:
            p["hp"] = min(p["max_hp"], p["hp"] + hp)
            sign = "+" if hp > 0 else "−"
            out.append(f"  ({sign}{abs(hp)} здоровья, {max(0, p['hp'])}/{p['max_hp']})")
        if p["hp"] <= 0:
            out.extend(self._death_save())

        if data.get("victory"):
            self.over = True
            out.extend(["", f"★ ПОБЕДА! {p['name']} завершил приключение. ★"])
        elif data.get("game_over") and not self.over:
            self.over = True
            out.extend(["", "История подошла к концу."])
        return out

    def _death_save(self) -> list[str]:
        nat = self.rng.randint(1, 20)
        if nat >= 10:
            self.player["hp"] = 1
            self.pending_note = "Герой упал без сознания, но выкинул спасбросок от смерти и очнулся с 1 здоровья."
            return [f"  [Спасбросок от смерти: {nat} против 10 — успех]",
                    "Тьма отступает. Вы приходите в себя — израненный, но живой. (1 здоровья)"]
        self.over = True
        return [f"  [Спасбросок от смерти: {nat} против 10 — провал]", "",
                "Мир меркнет. Ваше приключение окончено… но легенды помнят и павших героев."]

    # ------------------------------------------------------------------ локальные команды
    def _local(self, intent: str) -> list[str]:
        if intent == "quit":
            self.quit_requested = True
            return ["Вы откладываете приключение. До встречи!"]
        if intent == "help":
            return ["Пишите что угодно — мастер-ИИ разыграет любое действие и сам решит, нужна ли проверка.",
                    "Кубики бросает программа, мастер только объявляет сложность и описывает результат.",
                    "Служебное: «статус», «инвентарь», «сохранить», «загрузить», «выйти из игры»."]
        if intent in ("status", "inventory"):
            return self.sheet().split("\n")
        if intent == "save":
            os.makedirs(os.path.dirname(self.save_path) or ".", exist_ok=True)
            with open(self.save_path, "w", encoding="utf-8") as f:
                json.dump({"player": self.player, "location": self.location, "messages": self.messages,
                           "model": self.model}, f, ensure_ascii=False)
            return [f"Игра сохранена ({self.save_path})."]
        if intent == "load":
            try:
                with open(self.save_path, encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, json.JSONDecodeError):
                return ["Сохранение не найдено."]
            self.player, self.location, self.messages = data["player"], data["location"], data["messages"]
            return ["Игра загружена.", f"== {self.location} =="]
        return []
