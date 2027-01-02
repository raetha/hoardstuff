"""Finding someone in Wikidata by name.

A name alone isn't enough: there are footballers called like writers. So what Wikidata says in a few words about who it
found has to name the trade, as in "American writer". When two fit, nobody is taken."""

import re

from hoardstuff.plugins.features import Work, plain

ADDRESS = "https://www.wikidata.org/w/api.php"
# What its description has to have in it, by the kind of thing that they made.
WRITERS = (
    "author", "biographer", "cartoonist", "essayist", "historian", "illustrator", "journalist", "novelist",
    "philosopher", "playwright", "poet", "writer",
)  # fmt: skip
TRADES = {
    "books": WRITERS,
    "comics": (*WRITERS, "artist", "mangaka"),
    "music": (
        "band", "cellist", "choir", "composer", "conductor", "dj", "duo", "ensemble", "girl group", "guitarist",
        "music group", "musical group", "musician", "orchestra", "pianist", "quartet", "rapper", "saxophonist",
        "singer", "singer-songwriter", "songwriter", "trio", "trumpeter", "violinist",
    ),
    "screen": ("director", "filmmaker"),
    "boardgames": ("game designer", "game author", "game inventor", "game developer"),
    "art": ("artist", "engraver", "illustrator", "painter", "photographer", "printmaker", "sculptor"),
}  # fmt: skip
MOST = 5  # with one name and the same trade: more are never told apart
HUMAN = "Q5"
SOMEONE_ELSE = re.compile(r"\b(?:of|by|for|to) (?:the|an?)\b")  # "art dealer, cousin of the painter" is no painter
DAY = re.compile(r"\+(\d{4})-(\d\d)-(\d\d)T", re.ASCII)


def _fits(one: dict, name: str, trades: tuple[str, ...]) -> bool:
    """Whether a result of a search is called exactly this, and has the trade."""
    about = SOMEONE_ELSE.split(str(one.get("description") or "").casefold())[0]
    called = [one.get("label"), (one.get("match") or {}).get("text"), *(one.get("aliases") or [])]
    return plain(name) in {plain(str(text)) for text in called if text} and any(
        re.search(rf"\b{re.escape(trade)}\b", about) for trade in trades
    )


def _is_human(entity: dict) -> bool:
    kinds = [(one.get("mainsnak") or {}).get("datavalue") or {} for one in (entity.get("claims") or {}).get("P31", [])]
    return any((kind.get("value") or {}).get("id") == HUMAN for kind in kinds)


def _day(entity: dict, claim: str) -> str:
    """The day or the year of something in someone's life: "1929-10-21", "1929", or nothing when it isn't sure."""
    days = set()
    for one in (entity.get("claims") or {}).get(claim, []):
        value = ((one.get("mainsnak") or {}).get("datavalue") or {}).get("value") or {}
        if one.get("rank") == "deprecated" or not (found := DAY.match(str(value.get("time")))):
            continue
        # 11 is a day and 9 a year. Before 1583 a day is often in the other calendar.
        whole = value.get("precision") == 11 and int(found[1]) > 1582
        if whole or value.get("precision") in (9, 10, 11):
            days.add((one.get("rank") == "preferred", "-".join(found.groups()) if whole else found[1]))
    best = {day for preferred, day in days if preferred} or {day for _preferred, day in days}
    if len(best) == 1:
        return best.pop()
    years = {day[:4] for day in best}
    return years.pop() if len(years) == 1 else ""


def find(work: Work, name: str, kind: str) -> dict:
    """What there is about who made a thing of this kind, or {}."""
    asked = {"action": "wbsearchentities", "search": name, "language": "en", "uselang": "en", "type": "item"}
    answer = work.ask(ADDRESS, asked | {"limit": 10, "format": "json"})
    fits = [one for one in (answer or {}).get("search", []) if _fits(one, name, TRADES[kind])]
    # Who is really called that goes before someone who also is.
    fits = [one for one in fits if plain(str(one.get("label"))) == plain(name)] or fits
    if not 0 < len(fits) <= MOST:
        return {}
    ids = "|".join(str(one.get("id")) for one in fits)
    asked = {"action": "wbgetentities", "ids": ids, "props": "claims|sitelinks", "sitefilter": "enwiki"}
    answer = work.ask(ADDRESS, asked | {"format": "json"})
    entities = (answer or {}).get("entities", {})
    # A painting of a painter has their name too. Only music is made by bands, which are of many kinds there.
    fits = [one for one in fits if kind == "music" or _is_human(entities.get(one.get("id")) or {})]
    if len(fits) != 1:
        return {}
    item = str(fits[0].get("id"))
    entity = entities.get(item) or {}
    page = (entity.get("sitelinks") or {}).get("enwiki") or {}
    return {
        "item": item, "about": str(fits[0]["description"]), "page": str(page.get("title") or ""),
        "born": _day(entity, "P569"), "died": _day(entity, "P570"),
    }  # fmt: skip
