"""What plugins that look things up have in common."""

import re
from dataclasses import dataclass, field
from decimal import Decimal
from urllib.parse import urlencode

from django.utils.translation import gettext as _

from hoardstuff.lookup import PAGE  # noqa: F401, plugins get it from here
from hoardstuff.lookup.candidate import Candidate
from hoardstuff.lookup.doubt import loads
from hoardstuff.lookup.http import SourceError
from hoardstuff.lookup.words import Words


@dataclass(frozen=True)
class LookupKey:
    """The key a service wants from whoever looks things up there. The server has one for everyone."""

    help: str  # what it gets them
    link: str  # the page that says how to get one
    has_id: bool = False  # it comes in two parts: a client id and a secret
    needed: bool = True  # without it, the service isn't asked
    personal: bool = False  # it wants everyone to use their own, so the server can't have one


@dataclass(frozen=True)
class Thing:
    """What is known about someone's copy, for a service to say what it is worth."""

    title: str
    kind: str = ""  # the kind of collection it is in, such as "videogames"
    source: str = ""  # the plugin that found it, and its number there
    source_id: str = ""
    identifier: str = ""
    maker: str = ""
    year: int | None = None
    condition: str = ""  # new, fine, good, worn or damaged
    data: dict = field(default_factory=dict)  # by the keys of the built-in type
    series: str = ""  # for a card, the set it is from
    series_number: str = ""


@dataclass(frozen=True)
class Worth:
    """What one copy sells for."""

    amount: Decimal
    currency: str  # three letters, such as USD
    about: str = ""  # which price it is, such as "Complete in its box"
    url: str = ""  # where that is shown


def at_tcgplayer(game: str, *words: str) -> str:
    """The address that searches TCGplayer for a card."""
    return f"https://www.tcgplayer.com/search/{game}/product?" + urlencode({"q": joined(words).replace(",", "")})


def as_priced(card: Thing) -> bool:
    """Whether the usual price of a card is that of this copy. Those are for English cards in good shape. One that
    was graded sells for something else altogether."""
    known = card.data.get
    return not (
        known("graded_by") or known("grade") or card.condition in ("worn", "damaged")
        or (known("language") or "English").strip().casefold() not in ("english", "en")
    )  # fmt: skip


def read_json(name: str, body: bytes, kind: type = dict):
    """What fetch() gave, as a dict, or a list when that is the *kind* expected. Empty when there was nothing."""
    if not body:
        return kind()
    try:
        answer = loads(body)
    except ValueError as exc:
        raise SourceError(_("%(name)s sent something that can't be read.") % {"name": name}) from exc
    return answer if isinstance(answer, kind) else kind()


def several(values, limit: int = 8) -> list[str]:
    """The first few that aren't empty, each once."""
    return list(dict.fromkeys(str(v).strip() for v in values if v))[:limit]


def joined(values, limit: int = 6) -> str:
    return ", ".join(several(values, limit))


def card_words(words: Words) -> tuple[str, str]:
    """The name and the number of the card someone is after. People type both, as in "Charizard 4/102"."""
    name, number = words.title or words.text, words.number
    if not number and (
        found := re.search(r"(?:^|\s)#?((?=\S*\d)[\w-]{1,8}/[\w-]{1,8}|[A-Z0-9]{2,5}-[A-Z]{0,2}\d{3})(?=\s|$)", name)
    ):
        name, number = f"{name[: found.start()]} {name[found.end() :]}".strip(), found[1]
    return name, number.strip().lstrip("#").split("/")[0]


def beyond(number: str, printed: int | None) -> bool:
    """Whether a card's number is past what is printed as the size of its set, as with secret cards and other
    pictures of ones that are in it. Those have letters, or a number such as 205 of 198."""
    return bool(printed) and (not number.isdecimal() or int(number) > printed)


def on_platforms(game: Candidate, years: dict[str, int | None]) -> Candidate:
    """The game with what it came out for. When that is one platform, a copy can only be for that."""
    if len(years) == 1:
        game.data["platform"] = next(iter(years))
    else:
        game.platforms = years
    return game


def on_platform(game: Candidate | None, platform: str) -> Candidate | None:
    """The game on the *platform* its source_id named, if it named one."""
    return game.on(platform) if game and platform else game
