"""Keys and accounts for outside services, held by one person, by a family, or by the server.

The nearest one counts: a person's own, then one of their families', then the server's. A service says who
may hold one. Looking things up suits every level, while an account with someone's own lists is theirs alone."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from hoardstuff import env, siteconfig

PERSON, FAMILY, SERVER = "person", "family", "server"


@dataclass(frozen=True)
class Service:
    key: str  # the plugin's
    name: str
    has_id: bool = False  # it wants a client id beside the key
    levels: tuple = (PERSON, FAMILY, SERVER)


# The server's own id and key for the services HoardStuff comes with, among siteconfig's options.
SETTINGS = {
    "tmdb": ("", "tmdb_key"),
    "bgg": ("", "bgg_token"),
    "googlebooks": ("", "google_books_key"),
    "metron": ("", "metron_token"),
    "brickset": ("", "brickset_key"),
    "discogs": ("discogs_client_id", "discogs_client_secret"),
    "igdb": ("igdb_client_id", "igdb_client_secret"),
}


def services() -> dict[str, Service]:
    """Every service that takes a key for looking things up."""
    from hoardstuff.plugins.loading import loaded

    return {
        plugin.key: Service(
            plugin.key, plugin.name, wants.has_id,
            (PERSON,) if wants.personal else (PERSON, FAMILY, SERVER),
        )
        for plugin in loaded().plugins.values()
        if (wants := plugin.lookup_key)
    }  # fmt: skip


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


def held(service: str, user=None, family=None):
    """The connection exactly this person or this family has, or None."""
    from .models import Connection

    return Connection.objects.filter(service=service, user=user, family=family).first()


def login(service: str) -> tuple[str, str]:
    """The id and key to use for whoever is asking, always from the same holder. Either can be empty."""
    from .models import Connection

    known, user = services()[service], _asker.get()
    if user is not None and user.is_authenticated:
        mine = Connection.objects.filter(service=service)
        if PERSON in known.levels and (own := mine.filter(user=user).first()):
            return own.settings.get("id", ""), own.secret
        families = mine.filter(family__kind="family", family__people__user=user).order_by("family_id")
        if FAMILY in known.levels and (shared := families.first()):
            return shared.settings.get("id", ""), shared.secret
    return of_server(service) if SERVER in known.levels else ("", "")


def linked(service: str) -> str:
    """The key or token of the account that whoever is asking linked, or nothing."""
    from .models import Connection

    user = _asker.get()
    if user is None or not user.is_authenticated:
        return ""
    return Connection.objects.filter(service=service, user=user).values_list("secret", flat=True).first() or ""


def key(service: str) -> str:
    """The key to use for whoever is asking, or nothing."""
    return login(service)[1]
