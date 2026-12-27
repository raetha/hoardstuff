"""The plain values that a package is made of, and what can be wrong with one. See checking.py."""

import re

MOST = 300  # texts in one list
PLAIN = re.compile(r"[^\x00-\x1f\x7f]*")  # no line breaks, or anything else that can't be seen


def text(value, longest: int, *, empty=False) -> str:
    """What is wrong with a short text, or nothing."""
    if not isinstance(value, str) or not value.strip() and not empty:
        return "has to be a text"
    if len(value) > longest:
        return f"is longer than {longest} letters"
    return "" if PLAIN.fullmatch(value) else "has a line break or a sign that can't be seen"


def texts(value) -> bool:
    return isinstance(value, list) and 1 <= len(value) <= MOST and not any(text(one, 100) for one in value)


def is_number(value, least: int, most: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and least <= value <= most


def odd_names(given: dict, known, what: str) -> list[str]:
    return [f"{what} has “{name}”, which isn't known." for name in sorted(given.keys() - set(known))]
