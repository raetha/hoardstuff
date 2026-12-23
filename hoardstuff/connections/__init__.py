"""Keys and accounts for outside services, held by one person, by a family, or by the server.

The nearest one counts: a person's own, then one of their families', then the server's. A service says who
may hold one. Looking things up suits every level, while an account with someone's own lists is theirs alone."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from hoardstuff import siteconfig

PERSON, FAMILY, SERVER = "person", "family", "server"


@dataclass(frozen=True)
class Service:
    key: str
    name: str
    help: str = ""
    link: str = ""  # where to get a key
    setting: str = ""  # the server's own, among siteconfig's options
    levels: tuple = (PERSON, FAMILY, SERVER)
    id_setting: str = ""  # for a service that wants an id beside the key: the server's own, among the same options


SERVICES = {
    service.key: service
    for service in (
        Service("tmdb", "TMDB", "Posters, cast and running times for films and TV.",
                "https://www.themoviedb.org/settings/api", "tmdb_key"),
        Service("bgg", "BoardGameGeek", "Box art, player counts and complexity for board games.",
                "https://boardgamegeek.com/applications", "bgg_token"),
        Service("googlebooks", "Google Books", "A second place to look for books.",
                "https://developers.google.com/books/docs/v1/using#APIKey", "google_books_key"),
        Service("igdb", "IGDB", "Box art, platforms and more for video games. Free with a Twitch account.",
                "https://dev.twitch.tv/console/apps", "igdb_client_secret", id_setting="igdb_client_id"),
    )
}  # fmt: skip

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

    known, user = SERVICES[service], _asker.get()
    if user is not None and user.is_authenticated:
        mine = Connection.objects.filter(service=service)
        if PERSON in known.levels and (own := mine.filter(user=user).first()):
            return own.settings.get("id", ""), own.secret
        families = mine.filter(family__kind="family", family__people__user=user).order_by("family_id")
        if FAMILY in known.levels and (shared := families.first()):
            return shared.settings.get("id", ""), shared.secret
    return tuple(siteconfig.get(setting) if setting else "" for setting in (known.id_setting, known.setting))


def key(service: str) -> str:
    """The key to use for whoever is asking, or nothing."""
    return login(service)[1]
