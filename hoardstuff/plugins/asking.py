"""What a plugin asked for, in words for whoever installs it, and refusing the rest.

That holds for a plugin that means well, and is checked before one is signed. It isn't a wall: see packages/code.py."""

from collections.abc import Callable
from urllib.parse import urlsplit

from django.utils.translation import gettext as _
from django.utils.translation import ngettext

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
        ("everywhere", True): _("Is for every collection, of whichever type."),
        ("camera", True): _("Runs its own script in the browser, and sees what the camera sees while it is open."),
    }
    found = [text for (name, value), text in said.items() if asks.get(name) == value]
    shows = {"things": _("Adds something to the page of a thing."), "home": _("Adds a part to the home page.")}
    found += [text for name, text in shows.items() if name in spec.get("shows", ())]
    if jobs := spec.get("jobs"):
        hours = min(jobs.values())
        found.append(
            ngettext(
                "Works by itself every hour, and then goes over everyone's things in the collections it is for.",
                "Works by itself every %(hours)s hours, and then goes over everyone's things in the collections it is"
                " for.",
                hours,
            )
            % {"hours": hours}
            if "things" in asks
            else ngettext("Works by itself every hour.", "Works by itself every %(hours)s hours.", hours)
            % {"hours": hours}
        )
    if reads := spec.get("reads"):
        words = {
            "title": _("what they are called"), "maker": _("who made them"), "year": _("their year"),
            "series": _("their series"), "details": _("all other details but private ones"),
        }  # fmt: skip
        found.append(
            _("Of everyone's things, it then reads: %(what)s.") % {"what": ", ".join(words[name] for name in reads)}
        )
    found += [
        _("Lets this server download a file from %(site)s: %(name)s, up to %(size)s MB.")
        % {"site": urlsplit(one["address"]).hostname, "name": translated(one["name"]), "size": one["most"]}
        for one in spec.get("fetches", {}).values()
    ]
    if spec.get("websites") == []:
        found.append(_("Only reads the files that people give it."))
    elif "websites" in spec:
        found.append(_("Asks these websites: %(sites)s.") % {"sites": ", ".join(spec["websites"])})
    if "details" in spec.get("does", ()):
        found.append(_("Can give a picture from any website, which your browser or this server then gets there."))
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
