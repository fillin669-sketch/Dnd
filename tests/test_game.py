import json
import random
from types import SimpleNamespace

import pytest

from dnd_game.ai_master import AIGame
from dnd_game.character import create_player, detect_class
from dnd_game.engine import Game
from dnd_game.parser import detect_direction, parse
from dnd_game.textutil import tokenize


class LuckyRandom(random.Random):
    """Детерминированный «везучий» генератор: на кубиках всегда выпадает много."""

    def randint(self, a, b):
        return min(b, 17)


def new_game(cls="warrior"):
    g = Game(create_player("Тест", cls))
    g.rng = LuckyRandom()
    g.intro()
    return g


def run(g, *commands):
    out = []
    for c in commands:
        out += g.handle(c)
    return "\n".join(out)


# ---------------------------------------------------------------- парсер
@pytest.mark.parametrize("text,intent", [
    ("осмотреться", "look_room"),
    ("поговорить с трактирщицей", "talk"),
    ("спросить марту о гоблинах", "talk"),
    ("иду на север", "move"),
    ("атакую волка мечом", "attack"),
    ("пырнуть гоблина кинжалом", "attack"),
    ("выпить зелье", "drink"),
    ("купить факел", "buy"),
    ("подкупить часового", "bribe"),
    ("тихо прокрасться мимо часового", "stealth"),
    ("зажечь факел", "light"),
    ("открыть сундук", "open"),
    ("взломать замок", "open"),
    ("посмотреть на алтарь", "look"),
    ("пригрозить вождю", "intimidate"),
    ("убедить гоблина пропустить меня", "persuade"),
    ("помолиться", "pray"),
    ("подняться наверх", "move"),
    ("поднять ключ", "take"),
    ("станцевать на столе", None),
])
def test_intents(text, intent):
    actions = parse(text)
    assert actions[0].intent == intent


def test_split_into_several_actions():
    actions = parse("взять ключ, открыть сундук и потом выпить зелье")
    assert [a.intent for a in actions] == ["take", "open", "drink"]


def test_parts_without_verb_are_merged():
    actions = parse("медленно и осторожно иду на север")
    assert len(actions) == 1 and actions[0].intent == "move"
    assert detect_direction(actions[0].tokens) == "north"


def test_subordinate_clause_not_split():
    actions = parse("поговорить с гоблином о том, чтобы пройти")
    assert len(actions) == 1 and actions[0].intent == "talk"


def test_normalization():
    assert tokenize("Ёлка, ЁЖ!") == ["елка", "еж"]


@pytest.mark.parametrize("text,cls", [
    ("я воин с мечом", "warrior"), ("хочу быть магом", "mage"), ("плут", "rogue"), ("вор", "rogue"),
])
def test_detect_class(text, cls):
    assert detect_class(text) == cls


def test_magazin_is_not_mage():
    assert detect_class("магазин") is None


# ---------------------------------------------------------------- движок
ODD_INPUTS = [
    "", "???", "хочу полетать как птица", "съесть стол", "спеть песню", "танцевать", "кричу в пустоту",
    "ударить марту", "поджечь трактирщицу", "взять луну", "иди в никуда", "асдфгх", "посмотреть на себя",
    "подсказка", "куда можно пойти", "инвентарь", "статус", "помощь", "вперёд", "назад",
]


@pytest.mark.parametrize("text", ODD_INPUTS)
def test_every_input_gets_a_reply(text):
    g = new_game()
    out = g.handle(text)
    assert out and any(line.strip() for line in out)


def test_full_victory_warrior():
    g = new_game("warrior")
    run(g,
        "спросить марту, что случилось",
        "купить факел и верёвку",
        "выйти на улицу", "на север")
    assert g.room_id == "forest"
    for _ in range(5):
        if g.s["enemies"]["wolf"]["state"] == "dead":
            break
        run(g, "атаковать волка")
    assert g.s["enemies"]["wolf"]["state"] == "dead"
    run(g, "на север", "войти в пещеру")
    assert g.room_id == "cave_entrance", "без света и с часовым внутрь не пускают"
    run(g, "зажечь факел", "дать гоблину 5 монет", "войти в пещеру")
    assert g.room_id == "cave_hall"
    for _ in range(5):
        if g.s["enemies"]["warrior"]["state"] == "dead":
            break
        run(g, "атаковать гоблина")
    run(g, "взять ключ", "открыть сундук")
    assert g.flags.get("chest_open") and "ring" in g.p["inventory"]
    out = run(g, "на восток")
    assert "заперта" in out and g.room_id == "cave_hall"
    run(g, "спуститься вниз", "нырнуть в озеро")
    assert "silver_key" in g.p["inventory"]
    for _ in range(6):
        if g.s["enemies"]["skeleton"]["state"] == "dead":
            break
        run(g, "бить скелета")
    run(g, "наверх", "открыть дверь", "на восток")
    assert g.room_id == "lair"
    for _ in range(10):
        if g.s["enemies"]["chief"]["state"] == "dead" or g.over:
            break
        run(g, "атаковать вождя")
    run(g, "взять амулет", "на запад", "на юг", "на юг", "на юг", "на восток")
    assert g.room_id == "chapel"
    out = run(g, "положить амулет на алтарь")
    assert g.over and g.result == "victory", out


def test_mage_needs_light_spell():
    g = new_game("mage")
    g.s["room"] = "cave_entrance"
    g.s["enemies"]["sentry"]["state"] = "bribed"
    out = run(g, "войти в пещеру")
    assert "тьма" in out and g.room_id == "cave_entrance"
    run(g, "сотворить заклинание свет", "войти в пещеру")
    assert g.room_id == "cave_hall"


def test_shop_item_is_not_free():
    g = new_game("warrior")
    out = run(g, "взять факел")
    assert "золот" in out and "torch" not in g.p["inventory"]


def test_pronoun_refers_to_last_target():
    g = new_game("warrior")
    g.s["room"] = "forest"
    run(g, "осмотреть волка")
    run(g, "ударить его")
    assert g.s["enemies"]["wolf"]["hp"] < 11


def test_save_and_load_roundtrip(tmp_path):
    g = new_game()
    run(g, "купить факел", "выйти на улицу")
    path = g.save(str(tmp_path / "s.json"))
    g2 = Game.from_json(open(path, encoding="utf-8").read())
    assert g2.room_id == "square" and "torch" in g2.p["inventory"]


# ---------------------------------------------------------------- мастер-ИИ (без сети)
class FakeClient:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []
        self.messages = SimpleNamespace(create=self._create)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        text = json.dumps(self.payload, ensure_ascii=False)
        block = SimpleNamespace(type="text", text=text, to_dict=lambda: {"type": "text", "text": text})
        return SimpleNamespace(stop_reason="end_turn", content=[block])


def test_ai_master_applies_changes():
    payload = {"narration": "Вы находите кошель.", "check": "", "hp_change": -2, "gold_change": 5,
               "items_gained": ["Кошель"], "items_lost": ["Зелье лечения"], "location": "Лес",
               "victory": False, "game_over": False}
    client = FakeClient(payload)
    g = AIGame(create_player("Тест", "warrior"), client=client, rng=LuckyRandom())
    out = "\n".join(g.handle("обыскать кусты"))
    assert "Вы находите кошель." in out
    assert g.player["gold"] == 20 and g.player["hp"] == 14
    assert "Кошель" in g.player["inventory"] and "Зелье лечения" not in g.player["inventory"]
    sent = client.calls[0]
    assert sent["output_config"]["format"]["type"] == "json_schema"
    assert "d20 игрока" in sent["messages"][0]["content"]


def test_ai_master_local_commands_do_not_call_api():
    client = FakeClient({})
    g = AIGame(create_player("Тест", "rogue"), client=client)
    assert any("Здоровье" in line for line in g.handle("статус"))
    assert client.calls == []
