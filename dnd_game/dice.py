"""Броски кубиков: '1d20', '2d6+3', 'd8-1'."""

import random
import re

_DICE_RE = re.compile(r"^\s*(\d*)d(\d+)\s*([+-]\s*\d+)?\s*$", re.IGNORECASE)


def roll(expr: str, rng: random.Random | None = None, crit: bool = False) -> tuple[int, list[int]]:
    """Бросает кубики по выражению. При crit=True число кубиков удваивается.

    Возвращает (сумма, список выпавших значений).
    """
    rng = rng or random
    m = _DICE_RE.match(expr)
    if not m:
        raise ValueError(f"Неверное выражение кубиков: {expr!r}")
    count = int(m.group(1) or 1)
    sides = int(m.group(2))
    bonus = int(m.group(3).replace(" ", "")) if m.group(3) else 0
    if crit:
        count *= 2
    rolls = [rng.randint(1, sides) for _ in range(count)]
    return max(0, sum(rolls) + bonus), rolls


def d20(rng: random.Random | None = None, advantage: bool = False, disadvantage: bool = False) -> int:
    """Бросок d20 с преимуществом/помехой (если есть и то и другое — они гасят друг друга)."""
    rng = rng or random
    a = rng.randint(1, 20)
    if advantage == disadvantage:
        return a
    b = rng.randint(1, 20)
    return max(a, b) if advantage else min(a, b)
