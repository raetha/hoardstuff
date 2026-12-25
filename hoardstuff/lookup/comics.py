"""What people type for a comic, and what one is called here: a series and a number."""

import re
from dataclasses import dataclass

SIGN = r"(?:#|\b(?:no|nr|issue|vol|volume)\b\.?)"
NUMBER = r"(-?\d+(?:\.\w+)?[a-z]{0,2}|[½¼¾])"


@dataclass(frozen=True)
class Asked:
    name: str
    number: str = ""
    began: int | None = None  # the year the series started, which tells two of one name apart


def read(text: str) -> list[Asked]:
    """What a text such as "Batman (2016) #12" can mean, the likeliest first.

    A last number without a # is mostly the issue, but not in "Spider-Man 2099"."""
    began, text = None, text[:300]
    if found := re.search(r"\((1[89]\d\d|20\d\d)\b[^)]*\)", text):
        began, text = int(found[1]), f"{text[: found.start()]} {text[found.end() :]}"
    text = " ".join(text.split())
    if found := re.fullmatch(rf"(.+?)[\s,:]*{SIGN}\s*{NUMBER}(?:\s*:.*)?", text, re.IGNORECASE):
        return [Asked(found[1], found[2], began)]
    meant = [Asked(text, began=began)] if text else []
    if found := re.fullmatch(rf"(.+?)\s+{NUMBER}", text, re.IGNORECASE):
        meant.insert(0, Asked(found[1], found[2], began))
    return meant


def series(name: str, began: int | None) -> str:
    """Its name with the year it started, since the big ones start again from 1 every few years."""
    return f"{name} ({began})" if began else name
