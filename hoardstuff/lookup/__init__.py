"""Finds a thing's details from its barcode, ISBN or title.

The sources are plugins. find() asks those that suit a kind of collection, in order of their rank, and
stops at the first that answers. A source that fails is named in the result, never raised."""

import logging
import re
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from itertools import zip_longest

from django.utils.translation import gettext as _

from hoardstuff import card_games, packages
from hoardstuff.inventory import identifiers, seasons

from . import doubt, platforms
from .candidate import BadCandidate, Candidate
from .http import SourceError
from .series import NUMBERED, Member, WholeSeries, numbers_between, plain_title
from .spine import Spine
from .words import Words

__all__ = [
    "ASKS", "BadCandidate", "Candidate", "Member", "NUMBERED", "Result", "SourceError", "Spine", "WholeSeries",
    "Words", "additions", "again", "asked_again", "card_sources", "credit", "details_from", "editions",
    "enrich", "find", "how_to_tell", "how_to_tell_finish", "kinds_with_additions", "kinds_with_series", "knows",
    "knows_barcodes", "numbers_between", "product_title", "ready", "set_of", "simple", "sold_as", "source_name",
    "spine", "whole_series", "with_spines", "series_with_a_key", "small_print",
]  # fmt: skip

log = logging.getLogger(__name__)
PAGE = 10  # results to a page
NAME = 500  # letters of a shop's words that are looked at
MOST_EDITIONS = 5000  # of one work
# What a search can be narrowed by, and what each is called, in English.
ASKS = packages.of_each("asks")


@dataclass
class Result:
    query: str
    page: int = 1
    identifier: str | None = None
    candidates: list[Candidate] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    product: str = ""  # what a shop calls the scanned thing, when that is all the barcode gave
    sold_as: list[str] = field(default_factory=list)  # the kinds of collection that the shop's words are about
    shop: tuple[str, str] = ("", "")  # those words, and how the shop sorts it
    more: bool = False  # another page of results is likely
    of: Candidate | None = None  # the book or game these are editions of
    seasons: dict = field(default_factory=dict)  # those of the series it is about: {number: year or None}
    others: list = field(default_factory=list)  # sources worth asking too, as (key, name)
    pictured: bool = False  # found by what a card looks like
    look_alikes: bool = False  # and some of them can't be told apart by that
    likeliest: int = 0  # how many of the first ones it most likely is, after a closer look at the whole card
    told_by: str = ""  # and what on the card told that, see by_picture.TOLD_BY
    guess: int = 0  # which of the guesses at where the card is was right
    total: int = 0  # how many editions the source has, when not all of them were looked through

    def ask(self, plugin, how: str, *args) -> list[Candidate]:
        try:
            found = doubt.candidates(getattr(plugin, how)(*args))
            for candidate in found:
                candidate.source = plugin.key
            return found
        except SourceError as exc:
            self.problems.append(str(exc))
        except Exception:  # a service that changed its answers, or a plugin with a mistake in it
            log.exception("%s failed", plugin.name)
            self.problems.append(_("%(name)s sent something that can't be read.") % {"name": plugin.name})
        return []

    @property
    def certain(self) -> bool:
        """One thing with exactly this barcode, so nobody needs to choose."""
        return len(self.candidates) == 1 and self.candidates[0].exact and not self.product


def every_source() -> dict:
    from hoardstuff.plugins.loading import loaded  # they import from this package

    return loaded().plugins


def _sources(how: str, kind: str = "") -> list:
    """The plugins that can be asked in this way, the one that knows most first."""
    found = [p for p in every_source().values() if p.can(how) and (not kind or kind in p.kinds) and p.ready()]
    return sorted(found, key=lambda p: p.rank)


def knows(kind: str) -> bool:
    """Whether any source looks these up, ready or not. One that only reads files, such as our own exports, doesn't."""
    asked = ("search", "by_identifier")
    return any(kind in plugin.kinds and any(map(plugin.can, asked)) for plugin in every_source().values())


def knows_barcodes() -> bool:
    """Whether any source can say what a barcode is on, whatever that is."""
    return any(plugin.can("in_shops") for plugin in every_source().values())


def asked_again() -> list[str]:
    """The sources whose own record of a thing can be asked for again."""
    return [key for key, plugin in every_source().items() if plugin.can("by_id")]


def source_name(key: str) -> str:
    return every_source()[key].name if key in every_source() else ""


def credit(key: str) -> str:
    """The words a source wants beside what it gave, if it asks for any."""
    return every_source()[key].credit if key in every_source() else ""


def _game_of(found: Candidate) -> card_games.CardGame | None:
    plugin = every_source().get(found.source)
    return plugin.game if plugin and plugin.only else None


def set_of(found: Candidate) -> str:
    plugin = every_source().get(found.source)
    return plugin.set_of(found) if plugin else ""


def how_to_tell(found: Candidate) -> str:
    """What to look for on a card to know that it is from this set, when nothing on it says so."""
    game = _game_of(found)
    return game.how_to_tell_set(set_of(found)) if game else ""


def how_to_tell_finish(found: Candidate) -> str:
    """How to know the finishes that this card came in from one another, for someone who holds it."""
    game = _game_of(found)
    return game.how_to_tell_finish(found.finishes) if game and found.finishes else ""


def small_print(source: str) -> dict:
    """What the phone needs to know to read the cards of this source."""
    plugin = every_source().get(source)
    return plugin.game.small_print.for_the_phone if plugin else {}


def card_sources() -> list:
    """The plugins that each know one card game."""
    return sorted((p for p in every_source().values() if p.only and p.site), key=lambda p: p.name.casefold())


def details_from(service: str) -> str:
    """The source that knows things by the numbers a service gave them: itself, or a plugin beside it."""
    plugin = every_source().get(service)
    source = plugin and (plugin.details_from or service)
    return source if source in asked_again() else ""


def has_editions(found: Candidate) -> bool:
    plugin = every_source().get(found.source)
    if found.show:
        return bool(plugin and plugin.can("seasons"))
    return bool(plugin and plugin.can("editions") and plugin.has_editions(found))


def _first(kind: str, result: Result, how: str, *args) -> list[Candidate]:
    """What the first source that knows it says. Not of those that know one game: see _by_words()."""
    for plugin in _sources(how, kind):
        if plugin.only:
            continue
        if found := result.ask(plugin, how, *args):
            return found
    return []


def _by_words(kind: str, words: Words, result: Result, source: str = "") -> list[Candidate]:
    """What a search gives. Sources that each know one game are all asked, unless someone said which game it is.
    With a *source*, only that one is."""
    if source:
        for plugin in _sources("search", kind):
            if plugin.key == source:
                found = result.ask(plugin, "search", words, kind, result.page)
                result.more = len(found) >= PAGE
                return found
        return []
    apart = [p for p in _sources("search", kind) if p.only and simple(words.maker) in simple(p.only)]
    pages = [result.ask(plugin, "search", words, kind, result.page) for plugin in apart]
    if not any(pages):
        found = _first(kind, result, "search", words, kind, result.page)
        result.more = len(found) >= PAGE
        return found
    result.more = any(len(page) >= PAGE for page in pages)
    # The best of each first, and before those the ones called exactly what was typed.
    mixed = [found for row in zip_longest(*pages) for found in row if found]
    named = simple(words.title or words.text)
    return sorted(mixed, key=lambda found: simple(found.title) != named)


def simple(text: str) -> str:
    """Only its letters and digits, so that "Pokemon" is in "Pokémon"."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if c.isalnum())


FORMATS = (("4k|ultra hd|uhd", "4K Ultra HD"), ("blu-?ray", "Blu-ray"), ("dvd", "DVD"))
SHOP_WORDS = (
    r"\b(4k|ultra ?hd|uhd|blu-?ray|dvd|digital (copy|code|hd)|widescreen|full ?screen|"
    r"(special|collector'?s|anniversary|limited|deluxe|\d+(st|nd|rd|th)) edition|\d+[- ]discs?( set)?|new|sealed)\b"
)
GAME_WORDS = r"\b((family|strategy|party|classic|cooperative|adult) )*(board|card|tabletop|dice) games?\b"
VIDEO_GAME_WORDS = r"\b(video ?games?|(us|uk|eu|international|standard|physical) (version|edition)|region free)\b"
GAME_TAIL = r"\b(for (ages|kids|adults|families|\d)|ages \d|\d+\s*(-|to)\s*\d+ players).*"


def product_title(shop_title: str, kind: str = "") -> str:
    """The name of the work in a shop's title, such as "Heat (Blu-ray + Digital) [1995]"."""
    if kind == "lego" and (number := set_number(shop_title)):
        return number
    text = platforms.from_shop(shop_title)[0] if kind == "videogames" else shop_title
    text = re.sub(r"[(\[{].*?[)\]}]", " ", text)
    if kind == "videogames":
        text = re.sub(VIDEO_GAME_WORDS, " ", text, flags=re.IGNORECASE)
    if kind == "boardgames":
        text = re.sub(GAME_TAIL, " ", text, flags=re.IGNORECASE)
        text = re.sub(GAME_WORDS, " ", text, flags=re.IGNORECASE)
    text = re.sub(SHOP_WORDS, " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*[-|/+,:]+(?=\s*$)|\s[-|/+,:]+(?=\s)", " ", text)
    return re.sub(r"\s+", " ", text).strip(" -:,") or shop_title


def set_number(shop_title: str) -> str:
    """The number of a LEGO set in a shop's title, such as "LEGO Star Wars Millennium Falcon 75192 (7541 Pieces)"."""
    text = re.sub(r"\b[\d,.]+[\s-]*(pcs?|pieces?|piezas|teile)\b", " ", shop_title, flags=re.IGNORECASE)
    found = re.findall(r"(?<![\d.,$])\d{4,7}(?![\d.,])", text)
    # A year is only the number when there is nothing else.
    return next((n for n in found if not re.fullmatch(r"(19|20)\d\d", n)), found[0] if found else "")


def _by_shop_title(kind: str, shop_title: str, result: Result) -> list[Candidate]:
    """Looks for the whole name, then for less of it: shops add words the sources don't have."""
    name = product_title(shop_title, kind)
    shorter = re.split(r"\s*[:|]\s|\s-\s", name)[0]
    for attempt in dict.fromkeys((name, shorter, " ".join(shorter.split()[:2]))):
        if found := _by_words(kind, Words(attempt), result):
            return found
        if result.problems:
            break
    return []


def sold_as(words: str, category: str = "", signs: dict[str, dict] | None = None) -> list[str]:
    """The kinds of collection that a shop's words for a thing are about, as the packages of the types say. Other
    *signs* than those of the types that are here can be given, by any name.

    The *category* counts for more than the words, since a film or a game can have LEGO in its title. When the two
    have nothing in common, either can be wrong, and both are given."""
    parts = {part.strip().casefold() for part in category[:NAME].split(">")}
    sorted_, named = [], []
    for kind, says in (packages.of_each("sold_as") if signs is None else signs).items():
        if parts & {one.casefold() for one in says.get("categories", ())}:
            sorted_.append(kind)
        if any(
            re.search(rf"(?<!\w){re.escape(one)}(?!\w)", words[:NAME], re.IGNORECASE) for one in says.get("words", ())
        ):
            named.append(kind)
    both = [kind for kind in sorted_ if kind in named]
    return both or [*sorted_, *named]


def _product_format(shop_title: str) -> str:
    return next((name for words, name in FORMATS if re.search(words, shop_title, re.IGNORECASE)), "")


def _by_product(kind: str, barcode: str, result: Result) -> list[Candidate]:
    """For sources that don't know barcodes: ask what the product is called, then look for that."""
    products = _first("", result, "in_shops", barcode)
    if products:
        category = products[0].data.pop("category", "")
        result.shop = f"{products[0].maker} {products[0].title}", str(category or "")
        result.sold_as = sold_as(*result.shop)
    if not products or kind == "barcode":
        return products
    shop_title = products[0].title[:300]
    name, held, whole = seasons.from_shop(shop_title) if kind == "screen" else (shop_title, [], False)
    found = _by_shop_title(kind, name, result)
    if not found:
        # Only a shop's name for it, so worth a look before it is saved.
        products[0].exact = False
        return products
    result.product = shop_title
    if kind == "videogames" and (platform := platforms.from_shop(shop_title)[1]):
        # A game that is known not to be on it is another one of the same name.
        found = [c.on(platform) for c in found if platform in c.platforms] or found
    if held or whole:  # so it isn't a film of that name
        shows = [c for c in found if c.show]
        found = [replace(c, whole=True, show=False) if whole else c.with_seasons(held) for c in shows] or found
    for candidate in found:
        candidate.identifier = barcode
        candidate.amazon = products[0].amazon
        candidate.exact = False
        if kind == "screen" and (fmt := _product_format(shop_title)):
            candidate.data["format"] = fmt
    return found


def ready(source: str) -> bool:
    """Whether it can be asked: some need a key first."""
    plugin = every_source().get(source)
    return bool(plugin and plugin.ready())


def find(kind: str, query: str | Words, page: int = 1, *, shops: bool = True, source: str = "") -> Result:
    """Looks up a barcode, an ISBN, or whatever words someone has for a thing.

    Without *shops*, a barcode the sources don't know isn't looked for by the name shops give it.
    With a *source*, only that one is asked for the words."""
    words = Words(query) if isinstance(query, str) else query
    result = Result(str(words), page, identifiers.parse(words.text))
    if not result.identifier:
        result.candidates = _by_words(kind, words, result, source)
        asked = {source, *(found.source for found in result.candidates)}
        offered = [plugin for plugin in _sources("search", kind) if plugin.offered and plugin.key not in asked]
        result.others = [(plugin.key, plugin.name) for plugin in offered]
        return result
    code = result.identifier
    if kind == "comics" and not identifiers.is_isbn(code):
        shops = False  # they only know the series, which has one barcode for all its issues
    found = _first(kind, result, "by_identifier", code, kind)
    result.candidates = found or (_by_product(kind, code, result) if shops else [])
    return result


def editions(work: Candidate, words: Words, page: int = 1) -> Result:
    """What someone may have of a work: the editions of a book, narrowed by publisher and year with the easiest
    to recognise first, a game on each of its platforms, or the seasons of a series."""
    result = Result(work.title, page, of=work)
    if work.platforms:
        result.candidates = [work.on(platform) for platform in work.platforms]
        return result
    try:
        if work.show:
            result.seasons = doubt.seasons(every_source()[work.source].seasons(work))
            return result
        found, total = every_source()[work.source].editions(work)
        found, total = doubt.candidates(found, MOST_EDITIONS), doubt.whole(total) or 0
    except SourceError as exc:
        result.problems.append(str(exc))
        return result
    except Exception:
        log.exception("%s failed", work.source)
        result.problems.append(
            _("%(source_name)s sent something that can't be read.")
            % {"source_name": source_name(work.source) or _("The source")}
        )
        return result
    result.total = total if total > len(found) else 0
    if words.publisher:
        wanted = words.publisher.lower()
        found = [c for c in found if wanted in f"{c.data.get('publisher') or ''}\n{c.series}".lower()]
    if words.year:
        found = [c for c in found if c.year == words.year]
    found.sort(key=lambda c: (not c.cover_url, not c.identifier, -(c.year or 0)))
    result.candidates = found[(page - 1) * PAGE : page * PAGE]
    result.more = len(found) > page * PAGE
    return result


@contextmanager
def answering(plugin):
    """Whatever goes wrong inside the block is told as a source that can't answer: SourceError."""
    try:
        yield
    except SourceError:
        raise
    except Exception as exc:
        log.exception("%s failed", plugin.name)
        raise SourceError(_("%(name)s sent something that can't be read.") % {"name": plugin.name}) from exc


def enrich(found: Candidate, *, sure: bool = False) -> Candidate:
    """Adds what the source only gives for one thing at a time. Without it, what was found still counts, unless the
    caller wants to be *sure*: then this raises SourceError."""
    if plugin := every_source().get(found.source):
        try:
            with answering(plugin):
                found = doubt.candidate(plugin.enrich(found))
        except SourceError:
            if sure:
                raise
    # Only when it is added. A season that comes out later isn't in the box.
    if found.whole and (last := seasons.count(found.data)):
        found.data[seasons.FIELD] = [str(number) for number in range(1, last + 1)]
    return found


def again(source: str, source_id: str, kind: str) -> Candidate | None:
    """What a source says now about something it found before. None when it no longer has it.

    Unlike find() this raises SourceError, so the caller knows to try later."""
    plugin = every_source().get(source)
    if not plugin or not plugin.can("by_id"):
        raise SourceError(_("The plugin this came from is no longer here."))
    with answering(plugin):
        found = plugin.by_id(source_id, kind) if source_id else None
        found = found and doubt.candidate(plugin.enrich(found))
        return found if found and found.title else None


def with_spines() -> list[str]:
    """The sources that have pictures of spines."""
    return [key for key, plugin in every_source().items() if plugin.can("spine") and plugin.ready()]


def spine(source: str, source_id: str) -> Spine | None:
    """Where a source has a picture of a thing's spine. Raises SourceError when it can't answer."""
    plugin = every_source()[source]
    with answering(plugin):
        return plugin.spine(source_id) if source_id else None


def _listing_series(kind: str = "", by: str = "", ready: bool = True) -> list:
    """The plugins that can say what is in a series, or what one maker made, the one that knows most first. The ones
    that aren't *ready* only need a key."""
    can = [
        p for p in every_source().values() if p.can("everything_of" if by else "whole_series") and p.ready() == ready
    ]
    return sorted((p for p in can if not kind or kind in (p.series_kinds or p.kinds)), key=lambda p: p.rank)


def kinds_with_series(by: str = "") -> set[str]:
    """The kinds of collection for which a source can say what is in a series, or what one maker made."""
    return {kind for plugin in _listing_series(by=by) for kind in plugin.series_kinds or plugin.kinds}


def series_with_a_key(kind: str, by: str = ""):
    """The source that could say what is in a series if someone enters a key for it, or None."""
    return next((plugin for plugin in _listing_series(kind, by, ready=False) if plugin.lookup_key), None)


def _knows_game(plugin, things: list[Candidate]) -> bool:
    """A source of one card game isn't asked for the sets of another."""
    games = {plain_title(thing.maker) for thing in things if thing.maker}
    return not plugin.only or not games or plain_title(plugin.only) in games


def whole_series(name: str, things: list[Candidate], kind: str, by: str = "") -> WholeSeries | None:
    """Everything in a series that someone has these things of, or with *by* "maker" everything that one maker made.
    None when no source lists it.

    A list with none of their things in it is about another series of that name, so it doesn't count. Raises
    SourceError when a source that may know it couldn't answer."""
    trouble = None
    for plugin in _listing_series(kind, by):
        if not _knows_game(plugin, things):
            continue
        try:
            whole = (plugin.everything_of if by else plugin.whole_series)(name, things, kind)
            if not whole or not whole.members:
                continue
            whole = doubt.series(whole)
            whole.source, whole.kind, whole.by = plugin.key, kind, by
            if whole.tidy().matches(things):
                return whole
        except SourceError as exc:
            trouble = trouble or exc
            continue
        except Exception:
            log.exception("%s failed", plugin.name)
            trouble = trouble or SourceError(_("%(name)s sent something that can't be read.") % {"name": plugin.name})
    if trouble:
        raise trouble
    return None


def kinds_with_additions() -> set[str]:
    """The kinds of collection for which a source can say what was made to go with a thing."""
    return {kind for plugin in _sources("additions") for kind in plugin.kinds}


def additions(thing: Candidate, kind: str) -> WholeSeries | None:
    """The expansions and add-ons of a game, by the first source that knows any. None when no source does.

    Raises SourceError when one that may know couldn't answer."""
    trouble = None
    for plugin in _sources("additions", kind):
        try:
            with answering(plugin):
                if (whole := plugin.additions(thing, kind)) and whole.members:
                    whole.source = plugin.key
                    return doubt.series(whole).tidy()
        except SourceError as exc:
            trouble = trouble or exc
    if trouble:
        raise trouble
    return None
