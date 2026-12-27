"""What the service.json of a service can say: which websites it asks, for which things, and what it does. See
checking.py.

What it says is shown before the service is installed, so none of it may be left to its code. plugins/loading.py
compares the two when it starts, and lookup/limits.py keeps it to its websites."""

import re

from .parts import text

NEEDED = ("format", "package", "version", "name", "about", "kinds", "does", "websites")
WEBSITE = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z][a-z0-9-]*[a-z]", re.ASCII)
KIND = re.compile(r"[a-z][a-z0-9-]*", re.ASCII)  # what a type is looked up as
# What a service can do: fill things in, say what they are worth, read a file that someone took out of it, and keep
# someone's account in step.
DOES = ("details", "prices", "files", "account")


def _names(given, pattern: re.Pattern, most: int) -> bool:
    right = isinstance(given, list) and len(given) <= most
    return (
        right and all(isinstance(one, str) and pattern.fullmatch(one) for one in given) and len({*given}) == len(given)
    )


def problems(spec: dict) -> list[str]:
    """What is wrong with what is only in a service. The rest is checked with every package."""
    found = []
    if not _names(spec["websites"], WEBSITE, 10):
        found.append("“websites” is a list of the names of servers it asks, such as api.example.org, each once.")
    if not _names(spec["kinds"], KIND, 40):
        found.append("“kinds” is a list of what types are looked up as, such as books, each once.")
    does = spec["does"]
    if not isinstance(does, list) or not does or any(one not in DOES for one in does) or len({*does}) != len(does):
        found.append(f"“does” is a list of what it does, of {', '.join(DOES)}, each once.")
    elif not spec["websites"] and does != ["files"]:
        found.append("Without “websites” it can only read files.")
    if wrong := text(spec["about"], 200):
        found.append(f"“about” {wrong}.")
    return found
