"""Игровой движок офлайн-режима: состояние мира и реакции на действия игрока.

Главный принцип: на ЛЮБОЙ ввод игра отвечает. Если действие распознано —
работает его обработчик; если нет — игра импровизирует: подбирает
подходящую характеристику, бросает d20 и описывает результат.
"""

import copy
import json
import random
from collections import Counter
from dataclasses import dataclass

from . import dice
from .character import (
    ABILITY_GEN, ABILITY_NAMES, CLASSES, PROFICIENCY, SPELLS, XP_PER_LEVEL,
    armor_class, class_name, mod,
)
from .parser import DIRECTION_NAMES, PRONOUNS, Action, detect_direction, parse
from .textutil import find_pattern, has_any, plural_ru, signed
from .world import ENEMIES, INTRO, ITEMS, NPCS, ROOMS, START_ROOM

STOPWORDS = {
    "на", "в", "во", "с", "со", "к", "ко", "у", "о", "об", "обо", "от", "до", "по", "под", "над", "за", "из", "изо",
    "для", "про", "через", "при", "без", "я", "ты", "мы", "вы", "меня", "мне", "мной", "мой", "моя", "мое", "мои", "моим",
    "моей", "моего", "свой", "свою", "свои", "своим", "своей", "своего", "этот", "эта", "эти", "тот", "та", "те", "все",
    "весь", "всю", "вокруг", "сторонам", "внимательно", "осторожно", "быстро", "медленно", "тихо", "еще", "снова", "опять",
    "немного", "очень", "бы", "же", "ли", "не", "ну", "вот", "там", "тут", "здесь", "сюда", "туда", "как", "что", "чтобы",
    "кто", "где", "хочу", "хочется", "хотел", "хотела", "попробую", "пробую", "попытаюсь", "пытаюсь", "буду", "могу",
    "нужно", "надо", "давай", "давайте", "их", "а", "и", "или", "но", "то", "потом", "сначала", "скорее", "сразу",
    "пожалуйста", "просто", "себе", "себя", "сам", "сама", "уже", "нибудь", "либо", "какой", "какая", "какое", "один",
    "одну", "одного", "одна", "пару", "штуку", "штук", "раз", "его", "ее", "него", "нее", "ним", "ней", "им", "ей",
    "нему", "это", "этого", "эту", "этим", "ту", "того", "оно", "он", "она", "чем", "чего", "ему", "есть", "ли",
}

GOLD_WORDS = ["монет", "золот", "деньг", "денег", "деньжат", "медяк", "серебрян", "серебро", "серебра", "плат", "оплат"]
STEAL_WORDS = ["укра", "украд", "стащ", "свор", "стянут", "спер", "стыр"]
FORCE_WORDS = ["выбит", "выбью", "=выбей", "вышиб", "выломат", "выломаю", "плеч", "пинк", "пинок", "ногой", "силой"]
PICK_WORDS = ["взлом", "вскр", "отмычк", "шпильк", "подобрат", "ковыр"]
FIRE_WORDS = ["факел", "огн", "огон", "плам"]

IMPROV = [
    ("str", "athletics", ["прыг", "перепрыг", "лез", "карабк", "толк", "тащ", "тяну", "тянут", "лома", "слома", "выдерн",
                          "плыв", "плава", "нырн", "ныря", "подтян", "отжим", "кинут", "кидаю", "метн", "швыр", "сдвин", "поднапр"]),
    ("dex", "acrobatics", ["кувырк", "сальто", "акробат", "балансир", "уворач", "увернут", "уклон", "жонглир", "фокус",
                           "перекат", "кручу", "вертет", "покрут"]),
    ("cha", "performance", ["=пою", "=петь", "спет", "песн", "запе", "танц", "станц", "потанц", "спляс", "пляш", "сыгра", "=играю", "шут",
                            "анекдот", "пошут", "стих", "флирт", "подмигн", "улыб", "поклон", "комплимент", "хвал",
                            "льст", "рассмеш", "свищ", "свист", "хохоч", "смеюс", "обним", "целу", "аплодир", "хлопа"]),
    ("wis", "perception", ["прислуш", "слуша", "нюха", "принюх", "=чую", "ощуп", "щупа", "чувств", "вслуш", "замира",
                           "наблюд", "следит", "присматр", "высматр", "вгляд", "всматр"]),
    ("int", "investigation", ["вспомн", "дума", "размышл", "подума", "анализ", "вычисл", "план", "сообра", "логик",
                              "изобрет", "смастер", "мастер", "колдун", "рисую", "рисова", "пиш", "записыва"]),
]

IMPROV_TEXT = {
    "athletics": {
        "crit": "Мышцы работают как часы — получается легко и красиво.",
        "ok": "С усилием, но у вас получается.",
        "fail": "Не хватает сил — ничего не выходит.",
        "fumble": "Вы оступаетесь и больно ударяетесь.",
    },
    "acrobatics": {
        "crit": "Изящно, как кошка! Даже сами удивляетесь.",
        "ok": "Ловко получилось.",
        "fail": "Вы неуклюже взмахиваете руками — выходит так себе.",
        "fumble": "Вы теряете равновесие и падаете.",
    },
    "performance": {
        "crit": "Это триумф! Все вокруг в восторге.",
        "ok": "Выходит вполне недурно.",
        "fail": "Выходит натянуто и неловко.",
        "fumble": "Позор. Об этом будут вспоминать ещё долго.",
    },
    "perception": {
        "crit": "Ваши чувства обострены до предела.",
        "ok": "Вы сосредотачиваетесь на окружающем.",
        "fail": "Ничего особенного вы не замечаете.",
        "fumble": "Вы так увлеклись, что чуть не споткнулись о собственную ногу.",
    },
    "investigation": {
        "crit": "В голове будто вспыхивает свет — всё складывается!",
        "ok": "Мысли выстраиваются в стройную цепочку.",
        "fail": "Мысли разбегаются — никакой ясности.",
        "fumble": "От натуги начинает болеть голова.",
    },
    "luck": {
        "crit": "Удача на вашей стороне — выходит даже лучше, чем вы задумывали!",
        "ok": "У вас получается.",
        "fail": "Не выходит. Мир не всегда идёт навстречу.",
        "fumble": "Выходит совсем не так, как задумывалось. Совсем.",
    },
}

QUESTION_WORDS = {"что", "как", "где", "кто", "почему", "зачем", "куда", "откуда", "когда", "сколько", "какой", "какая",
                  "какие", "а", "чем", "кого", "чей", "правда", "неужели", "слышал", "слышала", "знаешь", "можешь"}

DEATH_TEXT = ("Мир меркнет. Последнее, что вы слышите, — торжествующий рык врага. "
              "Ваше приключение окончено… но легенды помнят и павших героев.")


@dataclass
class Ent:
    kind: str  # enemy, npc, item, inv, feature, shop
    id: str
    data: dict

    @property
    def name(self) -> str:
        return self.data["name"]

    @property
    def acc(self) -> str:
        return self.data.get("acc", self.data["name"])


class Game:
    def __init__(self, player: dict, seed: int | None = None, state: dict | None = None):
        self.rng = random.Random(seed)
        self.out: list[str] = []
        self.over = False
        self.result: str | None = None
        self.quit_requested = False
        self.save_path = "saves/save.json"
        self._arrived = False
        self._question = False
        if state is None:
            state = {
                "player": player,
                "room": START_ROOM,
                "prev_room": None,
                "rooms": {
                    rid: {"items": list(r["items"]), "hidden": list(range(len(r.get("hidden", [])))), "visited": False}
                    for rid, r in ROOMS.items()
                },
                "enemies": {
                    eid: {"hp": e["hp"], "room": e["room"], "state": "hostile" if e["hostile"] else "wary"}
                    for eid, e in ENEMIES.items()
                },
                "flags": {},
                "npc_talked": [],
                "turn": 0,
                "last_target": None,
            }
        self.s = state

    # ------------------------------------------------------------------ свойства
    @property
    def p(self) -> dict:
        return self.s["player"]

    @property
    def room_id(self) -> str:
        return self.s["room"]

    @property
    def room(self) -> dict:
        return ROOMS[self.room_id]

    @property
    def rs(self) -> dict:
        return self.s["rooms"][self.room_id]

    @property
    def flags(self) -> dict:
        return self.s["flags"]

    def say(self, *lines: str) -> None:
        self.out.extend(lines)

    # ------------------------------------------------------------------ сохранение
    def to_json(self) -> str:
        return json.dumps(self.s, ensure_ascii=False, indent=1)

    @classmethod
    def from_json(cls, text: str) -> "Game":
        state = json.loads(text)
        return cls(player=state["player"], state=state)

    def save(self, path: str | None = None) -> str:
        import os
        path = path or self.save_path
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(self.to_json())
        return path

    def load(self, path: str | None = None) -> bool:
        path = path or self.save_path
        try:
            with open(path, encoding="utf-8") as f:
                self.s = json.loads(f.read())
            return True
        except (OSError, json.JSONDecodeError):
            return False

    # ------------------------------------------------------------------ запросы мира
    def enemies_here(self, hostile_only: bool = False) -> list[str]:
        res = []
        for eid, st in self.s["enemies"].items():
            if st["room"] == self.room_id and st["state"] not in ("dead", "gone"):
                if hostile_only and st["state"] != "hostile":
                    continue
                res.append(eid)
        return res

    def npcs_here(self) -> list[str]:
        return [nid for nid, n in NPCS.items() if n["room"] == self.room_id]

    def shop_here(self) -> tuple[str, dict] | None:
        for nid in self.npcs_here():
            if "shop" in NPCS[nid]:
                return nid, NPCS[nid]["shop"]
        return None

    def has_light(self) -> bool:
        return bool(self.flags.get("magic_light")) or (bool(self.flags.get("torch_lit")) and "torch" in self.p["inventory"])

    def is_mage(self) -> bool:
        return self.p["cls"] == "mage"

    def entities(self) -> list[Ent]:
        ents = [Ent("enemy", e, ENEMIES[e]) for e in self.enemies_here()]
        ents += [Ent("npc", n, NPCS[n]) for n in self.npcs_here()]
        ents += [Ent("item", i, ITEMS[i]) for i in dict.fromkeys(self.rs["items"])]
        ents += [Ent("inv", i, ITEMS[i]) for i in dict.fromkeys(self.p["inventory"])]
        ents += [Ent("feature", f, d) for f, d in self.room.get("features", {}).items()]
        shop = self.shop_here()
        if shop:
            ents += [Ent("shop", i, ITEMS[i]) for i in shop[1]]
        return ents

    def resolve(self, action: Action, kinds: tuple[str, ...] | None = None, prefer: tuple[str, ...] = ()) -> Ent | None:
        tokens = action.rest_tokens
        ents = self.entities()
        if any(t in PRONOUNS for t in tokens) and self.s.get("last_target"):
            kind, eid = self.s["last_target"]
            for e in ents:
                if e.id == eid and (kinds is None or e.kind in kinds):
                    return e
        best, best_score = None, None
        for e in ents:
            if kinds and e.kind not in kinds:
                continue
            idx = find_pattern(tokens, e.data["aliases"])
            if idx == -1:
                continue
            rank = prefer.index(e.kind) if e.kind in prefer else len(prefer)
            score = (rank, idx)
            if best_score is None or score < best_score:
                best, best_score = e, score
        return best

    def remember(self, ent: Ent | None) -> None:
        if ent is not None:
            self.s["last_target"] = [ent.kind, ent.id]

    def unknown_words(self, action: Action) -> list[str]:
        dir_words = set()
        if detect_direction(action.rest_tokens):
            dir_words = {t for t in action.rest_tokens if detect_direction([t])}
        return [t for t in action.rest_tokens if t not in STOPWORDS and t not in dir_words and not t.isdigit()]

    def number_in(self, action: Action) -> int | None:
        for t in action.tokens:
            if t.isdigit():
                return int(t)
        words = {"одну": 1, "один": 1, "одна": 1, "две": 2, "два": 2, "три": 3, "четыре": 4, "пять": 5, "шесть": 6,
                 "семь": 7, "восемь": 8, "девять": 9, "десять": 10, "пару": 2}
        for t in action.tokens:
            if t in words:
                return words[t]
        return None

    # ------------------------------------------------------------------ проверки
    def check(self, ability: str, dc: int, label: str | None = None, advantage: bool = False,
              disadvantage: bool = False, proficient: bool = False) -> tuple[bool, int]:
        nat = dice.d20(self.rng, advantage, disadvantage)
        bonus = mod(self.p, ability) + (PROFICIENCY if proficient else 0)
        total = nat + bonus
        success = (total >= dc or nat == 20) and nat != 1
        extra = " с преимуществом" if advantage and not disadvantage else (" с помехой" if disadvantage and not advantage else "")
        verdict = "успех" if success else "провал"
        if nat == 20:
            verdict = "КРИТИЧЕСКИЙ УСПЕХ"
        elif nat == 1:
            verdict = "КРИТИЧЕСКИЙ ПРОВАЛ"
        self.say(f"  [Проверка {label or ABILITY_GEN[ability]}{extra}: {nat}{signed(bonus)} = {total} против СЛ {dc} — {verdict}]")
        return success, nat

    # ------------------------------------------------------------------ главный цикл
    def intro(self) -> list[str]:
        self.out = []
        self.say(INTRO, "")
        self.describe_room()
        self.say("", "Пишите, что делает ваш герой, — своими словами. Например: «подойти к трактирщице и спросить, что случилось». "
                     "Если растеряетесь — напишите «помощь» или «подсказка».")
        return self.out

    def handle(self, text: str) -> list[str]:
        self.out = []
        if self.over:
            self.say("Игра окончена. Начните новую игру, чтобы продолжить.")
            return self.out
        actions = parse(text)
        self._question = "?" in text
        if not actions:
            self.say("Вы замираете в нерешительности. Напишите, что хотите сделать, — любыми словами.")
            return self.out
        for i, action in enumerate(actions):
            if len(actions) > 1:
                self.say(f"› {action.text}")
            consumed = self.dispatch(action)
            if self.over or self.quit_requested:
                break
            if consumed:
                self.s["turn"] += 1
                if not self._arrived:
                    self.enemy_turn()
                self._arrived = False
            if self.over:
                break
        if not self.out:
            self.say("Ничего не происходит.")
        return self.out

    def dispatch(self, action: Action) -> bool:
        handler = getattr(self, f"do_{action.intent}", None) if action.intent else None
        if handler is None:
            return self.do_improvise(action)
        return handler(action)

    # ------------------------------------------------------------------ описание
    def exits_text(self) -> str:
        seen, parts = set(), []
        order = ["north", "south", "east", "west", "up", "down", "in", "out", "back"]
        for d in order:
            rid = self.room["exits"].get(d)
            if rid and rid not in seen:
                seen.add(rid)
                lock = self.room.get("locked_exits", {}).get(d)
                locked = " (заперто)" if lock and not self.flags.get(f"{lock}_open") else ""
                parts.append(f"{DIRECTION_NAMES.get(d, d)} — {ROOMS[rid]['name']}{locked}")
        return "Пути: " + "; ".join(parts) + "."

    def describe_room(self, full: bool = True) -> None:
        self.say(f"== {self.room['name']} ==")
        if full or not self.rs["visited"]:
            self.say(self.room["desc"])
        self.rs["visited"] = True
        for nid in self.npcs_here():
            self.say(f"Здесь {NPCS[nid]['name']}. {NPCS[nid]['desc']}")
        for eid in self.enemies_here():
            st = self.s["enemies"][eid]["state"]
            mood = {"hostile": "готовится к бою!", "wary": "настороженно следит за вами.",
                    "bribed": "делает вид, что вас не замечает.", "friendly": "держится мирно."}.get(st, "")
            self.say(f"{ENEMIES[eid]['name']} {mood}")
        if self.rs["items"]:
            names = self.item_list(self.rs["items"])
            self.say(f"Здесь лежит: {names}.")
        self.say(self.exits_text())

    def item_list(self, ids: list[str]) -> str:
        c = Counter(ids)
        return ", ".join(f"{ITEMS[i]['name']}" + (f" ×{n}" if n > 1 else "") for i, n in c.items())

    def health_word(self, eid: str) -> str:
        hp, mx = self.s["enemies"][eid]["hp"], ENEMIES[eid]["hp"]
        if hp >= mx:
            return "цел и невредим"
        if hp > mx * 0.6:
            return "слегка ранен"
        if hp > mx * 0.3:
            return "серьёзно ранен"
        return "едва держится на ногах"

    # ------------------------------------------------------------------ мета-команды
    def do_quit(self, a: Action) -> bool:
        self.quit_requested = True
        self.say("Вы откладываете приключение. До встречи!")
        return False

    def do_help(self, a: Action) -> bool:
        self.say(
            "Это игра со свободным вводом: пишите действия героя обычными словами — как сказали бы мастеру за столом.",
            "Примеры: «осмотреться», «поговорить с трактирщицей о гоблинах», «купить факел», «иду на север»,",
            "«атакую волка мечом», «выпить зелье», «подкрасться к гоблину», «подкупить часового», «станцевать на столе».",
            "Можно несколько действий за раз: «взять ключ и открыть сундук».",
            "Если игра не знает действие, она всё равно ответит: бросит кубик d20 и опишет, что вышло.",
            "Служебное: «инвентарь», «статус», «подсказка», «куда можно пойти», «сохранить», «загрузить», «выйти из игры».",
        )
        return False

    def do_hint(self, a: Action) -> bool:
        f, inv = self.flags, self.p["inventory"]
        en = self.s["enemies"]
        if "amulet" in inv:
            hint = "Амулет у вас! Отнесите его в часовню и возложите на алтарь."
        elif not f.get("quest"):
            hint = "Поговорите с трактирщицей Мартой или прочитайте доску объявлений — в деревне что-то стряслось."
        elif "torch" not in inv and not self.is_mage():
            hint = "В пещере темно. Купите факел у Марты (или поищите у входа в пещеру)."
        elif "torch" in inv and not self.has_light() and self.room_id in ("cave_entrance", "forest"):
            hint = "Перед тем как войти в пещеру, зажгите факел."
        elif self.is_mage() and not self.has_light() and self.room_id == "cave_entrance":
            hint = "Сотворите заклинание «свет», чтобы видеть в темноте пещеры."
        elif en["sentry"]["state"] == "wary":
            hint = "Часового можно подкупить, запугать, уговорить, прокрасться мимо — или просто напасть."
        elif not f.get("lair_door_open") and "silver_key" not in inv:
            hint = "Дверь логова заперта. Говорят, ключ лежит на дне подземного озера (вниз из пещерного зала). Поищите там."
        elif not f.get("lair_door_open"):
            hint = "У вас есть серебряный ключ — откройте им дубовую дверь в пещерном зале."
        elif en["chief"]["state"] not in ("dead", "gone", "friendly"):
            hint = "Вождь Гракк носит амулет. Победите его — или попробуйте запугать огнём."
        else:
            hint = "Обыщите логово — амулет где-то рядом."
        self.say(f"Подсказка: {hint}")
        return False

    def do_save(self, a: Action) -> bool:
        try:
            path = self.save(self.save_path)
            self.say(f"Игра сохранена ({path}).")
        except OSError as e:
            self.say(f"Не удалось сохранить: {e}")
        return False

    def do_load(self, a: Action) -> bool:
        if self.load(self.save_path):
            self.say("Игра загружена.")
            self.describe_room()
        else:
            self.say("Сохранение не найдено.")
        return False

    def do_inventory(self, a: Action) -> bool:
        inv = self.p["inventory"]
        w = self.p["weapon"]
        bonus = f" (+{self.p['weapon_bonus']})" if self.p["weapon_bonus"] else ""
        self.say(f"Оружие: {w['name']}{bonus}. Золото: {self.p['gold']}.")
        self.say("В сумке: " + (self.item_list(inv) if inv else "пусто") + ".")
        if "torch" in inv:
            self.say("Факел " + ("горит." if self.flags.get("torch_lit") else "не зажжён."))
        return False

    def do_status(self, a: Action) -> bool:
        p = self.p
        abil = ", ".join(f"{ABILITY_NAMES[k]} {signed(v)}" for k, v in p["abilities"].items())
        self.say(f"{p['name']}, {class_name(p)} {p['level']} уровня. Здоровье: {p['hp']}/{p['max_hp']}. КД: {armor_class(p)}.",
                 f"Характеристики: {abil}.",
                 f"Опыт: {p['xp']}/{p['level'] * XP_PER_LEVEL}. Золото: {p['gold']}.")
        if p["max_spell_slots"]:
            self.say(f"Ячейки заклинаний: {p['spell_slots']}/{p['max_spell_slots']} (Огненный шар). "
                     "Всегда доступны: Огненная стрела, Свет.")
        if self.flags.get("blessed"):
            self.say("На вас благословение Рассвета (+1 к атакам).")
        return False

    def do_exits(self, a: Action) -> bool:
        self.say(self.exits_text())
        return False

    def do_look_room(self, a: Action) -> bool:
        ent = self.resolve(a)
        if ent:
            return self.do_look(a)
        self.describe_room()
        return False

    # ------------------------------------------------------------------ осмотр
    def do_look(self, a: Action) -> bool:
        tokens = a.rest_tokens
        if has_any(tokens, ["=себя", "=себе", "=собой", "=меня"]):
            return self.do_status(a)
        ent = self.resolve(a, prefer=("enemy", "npc", "feature", "item", "inv", "shop"))
        if ent is None:
            direction = detect_direction(tokens)
            if direction and direction in self.room["exits"]:
                rid = self.room["exits"][direction]
                self.say(f"Если идти туда ({DIRECTION_NAMES.get(direction, direction)}) — попадёте сюда: {ROOMS[rid]['name']}.")
                return False
            unknown = self.unknown_words(a)
            if unknown:
                self.say(f"Вы присматриваетесь, но не видите здесь ничего похожего на «{' '.join(unknown)}».")
                return False
            self.describe_room()
            return False
        self.remember(ent)
        self.describe_entity(ent)
        return False

    def describe_entity(self, ent: Ent) -> None:
        d = ent.data
        if ent.kind == "enemy":
            self.say(f"{d['name']}: {d['desc']} Сейчас он {self.health_word(ent.id)}.")
        elif ent.kind == "npc":
            self.say(f"{d['name']}: {d['desc']}")
        elif ent.kind == "feature":
            self.say(self.feature_desc(ent.id, d))
        elif ent.kind == "shop":
            shop = self.shop_here()
            price = shop[1][ent.id] if shop else "?"
            self.say(f"{d['name']}: {d['desc']} Цена: {price} {plural_ru(price, 'золотой', 'золотых', 'золотых')}.")
        else:
            text = f"{d['name']}: {d['desc']}"
            if d.get("kind") == "readable":
                text += f"\nНаписано: {d['text']}"
            if ent.id == "torch" and ent.kind == "inv":
                text += " Сейчас " + ("горит." if self.flags.get("torch_lit") else "не зажжён.")
            self.say(text)

    def feature_desc(self, fid: str, d: dict) -> str:
        if fid == "chest":
            if self.flags.get("chest_open"):
                return "Сундук распахнут и пуст."
            return d["desc"]
        if fid == "lair_door" and self.flags.get("lair_door_open"):
            return "Дубовая дверь распахнута. За ней — логово вождя."
        if fid == "board" and d.get("sets"):
            self.flags[d["sets"]] = True
        if fid == "well" and not self.rs["hidden"]:
            return "Замшелый колодец. Дно пустое — вы уже всё оттуда достали."
        if fid == "water" and not self.rs["hidden"]:
            return "Чёрная вода. Больше ничего не блестит."
        return f"{d['name']}: {d['desc']}"

    # ------------------------------------------------------------------ движение
    def do_move(self, a: Action) -> bool:
        target, direction = self.find_exit(a)
        if target is None:
            if direction:
                self.say(f"В направлении «{DIRECTION_NAMES.get(direction, direction)}» пути нет.")
            else:
                unknown = self.unknown_words(a)
                where = f" «{' '.join(unknown)}»" if unknown else ""
                self.say(f"Вы не знаете, как отсюда попасть{where}.")
            self.say(self.exits_text())
            return False
        return self.go(target, direction)

    def find_exit(self, a: Action) -> tuple[str | None, str | None]:
        tokens = a.tokens
        exits = self.room["exits"]
        direction = detect_direction(tokens)
        if direction == "forward":
            prev = self.s.get("prev_room")
            for d in ("north", "in", "east", "down", "west", "south", "up"):
                rid = exits.get(d)
                if rid and rid != prev:
                    return rid, d
        if direction == "back":
            prev = self.s.get("prev_room")
            if prev and prev in exits.values():
                return prev, direction
            return exits.get("back") or exits.get("out"), direction
        # Название соседней локации важнее общего «войти/выйти».
        for d, rid in exits.items():
            if rid != self.room_id and has_any(tokens, ROOMS[rid]["aliases"]):
                return rid, d
        if direction and direction in exits:
            return exits[direction], direction
        # «иду к двери» — по объекту
        for fid, f in self.room.get("features", {}).items():
            if has_any(tokens, f["aliases"]):
                for d, lock in self.room.get("locked_exits", {}).items():
                    if lock == fid:
                        return exits[d], d
        return None, direction

    def go(self, target: str, direction: str | None, fleeing: bool = False) -> bool:
        hostile = self.enemies_here(hostile_only=True)
        if hostile:
            names = ", ".join(ENEMIES[e]["name"] for e in hostile)
            self.say(f"Вы пытаетесь вырваться из боя ({names})…")
            ok, _ = self.check("dex", 12, label="Ловкости (отступление)", advantage=self.p["cls"] == "rogue")
            if not ok:
                self.say("Враг не даёт вам уйти просто так!")
                for e in hostile:
                    self.enemy_attack(e)
                    if self.over:
                        return True
            else:
                self.say("Вы ловко разрываете дистанцию.")
        # Блокировки
        lock = None
        for d, lk in self.room.get("locked_exits", {}).items():
            if self.room["exits"].get(d) == target:
                lock = lk
        if lock and not self.flags.get(f"{lock}_open"):
            fname = self.room["features"][lock]["name"]
            self.say(f"{fname} заперта. Нужен ключ — или другой способ её открыть.")
            return bool(hostile)
        if self.room_id == "cave_entrance" and target == "cave_hall":
            st = self.s["enemies"]["sentry"]
            if st["room"] == "cave_entrance" and st["state"] in ("wary", "hostile"):
                self.say("Гоблин-часовой выставляет копьё: «Куда?! Сначала со мной поговори… или заплати!»")
                return bool(hostile)
        if ROOMS[target].get("dark") and not self.has_light():
            msg = "Впереди непроглядная тьма. Без света вы переломаете ноги."
            if "torch" in self.p["inventory"]:
                msg += " Может, зажечь факел?"
            elif self.is_mage():
                msg += " Может, сотворить заклинание света?"
            self.say(msg)
            return bool(hostile)
        self.s["prev_room"] = self.room_id
        self.s["room"] = target
        self.flags.pop("hidden", None)
        first_visit = not self.rs["visited"]
        self.describe_room(full=True)
        new_hostile = self.enemies_here(hostile_only=True)
        if new_hostile:
            for e in new_hostile:
                self.say(f"⚔ {ENEMIES[e]['name']} замечает вас и бросается в атаку!")
            self.say("Что вы делаете?")
        elif first_visit and target == "chapel" and not self.flags.get("quest"):
            self.say(f"Брат Ансельм поднимает голову: {NPCS['anselm']['greeting']}")
            self.flags["quest"] = True
        self._arrived = True
        return True

    # ------------------------------------------------------------------ предметы
    def gold_mentioned(self, a: Action) -> bool:
        return has_any(a.tokens, GOLD_WORDS)

    def do_take(self, a: Action) -> bool:
        tokens = a.rest_tokens
        if has_any(tokens, ["=все", "=всё", "=вещи", "=добычу", "=лут", "=трофеи"]) and self.rs["items"]:
            items = list(self.rs["items"])
            self.rs["items"].clear()
            for i in items:
                self.add_item(i)
            self.say(f"Вы забираете всё: {self.item_list(items)}.")
            return True
        several = [i for i in dict.fromkeys(self.rs["items"]) if has_any(tokens, ITEMS[i]["aliases"])]
        if len(several) > 1:
            for i in several:
                self.rs["items"].remove(i)
                self.add_item(i)
            self.say(f"Вы берёте: {self.item_list(several)}.")
            return True
        ent = self.resolve(a, prefer=("item", "shop", "inv", "enemy", "npc", "feature"))
        if ent is None:
            if self.try_hidden_by_words(a):
                return self.do_search(a)
            if self.gold_mentioned(a):
                self.say("Монет здесь не видно. Но кто ищет — тот находит.")
                return False
            unknown = self.unknown_words(a)
            if unknown:
                self.say(f"Здесь нет ничего похожего на «{' '.join(unknown)}».")
            elif self.rs["items"]:
                self.say(f"Что именно взять? Здесь лежит: {self.item_list(self.rs['items'])}.")
            else:
                self.say("Брать здесь нечего.")
            return False
        self.remember(ent)
        if ent.kind == "item":
            self.rs["items"].remove(ent.id)
            self.add_item(ent.id)
            self.say(f"Вы берёте {ent.acc}.")
            return True
        if ent.kind == "inv":
            self.say(f"{ent.name} уже у вас.")
            return False
        if ent.kind == "shop":
            return self.steal_or_price(a, ent)
        if ent.kind == "enemy":
            self.say(f"Схватить {ent.acc}? Смело. Это превращается в атаку!")
            return self.attack(ent.id, a)
        if ent.kind == "npc":
            self.say(f"{ent.name} отшатывается: «Руки убери!»")
            return False
        if ent.id in ("well", "water") and self.rs["hidden"]:
            return self.do_search(a)
        if ent.id == "hearth":
            self.say("Вы обжигаете пальцы. Огонь в карман не положишь — но от него можно зажечь факел.")
            self.damage_player(1, "ожог")
            return True
        self.say(f"{ent.name} — не то, что можно унести с собой.")
        return False

    def try_hidden_by_words(self, a: Action) -> bool:
        for idx in self.rs["hidden"]:
            h = self.room["hidden"][idx]
            if "item" in h and has_any(a.tokens, ITEMS[h["item"]]["aliases"]):
                return True
            if "gold" in h and self.gold_mentioned(a):
                return True
        return False

    def steal_or_price(self, a: Action, ent: Ent) -> bool:
        nid, shop = self.shop_here()
        npc = NPCS[nid]
        price = shop[ent.id]
        if not has_any(a.tokens, STEAL_WORDS) and not self.flags.get("caught_stealing") and self.p["cls"] != "rogue":
            self.say(f"{npc['name']} перехватывает ваш взгляд: «{ent.name} — {price} {plural_ru(price, 'золотой', 'золотых', 'золотых')}. Купишь?»")
            return False
        if self.flags.get("caught_stealing"):
            self.say(f"{npc['name']} теперь не спускает с вас глаз. Второй раз не выйдет.")
            return False
        self.say(f"Пока {npc['name']} отвернулась, вы тянетесь к товару…")
        ok, nat = self.check("dex", 14, label="Ловкости (кража)", advantage=self.p["cls"] == "rogue", proficient=self.p["cls"] == "rogue")
        if ok:
            self.add_item(ent.id)
            self.say(f"Вы незаметно прячете {ent.acc} в карман. Никто ничего не заметил.")
        else:
            self.flags["caught_stealing"] = True
            fine = min(3, self.p["gold"])
            self.p["gold"] -= fine
            self.say(f"{npc['name']} хватает вас за запястье: «Ах ты ж! Штраф!» — и забирает {fine} {plural_ru(fine, 'монету', 'монеты', 'монет')}.")
        return True

    def add_item(self, iid: str) -> None:
        self.p["inventory"].append(iid)
        if iid == "ring" and self.p["inventory"].count("ring") == 1:
            self.say("Вы надеваете кольцо защиты. (КД +1)")

    def do_drop(self, a: Action) -> bool:
        ent = self.resolve(a, kinds=("inv",))
        target = self.resolve(a, kinds=("feature", "npc", "enemy"))
        if ent is None:
            if self.gold_mentioned(a) and target and target.kind in ("npc", "enemy"):
                return self.do_give(a)
            unknown = self.unknown_words(a)
            self.say(f"У вас нет «{' '.join(unknown)}»." if unknown else "Что именно? Загляните в инвентарь.")
            return False
        self.remember(ent)
        if ent.id == "amulet" and (target and target.id == "altar" or self.room_id == "chapel"):
            return self.victory()
        if target and target.kind in ("npc", "enemy"):
            return self.do_give(a)
        if target and target.id == "chest" and self.flags.get("chest_open"):
            self.say(f"Вы кладёте {ent.acc} в сундук… а потом, подумав, забираете обратно. Мало ли.")
            return False
        self.p["inventory"].remove(ent.id)
        self.rs["items"].append(ent.id)
        if ent.id == "torch" and "torch" not in self.p["inventory"]:
            self.flags.pop("torch_lit", None)
        self.say(f"Вы оставляете {ent.acc} здесь.")
        return True

    def do_equip(self, a: Action) -> bool:
        ent = self.resolve(a, kinds=("inv",))
        if ent and ent.id == "ring":
            self.say("Кольцо защиты уже у вас на пальце.")
        elif ent:
            self.say(f"{ent.name} — не то, что надевают.")
        else:
            self.say(f"Вы проверяете {self.p['weapon']['name'].lower()} и поправляете снаряжение. Готовы ко всему.")
        return False

    def do_use(self, a: Action) -> bool:
        ent = self.resolve(a, kinds=("inv", "feature", "item"))
        if ent is None:
            unknown = self.unknown_words(a)
            self.say(f"У вас нет «{' '.join(unknown)}»." if unknown else "Что именно использовать?")
            return False
        self.remember(ent)
        if ent.kind == "item":
            self.say(f"Сначала нужно взять {ent.acc}.")
            return False
        if ent.kind == "feature":
            return self.use_feature(ent, a)
        kind = ent.data["kind"]
        if kind in ("potion", "drink"):
            return self.drink(ent.id)
        if kind == "light":
            return self.light_torch()
        if kind == "food":
            return self.eat(ent.id)
        if kind == "key":
            return self.do_open(a)
        if kind == "readable":
            self.describe_entity(ent)
            return False
        if ent.id == "amulet":
            if self.room_id == "chapel":
                return self.victory()
            self.say("Амулет теплеет в ладони, словно тянется на юг, к деревенской часовне. Его место — на алтаре.")
            return False
        if ent.id == "rope":
            if self.room_id == "lake" and self.rs["hidden"]:
                return self.do_search(a)
            self.say("Вы разматываете верёвку, но привязать её здесь не к чему. Сматываете обратно.")
            return False
        if ent.id == "ring":
            self.say("Кольцо уже на пальце и защищает вас.")
            return False
        self.say(f"Вы вертите {ent.acc} в руках, но не придумываете, как это применить здесь.")
        return False

    def use_feature(self, ent: Ent, a: Action) -> bool:
        if ent.id in ("well", "water"):
            return self.do_search(a)
        if ent.id == "altar":
            if "amulet" in self.p["inventory"]:
                return self.victory()
            return self.do_pray(a)
        if ent.id == "hearth":
            return self.light_torch()
        if ent.id in ("chest", "lair_door"):
            return self.do_open(a)
        if ent.id == "board":
            self.describe_entity(ent)
            return False
        if ent.id == "forge":
            self.say("Борин рявкает: «Не трожь горн! Хочешь заточку — плати пять монет».")
            return False
        self.say(f"Вы трогаете {ent.acc.lower()}. Ничего не происходит.")
        return False

    def do_drink(self, a: Action) -> bool:
        ent = self.resolve(a, kinds=("inv", "feature", "shop"))
        if ent and ent.kind == "inv" and ent.data["kind"] in ("potion", "drink"):
            return self.drink(ent.id)
        if ent and ent.kind == "shop" and ent.id == "ale":
            return self.buy("ale", 1) and self.drink("ale")
        if ent and ent.kind == "feature" and ent.id in ("water", "well"):
            self.say("Вода ледяная и отдаёт железом. Вы утоляете жажду.")
            return True
        if ent is None and not self.unknown_words(a):
            if "potion" in self.p["inventory"]:
                return self.drink("potion")
            if "ale" in self.p["inventory"]:
                return self.drink("ale")
            if self.shop_here():
                return self.buy("ale", 1) and self.drink("ale")
        what = " ".join(self.unknown_words(a)) or "нечего"
        self.say(f"Выпить {what}? У вас ничего такого нет." if what != "нечего" else "Пить нечего.")
        return False

    def drink(self, iid: str) -> bool:
        if iid == "potion" and self.p["hp"] >= self.p["max_hp"]:
            self.say("Вы полны сил — зелье лучше приберечь для боя.")
            return False
        self.p["inventory"].remove(iid)
        if iid == "potion":
            heal, _ = dice.roll(ITEMS["potion"]["heal"], self.rng)
            got = self.heal(heal)
            self.say(f"Вы залпом выпиваете зелье. Тепло разливается по телу: +{got} здоровья ({self.p['hp']}/{self.p['max_hp']}).")
        else:
            got = self.heal(1)
            self.say("Вы осушаете кружку эля. В голове приятно шумит, а в сердце — отвага." + (f" (+{got} здоровья)" if got else ""))
        return True

    def heal(self, amount: int) -> int:
        before = self.p["hp"]
        self.p["hp"] = min(self.p["max_hp"], self.p["hp"] + amount)
        return self.p["hp"] - before

    def do_eat(self, a: Action) -> bool:
        ent = self.resolve(a, kinds=("inv", "item"))
        if ent and ent.kind == "item":
            self.rs["items"].remove(ent.id)
            self.p["inventory"].append(ent.id)
            ent = Ent("inv", ent.id, ent.data)
        if ent and ent.data.get("kind") == "food":
            return self.eat(ent.id)
        if ent and ent.data.get("kind") in ("potion", "drink"):
            return self.drink(ent.id)
        if ent:
            self.say(f"Вы пробуете {ent.acc} на зуб. Невкусно и непитательно.")
            return False
        if self.room_id == "tavern" and not self.unknown_words(a):
            if self.p["gold"] >= 1:
                self.p["gold"] -= 1
                got = self.heal(2)
                self.say(f"Марта ставит перед вами миску горячей похлёбки (1 золотой). Вкусно! (+{got} здоровья)")
                return True
            self.say("«Похлёбка — один золотой», — говорит Марта. У вас нет ни монеты.")
            return False
        unknown = self.unknown_words(a)
        if unknown:
            self.say(f"Вы примериваетесь откусить «{' '.join(unknown)}»… Нет, это несъедобно. Да и зубы жалко.")
            return False
        self.say("Вы жуёте сухарь из кармана. Голод отступает, но героизма не прибавляется.")
        return True

    def eat(self, iid: str) -> bool:
        self.p["inventory"].remove(iid)
        self.say("Вы съедаете светящийся гриб. Во рту — вкус мела и мяты…")
        ok, _ = self.check("con", 10, label="Телосложения")
        if ok:
            got = self.heal(dice.roll("1d6", self.rng)[0])
            self.say(f"По телу разливается бодрость! (+{got} здоровья)")
        else:
            self.say("Живот скручивает спазм. Зря вы это.")
            self.damage_player(dice.roll("1d4", self.rng)[0], "отравление", min_hp=1)
        return True

    def light_torch(self) -> bool:
        if "torch" not in self.p["inventory"]:
            if self.is_mage():
                self.say("Факела у вас нет — но вы же маг! Попробуйте заклинание «свет».")
            else:
                self.say("Зажигать нечего. Факел можно купить у Марты в таверне.")
            return False
        if self.flags.get("torch_lit"):
            self.say("Факел уже горит, разбрасывая рыжие отсветы.")
            return False
        self.flags["torch_lit"] = True
        self.say("Вы чиркаете огнивом. Пакля вспыхивает, и факел горит ровным, тёплым пламенем.")
        return True

    def do_light(self, a: Action) -> bool:
        target = self.resolve(a, kinds=("enemy", "npc", "feature"))
        if target and target.kind == "enemy":
            if not self.flags.get("torch_lit") and not self.is_mage():
                self.light_torch()
            return self.attack(target.id, a, fire=True)
        if target and target.kind == "npc":
            self.say(f"{target.name} в ужасе отскакивает: «Ты что, рехнулся?!» Пожалуй, поджигать людей — плохая идея.")
            return False
        if target and target.id not in ("hearth",) and target.kind == "feature":
            self.say(f"{target.name} не хочет загораться — лишь чадит и дымит.")
            return True
        if self.is_mage() and "torch" not in self.p["inventory"]:
            return self.cast_light()
        return self.light_torch()

    # ------------------------------------------------------------------ замки
    def do_open(self, a: Action) -> bool:
        features = self.room.get("features", {})
        lockables = [f for f in ("chest", "lair_door") if f in features]
        ent = self.resolve(a, kinds=("feature",))
        fid = ent.id if ent and ent.id in lockables else (lockables[0] if len(lockables) == 1 and not ent else None)
        if fid is None:
            if ent:
                self.say(f"{ent.name} — тут нечего открывать.")
            elif has_any(a.tokens, ["двер"]):
                self.say("Дверь здесь не заперта — просто идите, куда нужно.")
            else:
                unknown = self.unknown_words(a)
                self.say(f"Здесь нет «{' '.join(unknown)}», который можно открыть." if unknown else "Здесь нечего открывать.")
            return False
        if len(lockables) > 1 and not ent:
            fid = "lair_door" if has_any(a.tokens, ["двер"]) else "chest"
        f = features[fid]
        self.remember(Ent("feature", fid, f))
        if self.flags.get(f"{fid}_open"):
            self.say(f"{f['name']} уже открыт{'а' if fid == 'lair_door' else ''}.")
            return False
        key = next((i for i in self.p["inventory"] if ITEMS[i].get("opens") == fid), None)
        wants_force = has_any(a.tokens, FORCE_WORDS)
        wants_pick = has_any(a.tokens, PICK_WORDS)
        if key and not wants_force and not wants_pick:
            self.say(f"{ITEMS[key]['name']} входит в замок как родной. Щёлк!")
            return self.unlock(fid)
        if wants_force:
            dc = f.get("force_dc", 15)
            self.say("Вы разбегаетесь и бьёте плечом!")
            ok, nat = self.check("str", dc, label="Силы (выбить)", proficient=self.p["cls"] == "warrior")
            if ok:
                self.say("С треском замок поддаётся!")
                return self.unlock(fid)
            self.say("Только ушибли плечо. Замок держится.")
            if nat == 1:
                self.damage_player(1, "ушиб")
            return True
        if wants_pick or self.p["cls"] == "rogue":
            dc = f.get("lockpick_dc", 13)
            self.say("Вы склоняетесь над замком и осторожно ковыряете механизм.")
            ok, _ = self.check("dex", dc, label="Ловкости (взлом)", proficient=self.p["cls"] == "rogue")
            if ok:
                self.say("Тихий щелчок — замок открыт.")
                return self.unlock(fid)
            self.say("Механизм не поддаётся. Можно попробовать ещё раз.")
            return True
        need = "ключ" if fid == "chest" else "серебряный ключ"
        self.say(f"{f['name']} заперт{'а' if fid == 'lair_door' else ''}. Нужен {need} — или ловкие руки, или крепкое плечо.")
        return False

    def unlock(self, fid: str) -> bool:
        self.flags[f"{fid}_open"] = True
        if fid == "chest":
            f = self.room["features"]["chest"]
            for i in f["contains"]:
                self.add_item(i)
            self.p["gold"] += f["gold"]
            self.say(f"Крышка откидывается. Внутри: {self.item_list(f['contains'])} и {f['gold']} золотых. Вы всё забираете.")
        else:
            self.say("Дубовая дверь со скрипом отворяется. Из-за неё тянет запахом шкур и дыма.")
        return True

    # ------------------------------------------------------------------ общение
    def pick_listener(self, a: Action, allow_enemies: bool = True) -> Ent | None:
        ent = self.resolve(a, kinds=("npc", "enemy") if allow_enemies else ("npc",))
        if ent:
            return ent
        lt = self.s.get("last_target")
        if lt and lt[0] in ("npc", "enemy"):
            for e in self.entities():
                if e.id == lt[1] and e.kind == lt[0]:
                    return e
        npcs = self.npcs_here()
        if len(npcs) == 1:
            return Ent("npc", npcs[0], NPCS[npcs[0]])
        enemies = self.enemies_here()
        if allow_enemies and len(enemies) >= 1:
            return Ent("enemy", enemies[0], ENEMIES[enemies[0]])
        return None

    def do_talk(self, a: Action) -> bool:
        ent = self.pick_listener(a)
        if ent is None:
            words = " ".join(self.unknown_words(a))
            if words:
                self.say(f"Вы говорите в пустоту: «{words}». Только эхо отвечает вам.")
            else:
                self.say("Вокруг никого. Разговаривать не с кем, разве что с самим собой.")
            return False
        self.remember(ent)
        if ent.kind == "enemy":
            return self.talk_enemy(ent, a)
        npc = ent.data
        topic_tokens = a.rest_tokens
        for patterns, reply, effect in npc["topics"]:
            if has_any(topic_tokens, patterns):
                self.say(f"{npc['name']}: {reply}")
                if effect:
                    self.flags[effect] = True
                if ent.id == "borin" and self.gold_mentioned(a):
                    return self.do_give(a)
                return True
        if ent.id not in self.s["npc_talked"]:
            self.s["npc_talked"].append(ent.id)
            self.say(f"{npc['name']}: {npc['greeting']}")
        else:
            words = self.unknown_words(a)
            if words:
                self.say(f"{npc['name']} задумывается над вашими словами о «{' '.join(words)}» и пожимает плечами: «Тут я тебе не помощник. Спроси о чём-нибудь другом»." )
            else:
                self.say(f"{npc['name']}: «Ну? Что ещё хочешь узнать?»")
        return True

    def talk_enemy(self, ent: Ent, a: Action) -> bool:
        st = self.s["enemies"][ent.id]
        if ent.id == "sentry":
            if st["state"] == "bribed":
                self.say("Гоблин звенит монетами в кулаке: «Иди-иди, я тебя не видел».")
            elif st["state"] == "hostile":
                self.say("«Поздно болтать!» — визжит гоблин и тычет копьём.")
            else:
                self.say(ENEMIES["sentry"]["talk"])
                if has_any(a.tokens, ["пропуст", "пройт", "пройд", "пусти", "дорог"]):
                    self.say("«Пять монет — и я смотрю в другую сторону», — шепчет гоблин.")
            return True
        if ent.id == "chief" and has_any(a.tokens, ["амулет", "отда", "верни", "сдава", "сдай"]):
            self.say("«Амулет? Отдать?» — Гракк хохочет. — «Убеди меня, человечек… или напугай. Хотя вряд ли сможешь!»")
            return True
        self.say(ent.data["talk"])
        return True

    def social_target(self, a: Action) -> Ent | None:
        ent = self.pick_listener(a)
        if ent is None:
            self.say("Вокруг ни души — ваши слова уносит ветер.")
        else:
            self.remember(ent)
        return ent

    def do_persuade(self, a: Action) -> bool:
        ent = self.social_target(a)
        if ent is None:
            return False
        if ent.kind == "npc":
            if ent.id == "marta" and not self.flags.get("discount"):
                self.say("Вы рассыпаетесь в комплиментах стряпне Марты и намекаете на скидку.")
                ok, _ = self.check("cha", 12, label="Харизмы (убеждение)", proficient=self.p["cls"] == "rogue")
                if ok:
                    self.flags["discount"] = True
                    self.say("Марта смеётся: «Ох и язык у тебя! Ладно, всё со скидкой в два золотых»." )
                else:
                    self.say("«Лесть не принимаю — только золото», — фыркает Марта.")
                return True
            self.say(f"{ent.name} внимательно выслушивает: «Я и так на твоей стороне, дружище»." )
            return True
        st = self.s["enemies"][ent.id]
        dc = ent.data.get("persuade_dc")
        if not dc:
            self.say(f"{ent.name} не понимает слов — только силу.")
            return True
        if st["state"] in ("bribed", "friendly"):
            self.say(f"{ent.name} и так не против.")
            return False
        self.say(f"Вы пытаетесь договориться с {'гоблином' if ent.id == 'sentry' else 'вождём'}.")
        ok, nat = self.check("cha", dc, label="Харизмы (убеждение)", proficient=self.p["cls"] == "rogue")
        if ok:
            if ent.id == "sentry":
                st["state"] = "friendly"
                self.say("Гоблин чешет шлем: «Ну… раз ты от самого вождя… проходи». Он отступает в сторону.")
            else:
                self.surrender_amulet("Гракк долго молчит, потом срывает амулет с шеи: «Забирай свою светяшку. Гракку не нужна война с вашими жрецами»." )
            return True
        if ent.id == "sentry" and nat <= 5 or st["state"] == "hostile":
            st["state"] = "hostile"
            self.say(f"«Врёшь!» — {ent.name} бросается в атаку!")
        else:
            self.say(f"{ent.name} качает головой. Вас не слушают.")
        return True

    def do_intimidate(self, a: Action) -> bool:
        ent = self.social_target(a)
        if ent is None:
            return False
        if ent.kind == "npc":
            self.say(f"Вы грозно нависаете над {ent.data.get('dat', ent.name)}. В ответ получаете такой взгляд, что становится неловко.")
            return True
        st = self.s["enemies"][ent.id]
        fire = self.flags.get("torch_lit") or self.is_mage() or has_any(a.tokens, FIRE_WORDS)
        dc = ent.data.get("intimidate_dc", 13)
        if ENEMIES[ent.id].get("afraid_of_fire") and fire:
            dc -= 5
            self.say("Вы взмахиваете огнём перед мордой врага!")
        else:
            self.say(f"Вы грозно надвигаетесь на {ent.acc}.")
        ability = "str" if mod(self.p, "str") > mod(self.p, "cha") else "cha"
        ok, _ = self.check(ability, dc, label=f"{ABILITY_GEN[ability]} (запугивание)")
        if ok:
            if ent.id == "chief":
                self.surrender_amulet("Гракк съёживается на троне: «Не жги! Не жги Гракка! Бери, бери амулет!» — и швыряет его вам.")
            else:
                st["state"] = "gone"
                self.gain_xp(ENEMIES[ent.id]["xp"] // 2)
                self.say(f"{ent.name} в ужасе удирает прочь!")
            return True
        st["state"] = "hostile"
        self.say(f"{ent.name} не впечатлён — и переходит в нападение!")
        return True

    def surrender_amulet(self, text: str) -> None:
        st = self.s["enemies"]["chief"]
        st["state"] = "friendly"
        self.say(text)
        if "amulet" not in self.p["inventory"]:
            self.add_item("amulet")
            self.say("Вы получаете Амулет Рассвета!")
        self.gain_xp(ENEMIES["chief"]["xp"])

    def do_bribe(self, a: Action) -> bool:
        return self.do_give(a, bribe=True)

    def do_give(self, a: Action, bribe: bool = False) -> bool:
        ent = self.pick_listener(a)
        item = self.resolve(a, kinds=("inv",))
        gold = self.gold_mentioned(a) or bribe or (item is None and self.number_in(a) is not None)
        if ent is None:
            self.say("Здесь некому что-либо отдавать.")
            return False
        self.remember(ent)
        if gold and not item:
            amount = self.number_in(a)
            if amount is None:
                amount = ENEMIES.get(ent.id, {}).get("bribe_cost", 5)
            if self.p["gold"] < amount:
                self.say(f"У вас всего {self.p['gold']} золотых.")
                return False
            return self.give_gold(ent, amount)
        if item is None:
            unknown = self.unknown_words(a)
            self.say(f"У вас нет «{' '.join(unknown)}»." if unknown else f"Что вы хотите дать {ent.data.get('dat', ent.name)}?")
            return False
        if item.id == "amulet" and ent.id == "anselm":
            return self.victory()
        if ent.kind == "enemy":
            if ent.id == "wolf" and item.data["kind"] == "food":
                self.p["inventory"].remove(item.id)
                self.s["enemies"]["wolf"]["state"] = "gone"
                self.say("Волк настороженно обнюхивает гриб, хватает его и убегает в чащу. Странный зверь.")
                self.gain_xp(25)
                return True
            self.say(f"{ent.name} выбивает {item.acc} у вас из рук и рычит. Подарки не помогут.")
            return True
        self.say(f"{ent.name} качает головой: «Оставь себе, тебе нужнее»." )
        return False

    def give_gold(self, ent: Ent, amount: int) -> bool:
        word = plural_ru(amount, "монету", "монеты", "монет")
        if ent.id == "sentry":
            st = self.s["enemies"]["sentry"]
            if st["state"] == "hostile":
                self.say("Поздно откупаться — гоблин уже в ярости!")
                return True
            cost = ENEMIES["sentry"]["bribe_cost"]
            if amount < cost:
                self.say(f"Гоблин пробует монеты на зуб: «Мало! Пять, не меньше!» — и всё равно прячет их.")
                self.p["gold"] -= amount
                return True
            self.p["gold"] -= amount
            st["state"] = "bribed"
            self.say(f"Вы бросаете гоблину {amount} {word}. Он ловит их на лету и отходит в сторону: «Проходи, проходи. Я ничего не видел».")
            return True
        if ent.id == "chief":
            self.say("Гракк сгребает ваши деньги лапищей: «Спасибо! Но амулет всё равно мой». Вы недосчитались монет.")
            self.p["gold"] -= amount
            return True
        if ent.id == "borin":
            if self.p["weapon_bonus"]:
                self.say("«Я его уже наточил — острее не бывает», — Борин отмахивается от монет.")
                return False
            if amount < 5:
                self.say("«Пять монет, я сказал», — ворчит Борин.")
                return False
            self.p["gold"] -= 5
            self.p["weapon_bonus"] = 1
            self.say(f"Борин берёт {self.p['weapon']['name'].lower()} и пару минут колдует у точильного камня. Искры летят! (+1 к урону)")
            return True
        if ent.id == "marta":
            if amount >= 5:
                self.p["gold"] -= 5
                return self.full_rest("Марта провожает вас в маленькую комнату под крышей. Вы спите как убитый.")
            self.p["gold"] -= amount
            self.say(f"Марта прячет {amount} {word} в фартук: «Спасибо, золотце. Вот тебе за это слушок: часовой у пещеры жаден до денег»." )
            return True
        if ent.kind == "enemy":
            self.say(f"{ent.name} не понимает, что такое деньги.")
            return False
        self.p["gold"] -= amount
        self.say(f"{ent.name} принимает {amount} {word} и благодарит вас за щедрость.")
        return True

    def do_buy(self, a: Action) -> bool:
        shop = self.shop_here()
        if not shop:
            self.say("Здесь никто ничего не продаёт.")
            return False
        nid, goods = shop
        if has_any(a.tokens, ["комнат", "ночлег", "кроват", "постел"]):
            return self.do_rest(a)
        wanted = [i for i in goods if has_any(a.rest_tokens, ITEMS[i]["aliases"])]
        if not wanted:
            prices = ", ".join(f"{ITEMS[i]['name']} — {p}" for i, p in goods.items())
            self.say(f"{NPCS[nid]['name']}: «Что берёшь? У меня есть: {prices} золотых»." )
            return False
        count = self.number_in(a) or 1 if len(wanted) == 1 else 1
        bought = False
        for iid in wanted:
            bought = self.buy(iid, count) or bought
        return bought

    def buy(self, iid: str, count: int = 1) -> bool:
        shop = self.shop_here()
        if not shop:
            return False
        price = shop[1][iid]
        if self.flags.get("discount"):
            price = max(1, price - 2) if price > 2 else price
        total = price * count
        if self.p["gold"] < total:
            self.say(f"Не хватает денег: {ITEMS[iid]['name']} ×{count} стоит {total}, а у вас {self.p['gold']}.")
            return False
        self.p["gold"] -= total
        for _ in range(count):
            self.p["inventory"].append(iid)
        extra = f" ×{count}" if count > 1 else ""
        self.say(f"Вы покупаете: {ITEMS[iid]['name']}{extra} за {total} {plural_ru(total, 'золотой', 'золотых', 'золотых')}. Осталось: {self.p['gold']}.")
        return True

    # ------------------------------------------------------------------ отдых, молитва
    def do_rest(self, a: Action) -> bool:
        if self.enemies_here(hostile_only=True):
            self.say("Отдыхать посреди боя? Враг такой подарок не упустит!")
            return True
        if self.room_id == "tavern":
            if self.p["gold"] >= 5:
                self.p["gold"] -= 5
                return self.full_rest("Вы снимаете комнату за 5 золотых. Мягкая постель, тишина — и утро встречает вас бодрым.")
            got = self.heal(2)
            self.say(f"Денег на комнату нет, и Марта разрешает подремать на лавке у очага. (+{got} здоровья)")
            return True
        if self.p["hit_dice"] <= 0:
            self.say("Вы присаживаетесь передохнуть, но толком восстановиться не выходит. Нужен нормальный ночлег (в таверне).")
            return True
        self.p["hit_dice"] -= 1
        roll, _ = dice.roll("1d8", self.rng)
        got = self.heal(max(1, roll + mod(self.p, "con")))
        self.say(f"Вы делаете короткий привал, перевязываете раны и переводите дух. (+{got} здоровья, {self.p['hp']}/{self.p['max_hp']})")
        return True

    def full_rest(self, text: str) -> bool:
        self.p["hp"] = self.p["max_hp"]
        self.p["spell_slots"] = self.p["max_spell_slots"]
        self.p["hit_dice"] = 2
        self.say(text, f"Здоровье восстановлено: {self.p['hp']}/{self.p['max_hp']}.")
        return True

    def do_pray(self, a: Action) -> bool:
        if self.room_id == "chapel":
            if "amulet" in self.p["inventory"]:
                self.say("Амулет в вашей руке вспыхивает. Кажется, он просится на алтарь.")
                return False
            if not self.flags.get("blessed"):
                self.flags["blessed"] = True
                self.p["hp"] = self.p["max_hp"]
                self.say("Вы преклоняете колени у алтаря. Луч солнца касается вашего лица, и усталость уходит.",
                         "Брат Ансельм кладёт руку вам на плечо: «Свет с тобой». (Здоровье восстановлено, +1 к атакам)")
            else:
                self.say("Вы молитесь в тишине часовни. На душе спокойно.")
            return True
        if self.flags.get(f"prayed_{self.room_id}"):
            self.say("Вы шепчете молитву. Небеса, кажется, вас уже услышали.")
            return True
        self.flags[f"prayed_{self.room_id}"] = True
        self.say("Вы шепчете молитву Рассвету.")
        ok, _ = self.check("wis", 13, label="Мудрости (молитва)")
        if ok:
            got = self.heal(dice.roll("1d4", self.rng)[0])
            self.say(f"Вы чувствуете тёплое прикосновение света. (+{got} здоровья)")
        else:
            self.say("Боги молчат. Но хоть на душе стало чуть легче.")
        return True

    def do_wait(self, a: Action) -> bool:
        if self.enemies_here(hostile_only=True):
            self.say("Вы выжидаете, не сводя глаз с противника…")
        elif self.room_id == "cave_entrance" and self.s["enemies"]["sentry"]["state"] == "wary":
            self.say("Вы стоите и ждёте. Гоблин-часовой нервно переминается и косится на вас.")
        else:
            self.say(f"Вы ждёте. {self.room['listen']}")
        return True

    # ------------------------------------------------------------------ поиск и скрытность
    def do_search(self, a: Action) -> bool:
        ent = self.resolve(a, kinds=("npc", "enemy"))
        if ent and ent.kind == "npc":
            self.say(f"Обыскивать {ent.acc}? {ent.name} смотрит так, что вы сразу передумываете.")
            return False
        if self.enemies_here(hostile_only=True):
            self.say("Не до поисков — на вас нападают!")
            return True
        if not self.rs["hidden"]:
            self.say("Вы тщательно всё обшариваете, но ничего нового не находите.")
            return True
        idx = self.rs["hidden"][0]
        h = self.room["hidden"][idx]
        if h.get("rope") and "rope" in self.p["inventory"]:
            self.say("Вы обвязываетесь верёвкой, крепите её к камню и спокойно ныряете.")
            ok = True
        else:
            ability = "str" if h.get("rope") else "wis"
            label = "Силы (нырнуть в ледяную воду)" if h.get("rope") else "Мудрости (внимательность)"
            ok, nat = self.check(ability, h["dc"], label=label)
            if not ok and h.get("rope"):
                self.say("Ледяная вода обжигает, вы выныриваете, отплёвываясь. Не достали. (С верёвкой было бы проще.)")
                if nat == 1:
                    self.damage_player(2, "холод", min_hp=1)
                return True
        if not ok:
            self.say("Вы ничего не находите… но, может, стоит поискать ещё раз.")
            return True
        self.rs["hidden"].remove(idx)
        self.say(h["text"])
        if "item" in h:
            self.add_item(h["item"])
        if "gold" in h:
            self.p["gold"] += h["gold"]
            self.say(f"+{h['gold']} золотых.")
        if h.get("spawn"):
            eid = h["spawn"]
            self.s["enemies"][eid]["room"] = self.room_id
            self.s["enemies"][eid]["state"] = "hostile"
            self.say(f"⚔ Вода вскипает! Из глубины поднимается {ENEMIES[eid]['name']}!")
            self._arrived = True
        return True

    def do_stealth(self, a: Action) -> bool:
        rogue = self.p["cls"] == "rogue"
        sentry = self.s["enemies"]["sentry"]
        if self.room_id == "cave_entrance" and sentry["state"] == "wary" and sentry["room"] == "cave_entrance":
            if not self.has_light():
                self.say("Прокрасться можно — но куда? Внутри пещеры тьма, а зажечь свет — значит выдать себя. Сначала позаботьтесь о свете.")
                return False
            self.say("Вы вжимаетесь в скалу и крадётесь к входу, пока гоблин ковыряет в носу…")
            ok, _ = self.check("dex", 13, label="Ловкости (скрытность)", advantage=rogue, proficient=rogue)
            if ok:
                self.say("Часовой ничего не заметил!")
                self.s["prev_room"] = self.room_id
                self.s["room"] = "cave_hall"
                self.describe_room()
                if self.enemies_here(hostile_only=True):
                    self.say("Но здесь вас уже ждут…")
                self._arrived = True
                return True
            sentry["state"] = "hostile"
            self.say("Под ногой хрустит кость. «Шпион!» — визжит гоблин.")
            return True
        hostile = self.enemies_here(hostile_only=True)
        if hostile:
            self.say("Вы ныряете в тень, пытаясь скрыться от врага.")
            ok, nat = self.check("dex", 12, label="Ловкости (скрытность)", advantage=rogue, proficient=rogue)
            if ok:
                self.flags["hidden"] = nat + mod(self.p, "dex") + (PROFICIENCY if rogue else 0)
                self.say("Враг теряет вас из виду. Следующий удар будет внезапным!")
            else:
                self.say("Спрятаться не вышло — вас прекрасно видно.")
            return True
        direction = detect_direction(a.tokens)
        target, _ = self.find_exit(a)
        if target:
            self.say("Вы бесшумно крадётесь вперёд.")
            return self.go(target, direction)
        self.say("Вы крадётесь на цыпочках. Вокруг никого — но навык не пропьёшь.")
        return True

    # ------------------------------------------------------------------ бой
    def do_attack(self, a: Action) -> bool:
        ent = self.resolve(a, kinds=("enemy", "npc", "feature"), prefer=("enemy", "npc", "feature"))
        if ent is None:
            enemies = self.enemies_here()
            lt = self.s.get("last_target")
            if lt and lt[0] == "enemy" and lt[1] in enemies:
                ent = Ent("enemy", lt[1], ENEMIES[lt[1]])
            elif enemies:
                hostile = self.enemies_here(hostile_only=True) or enemies
                ent = Ent("enemy", hostile[0], ENEMIES[hostile[0]])
        if ent is None:
            for eid, st in self.s["enemies"].items():
                if st["room"] == self.room_id and st["state"] == "dead" and has_any(a.rest_tokens, ENEMIES[eid]["aliases"]):
                    self.say(f"{ENEMIES[eid]['name']} уже повержен. Бить лежачего — не по-геройски.")
                    return False
            unknown = self.unknown_words(a)
            if unknown:
                self.say(f"Вы примеряетесь ударить «{' '.join(unknown)}», но такого здесь нет. Вы рассекаете воздух.")
            else:
                self.say(f"Вы лихо рассекаете воздух — {self.p['weapon']['name'].lower()} свистит. Противников рядом нет.")
            return False
        self.remember(ent)
        if ent.kind == "npc":
            return self.attack_npc(ent)
        if ent.kind == "feature":
            if ent.id in ("chest", "lair_door"):
                a.tokens.append("выбить")
                return self.do_open(a)
            self.say(f"Вы со всей силы бьёте {ent.acc.lower()}. Больно и бессмысленно.")
            self.damage_player(1, "ушиб", min_hp=1)
            return True
        fire = has_any(a.tokens, ["факел", "огн", "огон", "плам", "подж"]) and self.flags.get("torch_lit")
        return self.attack(ent.id, a, fire=bool(fire))

    def attack_npc(self, ent: Ent) -> bool:
        if ent.id == "marta":
            self.say("Вы замахиваетесь на Марту — и тут же получаете половником по лбу. «Ещё раз — и вылетишь на улицу!»")
            self.damage_player(1, "половник", min_hp=1)
        elif ent.id == "borin":
            self.say("Борин перехватывает ваш удар мозолистой лапищей и отталкивает так, что вы садитесь на землю. «Остынь, малец»." )
            self.damage_player(2, "дварфийская оплеуха", min_hp=1)
        else:
            self.say("Брат Ансельм лишь печально смотрит на вас. Рука сама опускается. Вам становится стыдно.")
        return True

    def attack(self, eid: str, a: Action | None = None, fire: bool = False) -> bool:
        e = ENEMIES[eid]
        st = self.s["enemies"][eid]
        surprised = st["state"] != "hostile"
        hidden = "hidden" in self.flags
        self.flags.pop("hidden", None)
        if st["state"] in ("bribed", "friendly", "wary"):
            self.say(f"{e['name']} не ожидал нападения!")
        st["state"] = "hostile"
        w = self.p["weapon"]
        stat = w["stat"]
        name = w["name"]
        dmg_dice = w["dice"]
        if fire and "torch" in self.p["inventory"] and self.flags.get("torch_lit"):
            name, dmg_dice, stat = "Горящий факел", "1d6", "str" if mod(self.p, "str") >= mod(self.p, "dex") else "dex"
        elif fire and self.is_mage():
            return self.cast_firebolt(eid)
        advantage = surprised or hidden
        nat = dice.d20(self.rng, advantage=advantage)
        bonus = mod(self.p, stat) + PROFICIENCY + (1 if self.flags.get("blessed") else 0)
        total = nat + bonus
        ac = e["ac"]
        hit = (total >= ac or nat == 20) and nat != 1
        adv = " с преимуществом" if advantage else ""
        if not hit:
            self.say(f"  [Атака{adv} ({name}): {nat}{signed(bonus)} = {total} против КД {ac} — промах]")
            self.say("Вы оступаетесь и едва не роняете оружие!" if nat == 1 else f"{e['name']} уворачивается от удара.")
            return True
        crit = nat == 20
        dmg, _ = dice.roll(dmg_dice, self.rng, crit=crit)
        dmg += mod(self.p, stat) + (self.p["weapon_bonus"] if name == w["name"] else 0)
        extra = ""
        if self.p["cls"] == "rogue" and advantage:
            sneak, _ = dice.roll("1d6", self.rng, crit=crit)
            dmg += sneak
            extra = f", скрытая атака +{sneak}"
        dmg = max(1, dmg)
        tag = "КРИТ! " if crit else ""
        self.say(f"  [Атака{adv} ({name}): {nat}{signed(bonus)} = {total} против КД {ac} — {tag}попадание, урон {dmg}{extra}]")
        verbs = ["Удар приходится точно в цель!", "Вы попадаете!", "Сталь находит брешь в защите!"]
        if crit:
            self.say("Сокрушительный удар!")
        else:
            self.say(self.rng.choice(verbs) if name != "Горящий факел" else "Пламя опаляет врага!")
        self.damage_enemy(eid, dmg)
        if name == "Горящий факел" and e.get("afraid_of_fire") and st["state"] == "hostile" and eid == "wolf":
            st["state"] = "gone"
            self.say("Волк взвизгивает от огня и удирает в чащу, поджав хвост!")
            self.gain_xp(e["xp"] // 2)
        return True

    def damage_enemy(self, eid: str, dmg: int) -> None:
        st = self.s["enemies"][eid]
        st["hp"] -= dmg
        e = ENEMIES[eid]
        if st["hp"] <= 0:
            st["state"] = "dead"
            st["hp"] = 0
            self.say(f"☠ {e['name']} повержен!")
            if e.get("gold"):
                self.p["gold"] += e["gold"]
                self.say(f"Вы находите при нём {e['gold']} золотых.")
            if e.get("loot"):
                self.rs["items"].extend(e["loot"])
                self.say(f"На земле остаётся: {self.item_list(e['loot'])}.")
            self.gain_xp(e["xp"])
        else:
            self.say(f"{e['name']} {self.health_word(eid)}.")

    def enemy_turn(self) -> None:
        if self.flags.pop("distracted", None):
            if self.enemies_here(hostile_only=True):
                self.say("Враг так ошарашен, что упускает момент для удара.")
            return
        for eid in self.enemies_here(hostile_only=True):
            if "hidden" in self.flags:
                spot = dice.d20(self.rng) + 1
                if spot < self.flags["hidden"]:
                    self.say(f"{ENEMIES[eid]['name']} озирается, но не видит вас.")
                    continue
                self.flags.pop("hidden", None)
                self.say(f"{ENEMIES[eid]['name']} замечает вас в тени!")
            self.enemy_attack(eid)
            if self.over:
                return

    def enemy_attack(self, eid: str) -> None:
        e = ENEMIES[eid]
        nat = dice.d20(self.rng)
        total = nat + e["attack"]
        ac = armor_class(self.p)
        verb = self.rng.choice(e["attack_text"])
        if (total >= ac or nat == 20) and nat != 1:
            dmg, _ = dice.roll(e["damage"], self.rng, crit=nat == 20)
            crit = " КРИТ!" if nat == 20 else ""
            self.say(f"{e['name']} {verb}!  [{nat}{signed(e['attack'])} = {total} против вашего КД {ac} —{crit} урон {dmg}]")
            self.damage_player(dmg, e["name"])
        else:
            self.say(f"{e['name']} {verb}, но вы уходите от удара.  [{nat}{signed(e['attack'])} = {total} против КД {ac}]")

    def damage_player(self, dmg: int, source: str, min_hp: int = 0) -> None:
        self.p["hp"] = max(min_hp, self.p["hp"] - dmg)
        if self.p["hp"] <= 0:
            self.say(f"  (−{dmg} здоровья: {source}.) Вы падаете без сознания на грани смерти…")
            nat = dice.d20(self.rng)
            if nat >= 10:
                self.p["hp"] = dice.roll("1d4", self.rng)[0] if nat == 20 else 1
                self.say(f"  [Спасбросок от смерти: {nat} против 10 — успех]",
                         f"Каким-то чудом вы удерживаете сознание и поднимаетесь. Здоровье: {self.p['hp']}/{self.p['max_hp']}.")
                return
            self.say(f"  [Спасбросок от смерти: {nat} против 10 — провал]", "", DEATH_TEXT)
            self.over = True
            self.result = "dead"
        else:
            self.say(f"  (−{dmg} здоровья: {source}. Осталось {self.p['hp']}/{self.p['max_hp']})")
            if self.p["hp"] <= self.p["max_hp"] // 3:
                self.say("  Вы тяжело ранены! Может, стоит выпить зелье или отступить?")

    def gain_xp(self, xp: int) -> None:
        p = self.p
        p["xp"] += xp
        self.say(f"  (+{xp} опыта)")
        while p["xp"] >= p["level"] * XP_PER_LEVEL:
            p["level"] += 1
            gain = max(1, dice.roll("1d8", self.rng)[0] + mod(p, "con"))
            p["max_hp"] += gain
            p["hp"] = p["max_hp"]
            if p["max_spell_slots"]:
                p["max_spell_slots"] += 1
                p["spell_slots"] = p["max_spell_slots"]
            self.say(f"★ Новый уровень: {p['level']}! Максимум здоровья +{gain} (теперь {p['max_hp']}). Раны затягиваются.")

    # ------------------------------------------------------------------ магия
    def do_cast(self, a: Action) -> bool:
        if not self.is_mage():
            self.say("Вы делаете таинственные пассы руками и бормочете «абра-кадабра»… Ничего не происходит. Магия — не ваш конёк.")
            if self.enemies_here(hostile_only=True):
                self.say("Враг, кажется, слегка озадачен — но не надолго.")
            return True
        tokens = a.tokens
        if has_any(tokens, ["=свет", "=света", "=светом", "освет", "=light", "светящ"]):
            return self.cast_light()
        target = self.resolve(a, kinds=("enemy",))
        if has_any(tokens, ["=шар", "=шаром", "=шара", "fireball", "взрыв", "=огненный шар"]):
            return self.cast_fireball()
        if target is None:
            enemies = self.enemies_here(hostile_only=True) or self.enemies_here()
            if enemies:
                target = Ent("enemy", enemies[0], ENEMIES[enemies[0]])
        if target is None:
            self.say("Вы складываете пальцы для заклинания, но целиться не в кого. Известные вам заклинания: "
                     "Огненная стрела (в любой момент), Огненный шар (тратит ячейку), Свет.")
            return False
        self.remember(target)
        return self.cast_firebolt(target.id)

    def cast_light(self) -> bool:
        if self.flags.get("magic_light"):
            self.say("Над вашим плечом уже парит магический огонёк.")
            return False
        self.flags["magic_light"] = True
        self.say("Вы шепчете слово силы — и над ладонью вспыхивает ровный белый огонёк. Он послушно следует за вами.")
        return True

    def cast_firebolt(self, eid: str) -> bool:
        e = ENEMIES[eid]
        st = self.s["enemies"][eid]
        surprised = st["state"] != "hostile"
        st["state"] = "hostile"
        nat = dice.d20(self.rng, advantage=surprised)
        bonus = mod(self.p, "int") + PROFICIENCY + (1 if self.flags.get("blessed") else 0)
        total = nat + bonus
        hit = (total >= e["ac"] or nat == 20) and nat != 1
        if not hit:
            self.say(f"  [Огненная стрела: {nat}{signed(bonus)} = {total} против КД {e['ac']} — промах]",
                     "Огненная стрела с шипением проносится мимо!")
            return True
        dmg, _ = dice.roll(SPELLS["firebolt"]["dice"], self.rng, crit=nat == 20)
        self.say(f"  [Огненная стрела: {nat}{signed(bonus)} = {total} против КД {e['ac']} — попадание, урон {dmg}]",
                 f"Сгусток пламени врезается в {e['acc']}!")
        self.damage_enemy(eid, dmg)
        if eid == "wolf" and st["state"] == "hostile":
            st["state"] = "gone"
            self.say("Обожжённый волк с воем удирает в лес!")
            self.gain_xp(e["xp"] // 2)
        return True

    def cast_fireball(self) -> bool:
        if self.p["spell_slots"] <= 0:
            self.say("Магическая сила иссякла — нужен отдых в таверне. Огненная стрела всё ещё доступна.")
            return False
        enemies = self.enemies_here()
        if not enemies:
            if self.room_id in ("tavern", "square", "chapel"):
                self.say("Огненный шар здесь? Вы представляете, как вспыхивают соломенные крыши, — и передумываете.")
                return False
            self.p["spell_slots"] -= 1
            self.say("Огненный шар с грохотом разрывается, освещая всё вокруг. Эффектно, но бесполезно.")
            return True
        self.p["spell_slots"] -= 1
        dmg, _ = dice.roll(SPELLS["fireball"]["dice"], self.rng)
        self.say(f"Вы бросаете огненный шар! Пламя заливает всё вокруг.  [урон {dmg}, спасбросок Ловкости СЛ 13 — половина]")
        for eid in enemies:
            st = self.s["enemies"][eid]
            st["state"] = "hostile"
            save = dice.d20(self.rng) + 2
            got = dmg // 2 if save >= 13 else dmg
            self.say(f"{ENEMIES[eid]['name']}: спасбросок {save} — {'пол-урона' if got < dmg else 'полный урон'} ({got}).")
            self.damage_enemy(eid, got)
        return True

    # ------------------------------------------------------------------ бегство
    def do_flee(self, a: Action) -> bool:
        target, direction = self.find_exit(a)
        if not self.enemies_here(hostile_only=True):
            if target:
                return self.go(target, direction)
            self.say("Бежать не от кого. Вы делаете пробежку для бодрости.")
            return False
        if target is None:
            prev = self.s.get("prev_room")
            target = prev if prev in self.room["exits"].values() else next(iter(self.room["exits"].values()))
        return self.go(target, direction, fleeing=True)

    def do_approach(self, a: Action) -> bool:
        ent = self.resolve(a, prefer=("enemy", "npc", "feature", "item"))
        if ent is None:
            target, direction = self.find_exit(a)
            if target:
                return self.go(target, direction)
            unknown = self.unknown_words(a)
            self.say(f"Вы оглядываетесь, но «{' '.join(unknown)}» здесь не видно." if unknown else "Вы делаете пару шагов вперёд.")
            return False
        self.remember(ent)
        if ent.kind == "npc":
            self.say(f"Вы подходите к {ent.data.get('dat', ent.name)}.")
            if ent.id not in self.s["npc_talked"]:
                self.s["npc_talked"].append(ent.id)
                self.say(f"{ent.name}: {ent.data['greeting']}")
            return False
        if ent.kind == "enemy":
            st = self.s["enemies"][ent.id]
            if st["state"] == "hostile":
                self.say(f"Вы сближаетесь с врагом — {ent.name} готов к бою.")
                return True
            self.say(f"Вы осторожно подходите. {ent.name} настороженно следит за каждым вашим шагом.")
            if ent.id == "sentry":
                self.say(ENEMIES["sentry"]["talk"])
            return False
        self.describe_entity(ent)
        return False

    # ------------------------------------------------------------------ импровизация
    def do_improvise(self, a: Action) -> bool:
        tokens = a.tokens
        # Направление или название места без глагола — это перемещение.
        target, direction = self.find_exit(a)
        if target and (direction or not self.unknown_words(a) or len(tokens) <= 3):
            return self.go(target, direction)
        # Обращение к персонажу — разговор («Марта, налей эля!»).
        listener = self.resolve(a, kinds=("npc",))
        if listener:
            if has_any(tokens, ["нале", "налит", "плесн"]) and listener.id == "marta":
                return self.buy("ale", 1) and self.drink("ale")
            return self.do_talk(a)
        # Вопрос вслух при собеседнике — это разговор.
        if (self._question or tokens[0] in QUESTION_WORDS) and (self.npcs_here() or self.enemies_here()):
            return self.do_talk(a)
        # Короткое упоминание предмета или объекта — осмотрим его.
        ent = self.resolve(a)
        if ent and len(tokens) <= 2:
            self.remember(ent)
            self.describe_entity(ent)
            return False
        # Общий случай: проверка характеристики.
        ability, category = None, "luck"
        for ab, cat, pats in IMPROV:
            if has_any(tokens, pats):
                ability, category = ab, cat
                break
        if category == "athletics" and self.room_id == "lake" and self.rs["hidden"] and has_any(tokens, ["нырн", "ныря", "плыв", "плава"]):
            return self.do_search(a)
        self.say(f"Вы решаете: «{a.text}».")
        dc = 12
        if ability is None:
            nat = dice.d20(self.rng)
            ok = nat >= 10
            self.say(f"  [Бросок удачи: {nat} — {'успех' if ok else 'неудача'}]")
        else:
            ok, nat = self.check(ability, dc)
        tier = "crit" if nat == 20 else ("fumble" if nat == 1 else ("ok" if ok else "fail"))
        self.say(IMPROV_TEXT[category][tier])
        self.improvise_consequence(category, tier, a)
        return True

    def improvise_consequence(self, category: str, tier: str, a: Action) -> None:
        good = tier in ("ok", "crit")
        npcs = self.npcs_here()
        enemies = self.enemies_here()
        if category == "perception" and good:
            self.say(self.room["listen"])
            if self.rs["hidden"]:
                self.say("Кажется, здесь что-то спрятано. Стоит поискать внимательнее.")
        elif category == "investigation" and good:
            self.do_hint(a)
        elif category == "performance":
            if npcs:
                n = NPCS[npcs[0]]
                if tier == "crit" and npcs[0] == "marta":
                    self.p["inventory"].append("ale")
                    self.p["gold"] += 2
                    self.say("Посетители хлопают, кто-то кидает монетки (+2 золотых), а Марта ставит перед вами кружку эля за счёт заведения.")
                elif good:
                    self.say(f"{n['name']} невольно улыбается.")
                else:
                    self.say(f"{n['name']} закатывает глаза.")
            elif enemies:
                eid = enemies[0]
                st = self.s["enemies"][eid]
                if good and eid == "sentry" and st["state"] == "wary":
                    self.say("Гоблин заслушался и даже приоткрыл рот. Кажется, он стал к вам добрее.")
                elif good:
                    self.say(f"{ENEMIES[eid]['name']} на мгновение замирает в недоумении.")
                    if st["state"] == "hostile":
                        self.flags["distracted"] = True  # враг пропустит ход от изумления
                else:
                    self.say(f"{ENEMIES[eid]['name']} смотрит на вас как на сумасшедшего.")
            else:
                self.say("Жаль, что никто этого не видел. Хотя… может, и к лучшему.")
        elif tier == "fumble" and category in ("athletics", "acrobatics"):
            self.damage_player(1, "падение", min_hp=1)
        elif tier == "crit" and not enemies and category == "luck":
            if self.rng.random() < 0.5:
                self.p["gold"] += 1
                self.say("Вдобавок вы замечаете под ногами потерянную кем-то монетку. (+1 золотой)")

    # ------------------------------------------------------------------ победа
    def victory(self) -> bool:
        if "amulet" not in self.p["inventory"]:
            self.say("У вас нет амулета.")
            return False
        if self.room_id != "chapel":
            self.say("Амулет нужно вернуть в часовню, на алтарь.")
            return False
        self.p["inventory"].remove("amulet")
        self.over = True
        self.result = "victory"
        p = self.p
        self.say(
            "Вы бережно вкладываете Амулет Рассвета в нишу алтаря.",
            "Мгновение ничего не происходит — а потом янтарь вспыхивает, и золотой свет заливает часовню, площадь, всю деревню.",
            "Брат Ансельм плачет, не скрывая слёз. Колокол сам собой начинает звонить. Из таверны выбегает Марта, за ней — Борин с молотом.",
            "В эту ночь из леса не донеслось ни одного воя.",
            "",
            f"★ ПОБЕДА! {p['name']} ({class_name(p)} {p['level']} ур.) спас Тихий Ручей за {self.s['turn']} ходов. ★",
        )
        return True
