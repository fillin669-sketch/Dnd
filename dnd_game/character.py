"""Классы персонажей и создание героя."""

import random

from .textutil import has_any, tokenize

ABILITY_NAMES = {
    "str": "Сила", "dex": "Ловкость", "con": "Телосложение",
    "int": "Интеллект", "wis": "Мудрость", "cha": "Харизма",
}
ABILITY_GEN = {
    "str": "Силы", "dex": "Ловкости", "con": "Телосложения",
    "int": "Интеллекта", "wis": "Мудрости", "cha": "Харизмы",
}

CLASSES: dict[str, dict] = {
    "warrior": {
        "name": "Воин",
        "patterns": ["воин", "боец", "рыцар", "варвар", "солдат", "паладин", "мечник", "наемник", "богатыр", "витяз", "fighter", "warrior"],
        "abilities": {"str": 3, "dex": 1, "con": 2, "int": -1, "wis": 0, "cha": 0},
        "hp": 16, "ac": 16, "weapon": {"name": "Длинный меч", "dice": "1d8", "stat": "str"},
        "spell_slots": 0,
        "desc": "Крепкий боец в кольчуге. Много здоровья, сильные удары.",
        "start_items": ["potion"],
    },
    "mage": {
        "name": "Маг",
        "patterns": ["маг", "волшеб", "чароде", "колдун", "ведьм", "волхв", "заклинател", "чернокниж", "wizard", "mage"],
        "abilities": {"str": -1, "dex": 2, "con": 1, "int": 3, "wis": 1, "cha": 0},
        "hp": 10, "ac": 12, "weapon": {"name": "Дубовый посох", "dice": "1d6", "stat": "str"},
        "spell_slots": 2,
        "desc": "Знаток тайных искусств. Хрупок, но владеет огнём и светом.",
        "start_items": ["potion"],
    },
    "rogue": {
        "name": "Плут",
        "patterns": ["плут", "вор", "разбойн", "ловкач", "убийц", "ассасин", "лучник", "следопыт", "пройдох", "шпион", "rogue", "thief"],
        "abilities": {"str": 0, "dex": 3, "con": 1, "int": 1, "wis": 0, "cha": 2},
        "hp": 13, "ac": 14, "weapon": {"name": "Кинжал", "dice": "1d6", "stat": "dex"},
        "spell_slots": 0,
        "desc": "Ловкий и обаятельный. Скрытные атаки, взлом замков, язык без костей.",
        "start_items": ["potion", "rope"],
    },
}

SPELLS = {
    "firebolt": {"name": "Огненная стрела", "dice": "1d10", "slot": False},
    "fireball": {"name": "Огненный шар", "dice": "3d6", "slot": True},
    "light": {"name": "Свет", "slot": False},
}

PROFICIENCY = 2
XP_PER_LEVEL = 100


def detect_class(text: str) -> str | None:
    """Определяет класс по свободному описанию («я хочу быть магом»)."""
    tokens = tokenize(text)
    # «маг» коротко — проверяем точнее, чтобы не путать с «магазин».
    for cls_id, data in CLASSES.items():
        pats = [p if len(p) > 3 else "=" + p for p in data["patterns"]]
        if cls_id == "mage":
            pats += ["=мага", "=магом", "=магу", "=магиня", "маги"]
        if cls_id == "rogue":
            pats += ["=вора", "=вором", "=воровка"]
        if has_any(tokens, pats):
            return cls_id
    if has_any(tokens, ["люб", "случайн", "неваж", "все равно", "сам выбер", "выбери", "=random"]):
        return random.choice(list(CLASSES))
    if has_any(tokens, ["=1", "перв"]):
        return "warrior"
    if has_any(tokens, ["=2", "втор"]):
        return "mage"
    if has_any(tokens, ["=3", "трет"]):
        return "rogue"
    return None


def create_player(name: str, cls_id: str) -> dict:
    cls = CLASSES[cls_id]
    abil = dict(cls["abilities"])
    return {
        "name": name.strip() or "Безымянный",
        "cls": cls_id,
        "level": 1,
        "xp": 0,
        "hp": cls["hp"],
        "max_hp": cls["hp"],
        "base_ac": cls["ac"],
        "abilities": abil,
        "gold": 15,
        "inventory": list(cls["start_items"]),
        "weapon": dict(cls["weapon"]),
        "weapon_bonus": 0,
        "spell_slots": cls["spell_slots"],
        "max_spell_slots": cls["spell_slots"],
        "hit_dice": 2,
        "flags": {},
    }


def mod(player: dict, ability: str) -> int:
    return player["abilities"][ability]


def armor_class(player: dict) -> int:
    from .world import ITEMS
    bonus = sum(ITEMS[i].get("ac_bonus", 0) for i in set(player["inventory"]) if i in ITEMS)
    return player["base_ac"] + bonus


def class_name(player: dict) -> str:
    return CLASSES[player["cls"]]["name"]
