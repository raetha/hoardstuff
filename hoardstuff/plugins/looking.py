"""What plugins that look things up have in common."""

import json
import re
from dataclasses import dataclass

from hoardstuff.lookup import PAGE  # noqa: F401, plugins get it from here
from hoardstuff.lookup.candidate import Candidate
from hoardstuff.lookup.http import SourceError
from hoardstuff.lookup.words import Words


@dataclass(frozen=True)
class LookupKey:
    """The key a service wants from whoever looks things up there. A person, a family or the server can have one."""

    help: str  # what it gets them
    link: str  # where to get one
    has_id: bool = False  # it comes in two parts: a client id and a secret
    needed: bool = True  # without it, the service isn't asked


def read_json(name: str, body: bytes, kind: type = dict):
    """What fetch() gave, as a dict, or a list when that is the *kind* expected. Empty when there was nothing."""
    if not body:
        return kind()
    try:
        answer = json.loads(body)
    except ValueError as exc:
        raise SourceError(f"{name} sent something that can't be read.") from exc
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
