"""Нормализация русского текста и сопоставление слов по основам.

Русские слова меняют окончания (меч, меча, мечом), поэтому сравниваем по
началу слова: шаблон «меч» совпадёт с «мечом». Шаблон, начинающийся с «=»,
требует точного совпадения слова; шаблон с пробелом — это фраза.
"""

import re

_TOKEN_RE = re.compile(r"[a-zа-я0-9]+")


def normalize(text: str) -> str:
    return text.lower().replace("ё", "е")


def tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(normalize(text))


def token_matches(token: str, pattern: str) -> bool:
    if pattern.startswith("="):
        return token == pattern[1:]
    return token.startswith(pattern)


def find_pattern(tokens: list[str], patterns) -> int:
    """Индекс первого слова, совпавшего с одним из шаблонов, или -1.

    Для фраз возвращается индекс первого слова фразы.
    """
    best = -1
    for pattern in patterns:
        if " " in pattern:
            # В фразах короткие слова («я», «на») сравниваем точно.
            words = [w if len(w) >= 3 or w.startswith("=") else "=" + w for w in pattern.split()]
            n = len(words)
            for i in range(len(tokens) - n + 1):
                if all(token_matches(tokens[i + j], w) for j, w in enumerate(words)):
                    if best == -1 or i < best:
                        best = i
                    break
        else:
            for i, tok in enumerate(tokens):
                if token_matches(tok, pattern):
                    if best == -1 or i < best:
                        best = i
                    break
    return best


def has_any(tokens: list[str], patterns) -> bool:
    return find_pattern(tokens, patterns) != -1


def plural_ru(n: int, one: str, few: str, many: str) -> str:
    n = abs(n)
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def signed(n: int) -> str:
    return f"+{n}" if n >= 0 else str(n)
