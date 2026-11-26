"""Консольный интерфейс игры."""

import argparse
import os
import shutil
import sys
import textwrap

from .character import CLASSES, create_player, detect_class

USE_COLOR = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def color(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m" if USE_COLOR else text


def show(lines) -> None:
    width = min(100, shutil.get_terminal_size((90, 20)).columns - 2)
    for line in lines:
        if not line:
            print()
            continue
        for part in line.split("\n"):
            stripped = part.lstrip()
            indent = part[: len(part) - len(stripped)]
            wrapped = textwrap.fill(stripped, width=width, initial_indent=indent, subsequent_indent=indent) or ""
            if stripped.startswith("["):
                wrapped = color(wrapped, "36")  # броски кубиков
            elif stripped.startswith("==") or stripped.startswith("★"):
                wrapped = color(wrapped, "1;33")
            elif stripped.startswith("⚔") or stripped.startswith("☠") or stripped.startswith("(−"):
                wrapped = color(wrapped, "31")
            print(wrapped)


def ask(prompt: str) -> str:
    try:
        return input(color(prompt, "1;32"))
    except EOFError:
        print()
        raise SystemExit(0)
    except KeyboardInterrupt:
        print("\nДо встречи!")
        raise SystemExit(0)


def create_character() -> dict:
    show(["", "=== СОЗДАНИЕ ГЕРОЯ ===", ""])
    name = ask("Как зовут вашего героя? > ").strip() or "Безымянный"
    show(["", "Кем будет ваш герой? Опишите своими словами (например: «я воин с мечом», «хочу быть магом»).", ""])
    for cls in CLASSES.values():
        show([f"  {cls['name']} — {cls['desc']}"])
    while True:
        answer = ask("\nВаш выбор > ")
        cls_id = detect_class(answer)
        if cls_id:
            break
        show(["Хм, не понимаю, кто это. Опишите иначе: воин, маг или плут? (Можно «любой».)"])
    player = create_player(name, cls_id)
    show(["", f"Итак, {player['name']}, {CLASSES[cls_id]['name'].lower()}. Да начнётся приключение!", ""])
    return player


def run_offline(args) -> None:
    from .engine import Game

    if args.load and os.path.exists(args.save):
        with open(args.save, encoding="utf-8") as f:
            game = Game.from_json(f.read())
        game.save_path = args.save
        show(["Сохранение загружено.", ""])
        game.out = []
        game.describe_room()
        show(game.out)
    else:
        player = create_character()
        game = Game(player, seed=args.seed)
        game.save_path = args.save
        show(game.intro())
    while True:
        show([""])
        hp = game.p
        text = ask(f"[{hp['hp']}/{hp['max_hp']} ❤ | {hp['gold']} зол.] Что делаете? > ")
        show([""])
        show(game.handle(text))
        if game.quit_requested:
            return
        if game.over:
            again = ask("\nСыграть ещё раз? (да/нет) > ").strip().lower()
            if again.startswith(("д", "y", "+")):
                player = create_character()
                game = Game(player, seed=None)
                game.save_path = args.save
                show(game.intro())
            else:
                show(["Спасибо за игру!"])
                return


def run_ai(args) -> None:
    from .ai_master import AIGame

    player = create_character()
    game = AIGame(player, model=args.model, effort=args.effort)
    show(["Мастер-ИИ готовит сцену…", ""])
    show(game.start())
    while not game.over:
        show([""])
        p = game.player
        text = ask(f"[{p['hp']}/{p['max_hp']} ❤ | {p['gold']} зол.] Что делаете? > ")
        show([""])
        show(game.handle(text))
        if game.quit_requested:
            return
    show(["", "Спасибо за игру!"])


def ai_available() -> bool:
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Текстовая D&D-игра со свободным вводом действий.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--ai", action="store_true", help="Мастер-ИИ (Claude): отвечает на абсолютно любое действие.")
    mode.add_argument("--offline", action="store_true", help="Встроенный мир без интернета.")
    parser.add_argument("--model", default=os.environ.get("DND_MODEL", "claude-opus-5-5"), help="Модель Claude для режима ИИ.")
    parser.add_argument("--effort", default=os.environ.get("DND_EFFORT", "low"),
                        choices=["low", "medium", "high", "xhigh", "max"], help="Глубина размышлений мастера-ИИ.")
    parser.add_argument("--load", action="store_true", help="Загрузить сохранение (офлайн-режим).")
    parser.add_argument("--save", default="saves/save.json", help="Файл сохранения.")
    parser.add_argument("--seed", type=int, default=None, help="Зерно генератора случайных чисел.")
    args = parser.parse_args(argv)

    title = "ПОДЗЕМЕЛЬЯ И ДРАКОНЫ: АМУЛЕТ РАССВЕТА"
    show([color("╔" + "═" * (len(title) + 6) + "╗", "1;33"),
          color("║   " + title + "   ║", "1;33"),
          color("╚" + "═" * (len(title) + 6) + "╝", "1;33")])

    use_ai = args.ai or (not args.offline and not args.load and ai_available())
    if args.ai and not ai_available():
        show(["Для режима ИИ нужен пакет anthropic (pip install anthropic) и переменная ANTHROPIC_API_KEY.",
              "Запускаю офлайн-режим."])
        use_ai = False
    if use_ai:
        show([f"Режим: мастер-ИИ ({args.model}). Для офлайн-игры запустите с флагом --offline."])
        run_ai(args)
    else:
        show(["Режим: офлайн (встроенный мир). Мастер-ИИ: задайте ANTHROPIC_API_KEY и запустите с --ai."])
        run_offline(args)


if __name__ == "__main__":
    main()
