"""What a plugin asked for, in words for whoever installs it, and keeping it to that."""

from django.utils.translation import gettext as _


class NotAsked(Exception):
    """A plugin did something that its plugin.json doesn't ask for."""


def in_words(spec: dict) -> list[str]:
    """What a plugin can do, one sentence for each. The packages checks know no other names than these."""
    asks = spec.get("permissions", {})
    said = {
        ("things", "read"): _("Reads what is in the collections it is for."),
        ("things", "change"): _("Reads what is in the collections it is for, and puts things in what it keeps."),
        ("places", True): _("Reads where things are kept."),
        ("loans", True): _("Reads who has what you lent out."),
        ("people", True): _("Reads the names of the people who share a collection."),
    }
    found = [text for (name, value), text in said.items() if asks.get(name) == value]
    return found or [_("Asks for nothing.")]


def need(asks: dict, name: str, value=None) -> None:
    has = asks.get(name)
    if not has or value is not None and has != value:
        raise NotAsked(f"This needs “{name}”{f': “{value}”' if value else ''} in “permissions” of the plugin.json.")
