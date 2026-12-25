"""Keys for looking things up at outside services, and the accounts people linked there.

A lookup key is the server's and works for everyone. Some services only let people use one for themselves: then
everyone enters their own. So there is one place for each key. Metron alone has both: a household can share
one, but anyone may use their own instead.

People and families could once hold any key. Those from that time still work for them while the server has none
(`earlier`), but no new ones are taken."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from hoardstuff import env, siteconfig


@dataclass(frozen=True)
class Service:
    key: str  # the plugin's
    name: str
    has_id: bool = False  # it wants a client id beside the key
    personal: bool = False  # everyone needs their own, and the server can have none
    own_first: bool = False  # someone's own goes before the server's


# The server's own id and key for the services HoardStuff comes with, among siteconfig's options.
SETTINGS = {
    "tmdb": ("", "tmdb_key"),
    "bgg": ("", "bgg_token"),
    "googlebooks": ("", "google_books_key"),
    "metron": ("", "metron_token"),
    "brickset": ("", "brickset_key"),
    "rebrickable": ("", "rebrickable_key"),
    "discogs": ("discogs_client_id", "discogs_client_secret"),
    "igdb": ("igdb_client_id", "igdb_client_secret"),
}


def services() -> dict[str, Service]:
    """Every service that takes a key for looking things up."""
    from hoardstuff.plugins.loading import loaded

    return {
        plugin.key: Service(plugin.key, plugin.name, wants.has_id, wants.personal, wants.own_first)
        for plugin in loaded().plugins.values()
        if (wants := plugin.lookup_key)
    }


def variables(service: str) -> tuple[str, str]:
    """What a plugin that someone added has its id and key in, for the whole server."""
    name = service.upper().replace("-", "_")
    return f"{env.PREFIX}PLUGIN_{name}_ID", f"{env.PREFIX}PLUGIN_{name}_KEY"


def of_server(service: str) -> tuple[str, str]:
    """The server's own id and key. For a plugin someone added, those come from the environment only."""
    if service in SETTINGS:
        return tuple(siteconfig.get(setting) if setting else "" for setting in SETTINGS[service])
    return tuple(env.get(name.removeprefix(env.PREFIX)) for name in variables(service))


_asker: ContextVar = ContextVar("asker", default=None)


@contextmanager
def asking_as(user):
    """Lookups inside the block use the keys this person may use. The middleware does this for each request."""
    token = _asker.set(user)
    try:
        yield
    finally:
        _asker.reset(token)


def _signed_in():
    user = _asker.get()
    return user if user is not None and user.is_authenticated else None


def own(service: str, user):
    """The key this person entered, or None."""
    from .models import Connection

    return Connection.objects.filter(service=service, user=user).first()


def earlier(service: str, user):
    """The key that this person, or else a family of theirs, entered when they still could, or None."""
    from .models import Connection

    families = Connection.objects.filter(service=service, family__kind="family", family__people__user=user)
    return own(service, user) or families.select_related("family").order_by("family_id").first()


def server_has(service: str) -> bool:
    """Whether the server's key is complete."""
    client, secret = of_server(service)
    return bool(secret and (client or not services()[service].has_id))


def login(service: str) -> tuple[str, str]:
    """The id and key to use for whoever is asking, always from the same holder. Either can be empty."""
    known, user = services()[service], _signed_in()
    found = own(service, user) if user and (known.personal or known.own_first) else None
    if not found and not known.personal:
        if server_has(service) or not (found := user and earlier(service, user)):
            return of_server(service)
    return (found.settings.get("id", ""), found.secret) if found else ("", "")


def linked(service: str) -> str:
    """The key or token of the account that whoever is asking linked, or nothing."""
    from .models import Connection

    if not (user := _signed_in()):
        return ""
    return Connection.objects.filter(service=service, user=user).values_list("secret", flat=True).first() or ""
