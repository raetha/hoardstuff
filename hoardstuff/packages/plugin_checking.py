"""What the plugin.json of a plugin can say: what it asks for, and what it keeps. See checking.py."""

import re

from .parts import is_number, odd_names

KEY = re.compile(r"[a-z][a-z0-9-]{1,29}", re.ASCII)  # as Bundle.plugin and Bundle.kind have it
NAME = re.compile(r"[a-z][a-z0-9_]{0,39}", re.ASCII)
# A search goes by the name of a kind that holds things, so it can't be one that a search has already.
TAKEN = (
    "again", "asked", "box", "condition", "decade", "far", "from", "got", "has", "in", "it", "lent", "list", "maker",
    "numbered", "page", "place", "players", "q", "seasons", "seen", "series", "signed", "sort", "stars", "store", "to",
    "type", "whose", "year",
)  # fmt: skip

# What a plugin can ask for. hoardstuff/plugins/asking.py says each in words, for whoever installs it.
CAN_ASK = {
    "things": ("read", "change"),  # what is in the collections whose type names it
    "places": (True,),  # where things are, as far as whoever looks may know
    "loans": (True,),  # who has what was lent
    "people": (True,),  # the names of who shares a collection
}


def _permissions(given) -> list[str]:
    if not isinstance(given, dict):
        return ["“permissions” has to be between braces."]
    return [
        f"“permissions” has “{name}”, which isn't known."
        if name not in CAN_ASK
        else f"“permissions”: “{name}” is one of {', '.join(str(one).lower() for one in CAN_ASK[name])}."
        for name, value in given.items()
        if type(value) not in (str, bool) or value not in CAN_ASK.get(name, ())
    ]


def _rule(rule) -> bool:
    if not isinstance(rule, dict):
        return False
    if rule.keys() == {"text"}:
        return is_number(rule["text"], 1, 100_000)
    return rule.keys() == {"words", "each"} and is_number(rule["words"], 1, 5000) and is_number(rule["each"], 1, 500)


def _keeps(given) -> list[str]:
    if not isinstance(given, dict) or len(given) > 10:
        return ["“keeps” has to be between braces, with at most 10 kinds."]
    found = []
    for key, kind in given.items():
        what = f"“keeps”, “{key}”"
        if not KEY.fullmatch(key):
            found.append(f"{what}: a name has 2 to 30 small letters, digits and dashes.")
        elif key in TAKEN:
            found.append(f"{what}: that name is used by HoardStuff itself.")
        if not isinstance(kind, dict):
            found.append(f"{what} has to be between braces.")
            continue
        found += odd_names(kind, ("says", "parts", "owned", "open", "holds", "most"), what)
        says = kind.get("says", {})
        if not isinstance(says, dict) or not all(NAME.fullmatch(name) and _rule(rule) for name, rule in says.items()):
            found.append(f"{what}: each of what it “says” has a length, or how many words of which length.")
            continue
        parts = kind.get("parts", [])
        if not isinstance(parts, list) or not all(isinstance(one, str) and KEY.fullmatch(one) for one in parts):
            found.append(f"{what}: “parts” is a list of names in small letters, of 2 or more.")
        shared = kind.get("open", [])
        if not isinstance(shared, list) or not all(isinstance(one, str) and one in {*says} for one in shared):
            found.append(f"{what}: “open” is a list of names from what it “says”.")
        if any(kind.get(name, True) is not True for name in ("owned", "holds")):
            found.append(f"{what}: “owned” and “holds” are true, or left out.")
        if not is_number(kind.get("most", 1), 1, 1000):
            found.append(f"{what}: “most” is a number up to 1000.")
    return found


def problems(spec: dict) -> list[str]:
    """What is wrong with what a plugin asks for and keeps. The rest is checked with every package."""
    found = _permissions(spec.get("permissions", {})) + _keeps(spec.get("keeps", {}))
    if not KEY.fullmatch(str(spec["package"])):
        found.append("“package”, the name of a plugin, has 2 to 30 small letters, digits and dashes.")
    if any(kind.get("holds") for kind in spec.get("keeps", {}).values() if isinstance(kind, dict)):
        if not found and spec.get("permissions", {}).get("things") != "change":
            found.append("It keeps things in something of its own, so it has to ask for “things”: “change”.")
    return found
