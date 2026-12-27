"""What a package can tell a plugin about its things, such as the types of deck of a card game, and what can be wrong
with that. Each plugin has its own part of a package, by the plugin's name. See checking.py."""

import re

from .parts import is_number, odd_names, text, texts

NAME = re.compile(r"[a-z][a-z0-9]*(-[a-z0-9]+)*", re.ASCII)  # of a plugin
KEY = re.compile(r"[a-z][a-z0-9-]{0,19}", re.ASCII)  # Deck.format has 20 letters
COLOR = re.compile(r"#[0-9a-f]{6}")
PARTS = ("commander", "main", "extra", "side")  # of a deck, as decks store them
OWN = "custom"  # a type of deck that someone made up


def _table(value, right) -> bool:
    return isinstance(value, dict) and len(value) <= 60 and all(right(key, one) for key, one in value.items())


def _deck_type(key: str, one) -> bool:
    return (
        bool(KEY.fullmatch(key))
        and key != OWN
        and isinstance(one, dict)
        and one.keys() <= {"name", "size", "exactly"}
        and not text(one.get("name"), 40)
        and is_number(one.get("size", 1), 1, 10_000)
        and one.get("exactly", True) is True
    )


def _kind(one) -> bool:
    if not isinstance(one, dict) or one.keys() != {"word", "name"} or text(one["name"], 40):
        return False
    return isinstance(one["word"], str) and bool(re.fullmatch("[a-z]{1,30}", one["word"]))


def _decks(given: dict) -> list[str]:
    what = "“decks”"
    found = odd_names(given, ("types", "parts", "kinds", "last", "extra", "styles", "colors", "colorless"), what)
    if not _table(given.get("types", {}), _deck_type):
        found.append(f"{what}: each of the “types” has a key of small letters, a name, and perhaps a size.")
    parts = given.get("parts", ["main"])
    if not isinstance(parts, list) or "main" not in parts or any(part not in PARTS for part in parts):
        found.append(f"{what}: “parts” has main, and perhaps others of: {', '.join(PARTS)}.")
    kinds = given.get("kinds", [])
    if not isinstance(kinds, list) or len(kinds) > 30 or not all(map(_kind, kinds)):
        found.append(f"{what}: each of the “kinds” has a word in small letters, and a name for a group of them.")
    elif "last" in given and given["last"] not in [kind["word"] for kind in kinds]:
        found.append(f"{what}: “last” is the word of one of the kinds.")
    if not all(isinstance(word, str) and re.fullmatch("[a-z]{1,30}", word) for word in _list(given.get("extra", []))):
        found.append(f"{what}: “extra” is a list of words in small letters.")
    if "styles" in given and (not texts(given["styles"]) or len(given["styles"]) < 2):
        found.append(f"{what}: “styles” is a list of at least two short texts.")
    colors = given.get("colors", {})
    if not _table(colors, lambda name, paint: not text(name, 30) and isinstance(paint, str) and COLOR.fullmatch(paint)):
        found.append(f"{what}: each of the “colors” has a name and a paint such as #1b6fb3.")
    elif "colorless" in given and given["colorless"] not in [*colors]:
        found.append(f"{what}: “colorless” is one of the colors.")
    return found


def _list(value) -> list:
    """A list, or one that nothing accepts."""
    return value if isinstance(value, list) and len(value) <= 100 else [None]


def pattern(value) -> bool:
    """Whether this is a pattern that can't take long: nothing that repeats holds something that repeats."""
    if not isinstance(value, str) or len(value) > 80 or not value.isascii() or re.search(r"\)\s*[*+?{]|\\[1-9]", value):
        return False
    try:
        re.compile(value)
    except re.error:
        return False
    return True


PRINT = {
    "since": lambda one: is_number(one, 1900, 2100),
    "foil_since": lambda one: is_number(one, 1900, 2100),
    "foil_mark": lambda one: (
        isinstance(one, list)
        and len(one) == 4
        and all(isinstance(at, int | float) and not isinstance(at, bool) and 0 <= at <= 100 for at in one)
    ),
    "promo_set": pattern,
    "copied_number": pattern,
    "early_sets": lambda one: isinstance(one, str) and bool(re.fullmatch(r"[a-z-]{1,40}\.bin", one)),
}


def _scanning(given: dict) -> list[str]:
    what = "“card-scanning”"
    found = odd_names(given, ("look_alikes", "small_print", "backs"), what)
    groups = _list(given.get("look_alikes", []))
    if not all(_table(group, lambda code, how: not text(code, 20) and not text(how, 300)) for group in groups):
        found.append(f"{what}: “look_alikes” is a list of groups, each with the code of a set and how to know it.")
    printed = given.get("small_print", {})
    if not isinstance(printed, dict):
        return [*found, f"{what}: “small_print” has to be between braces."]
    found += odd_names(printed, PRINT, f"{what}: “small_print”")
    found += [
        f"{what}: “{name}” in “small_print” can't be used."
        for name, right in PRINT.items()
        if name in printed and not right(printed[name])
    ]
    if not all(isinstance(one, str) and re.fullmatch("[0-9a-f]{64}", one) for one in _list(given.get("backs", []))):
        found.append(f"{what}: each of the “backs” is a fingerprint of 64 digits.")
    return found


def _books(given: dict) -> list[str]:
    if given.keys() == {"of"} and given["of"] in ("coins", "stamps"):
        return []
    return ["“coin-books” says what its books are “of”: coins or stamps."]


WORDS = ("subjects", "media", "styles", "jewelry", "stones")


def _seen(given: dict) -> list[str]:
    words = _list(given.get("words"))
    if given.keys() == {"words"} and words and all(one in WORDS for one in words):
        return []
    return [f"“picture-keywords” says which “words” to look for: a list of some of {', '.join(WORDS)}."]


# What someone else's plugin is told is for that one to look over: we can't know what it wants.
KNOWN = {"decks": _decks, "card-scanning": _scanning, "coin-books": _books, "picture-keywords": _seen}


def problems(given) -> list[str]:
    if not isinstance(given, dict) or not all(isinstance(part, dict) for part in given.values()):
        return ["“plugins” has a part between braces for each plugin."]
    found = [f"“{name[:40]}” can't be the name of a plugin." for name in sorted(given) if not NAME.fullmatch(name)]
    return found + [wrong for name, check in KNOWN.items() if name in given for wrong in check(given[name])]


def words_of(given: dict) -> set[str]:
    """What of this can be said in another language."""
    decks, scanning = given.get("decks", {}), given.get("card-scanning", {})
    named = [*decks.get("types", {}).values(), *decks.get("kinds", ())]
    hints = [how for group in scanning.get("look_alikes", ()) for how in group.values()]
    return {*(one["name"] for one in named), *decks.get("styles", ()), *decks.get("colors", ()), *hints}
