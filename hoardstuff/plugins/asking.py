"""What a plugin asked for, in words for whoever installs it, and keeping it to that."""

from collections.abc import Callable
from urllib.parse import urlsplit

from django.utils.translation import gettext as _

from hoardstuff import needs


class NotAsked(Exception):
    """A plugin did something that its plugin.json doesn't ask for."""


def in_words(spec: dict, translated: Callable[[str], str] = str) -> list[str]:
    """What a plugin can do, one sentence for each. The packages checks know no other names than these. *translated*
    gives what its description says in the language of whoever is looking."""
    asks = spec.get("permissions", {})
    said = {
        ("things", "read"): _("Reads what is in the collections it is for."),
        ("things", "change"): _("Reads what is in the collections it is for, and puts things in what it keeps."),
        ("places", True): _("Reads where things are kept."),
        ("loans", True): _("Reads who has what you lent out."),
        ("people", True): _("Reads the names of the people who share a collection."),
        ("pictures", True): _("Looks at the pictures of things, on this server."),
        ("camera", True): _("Runs its own script in the browser, and sees what the camera sees while it is open."),
    }
    found = [text for (name, value), text in said.items() if asks.get(name) == value]
    found += [
        _("Lets this server download a file from %(site)s: %(name)s, up to %(size)s MB.")
        % {"site": urlsplit(one["address"]).hostname, "name": translated(one["name"]), "size": one["most"]}
        for one in spec.get("fetches", {}).values()
    ]
    if spec.get("websites") == []:
        found.append(_("Only reads the files that people give it."))
    elif "websites" in spec:
        found.append(_("Asks %(sites)s, and nothing else.") % {"sites": ", ".join(spec["websites"])})
    models = [one["looks"]["size"] for one in spec.get("sees", {}).get("models", {}).values()]
    if models:
        found.append(
            _("Lets this server download a model of %(least)s to %(most)s, once an administrator turns it on.")
            % {"least": needs.size(min(models)), "most": needs.size(max(models))}
        )
    return found or [_("Asks for nothing.")]


def need(asks: dict, name: str, value=None) -> None:
    has = asks.get(name)
    if not has or value is not None and has != value:
        raise NotAsked(f"This needs “{name}”{f': “{value}”' if value else ''} in “permissions” of the plugin.json.")
