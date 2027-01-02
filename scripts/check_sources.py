#!/usr/bin/env python3
"""Asks each lookup source a real question and checks the answer: python3 scripts/check_sources.py

The tests use sample answers, so this is what notices a source that changed. Google Books,
TMDB, BoardGameGeek, IGDB, Discogs, Metron, Brickset and Numista are only asked when their HOARDSTUFF_ keys are
set, and it only looks things up with them. Services whose keys cost money are left out."""

import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hoardstuff.settings")
os.environ["HOARDSTUFF_DATA_DIR"] = tempfile.mkdtemp(prefix="hoardstuff-sources-")
# This one asks by itself, so it is off until someone turns it on.
chosen = Path(os.environ["HOARDSTUFF_DATA_DIR"], "packages", "choices.json")
chosen.parent.mkdir()
chosen.write_text('{"off": [], "on": ["about-makers"], "held": {}}')

import django  # noqa: E402
import requests  # noqa: E402
from hiding import hide_keys  # noqa: E402

if __name__ == "__main__":
    hide_keys()  # before Django sets up logging, which keeps the stream it finds
django.setup()

from django.core.management import call_command  # noqa: E402

from hoardstuff import env  # noqa: E402
from hoardstuff.inventory import amazon, covers  # noqa: E402
from hoardstuff.inventory.spines import fetch as fetch_spine  # noqa: E402
from hoardstuff.lookup import (  # noqa: E402
    Candidate,
    Words,
    additions,
    again,
    asked_again,
    card_sources,
    editions,
    find,
    whole_series,
)
from hoardstuff.lookup.http import SourceError, body_of  # noqa: E402
from hoardstuff.plugins.loading import loaded  # noqa: E402

loaded()  # each service can be imported from here on
from hoardstuff_service_boardgamegeek import BoardGameGeek  # noqa: E402
from hoardstuff_service_brickset import Brickset  # noqa: E402
from hoardstuff_service_discogs import Discogs  # noqa: E402
from hoardstuff_service_google_books import GoogleBooks  # noqa: E402
from hoardstuff_service_grand_comics_database import GrandComicsDatabase  # noqa: E402
from hoardstuff_service_igdb import Igdb  # noqa: E402
from hoardstuff_service_metron import Metron  # noqa: E402
from hoardstuff_service_musicbrainz import MusicBrainz  # noqa: E402
from hoardstuff_service_numista import Numista  # noqa: E402
from hoardstuff_service_open_library import OpenLibrary  # noqa: E402
from hoardstuff_service_rebrickable import Rebrickable  # noqa: E402
from hoardstuff_service_scryfall import Scryfall  # noqa: E402
from hoardstuff_service_tcgdex import TcgDex  # noqa: E402
from hoardstuff_service_tmdb import Tmdb  # noqa: E402
from hoardstuff_service_upcitemdb import UpcItemDb  # noqa: E402
from hoardstuff_service_wikidata import Wikidata  # noqa: E402
from hoardstuff_service_ygoprodeck import YgoProDeck  # noqa: E402

from hoardstuff.plugins import running, working  # noqa: E402
from hoardstuff.plugins.looking import Thing  # noqa: E402

# source, what to ask, a word the title must have, details that must be filled in, whether it has a cover
QUESTIONS = [
    (OpenLibrary.by_identifier, ["9780441013593"], "dune", ["publisher", "pages"], True),
    (OpenLibrary.search, [Words("The Left Hand of Darkness")], "darkness", [], True),
    (MusicBrainz.by_identifier, ["724384260958"], "", ["format", "tracks"], False),
    (MusicBrainz.search, [Words("Homogenic Björk")], "homogenic", ["format", "tracks"], False),
    (Wikidata.search, [Words("Blade Runner"), "screen"], "blade runner", ["runtime", "cast"], False),
    (Wikidata.search, [Words("Catan"), "boardgames"], "catan", ["max_players", "maker"], False),
    (OpenLibrary.search, [Words(title="hobbit", maker="tolkien", publisher="allen")], "hobbit", [], True),
    (OpenLibrary.search, [Words(title="dune", maker="herbert", year=1965)], "dune", [], True),
    (MusicBrainz.search, [Words(title="homogenic", maker="björk", year=1997)], "homogenic", ["format"], False),
    (MusicBrainz.search, [Words(publisher="4AD", maker="cocteau twins")], "", ["label"], False),
    (Wikidata.search, [Words(title="heat", maker="michael mann"), "screen"], "heat", ["runtime"], False),
    (Wikidata.search, [Words(title="heat", year=1995), "screen"], "heat", ["runtime"], False),
    (Wikidata.search, [Words(maker="klaus teuber"), "boardgames"], "", ["maker"], False),
    (Wikidata.search, [Words(publisher="kosmos"), "boardgames"], "", ["publisher"], False),
    (Wikidata.search, [Words("Breath of the Wild"), "videogames"], "breath", ["maker", "publisher"], False),
    (Wikidata.search, [Words(maker="supergiant games"), "videogames"], "", ["maker"], False),
    # It allows 30 requests an hour, and these take about seven.
    (GrandComicsDatabase.search, [Words("Saga (2012) #1")], "saga", ["maker", "publisher", "series"], False),
    (GrandComicsDatabase.by_identifier, ["76194134274000811", "comics"], "", ["publisher", "series"], False),
    (Rebrickable.search, [Words("lego 10294")], "titanic", ["pieces", "maker", "year"], True),
    (Rebrickable.search, [Words(title="falcon", maker="star wars", number="75192")], "falcon", ["minifigs"], True),
    (Scryfall.search, [Words("lightning bolt")], "lightning bolt", ["kind", "rules"], True),
    (Scryfall.search, [Words(publisher="alpha", number="161")], "", ["rarity", "artist", "series", "year"], True),
    (TcgDex.search, [Words("Charizard 4/102")], "charizard", ["rarity", "artist", "series", "year"], True),
    (TcgDex.search, [Words(publisher="jungle", number="11")], "snorlax", ["rarity", "artist"], True),
    (YgoProDeck.search, [Words("dark magician")], "dark magician", ["kind", "rules"], True),
    (YgoProDeck.search, [Words("LOB-005")], "dark magician", ["rarity", "series", "year"], True),
    # What the camera finds.
    (Scryfall.by_ids, [["d573ef03-4730-45aa-93dd-e45ac1dbaf4a"], "cards"], "lightning bolt", ["rarity"], True),
    (YgoProDeck.by_ids, [["46986414", "89631139"], "cards"], "", ["kind", "rules"], True),
    (UpcItemDb.in_shops, ["029877030712"], "", [], False),
]
# The same for sources that want keys, by the environment variables that hold them.
WITH_KEYS = {
    ("GOOGLE_BOOKS_KEY",): [(GoogleBooks.by_identifier, ["9780441013593"], "dune", ["pages"], True)],
    ("TMDB_KEY",): [(Tmdb.search, [Words("Blade Runner")], "blade runner", ["runtime", "cast"], True)],
    ("BRICKSET_KEY",): [(Brickset.search, [Words("75192")], "falcon", ["pieces", "minifigs"], True)],
    ("BGG_TOKEN",): [(BoardGameGeek.search, [Words("Catan")], "catan", ["max_players", "complexity"], True)],
    ("IGDB_CLIENT_ID", "IGDB_CLIENT_SECRET"): [
        (Igdb.search, [Words("Breath of the Wild")], "breath", ["maker", "genre"], True),
        (Igdb.search, [Words(maker="supergiant games", year=2020)], "", ["publisher"], True),
    ],
    ("DISCOGS_CLIENT_ID", "DISCOGS_CLIENT_SECRET"): [
        (Discogs.search, [Words(title="homogenic", maker="björk")], "homogenic", ["tracks"], False)
    ],
    ("METRON_TOKEN",): [(Metron.search, [Words("Saga (2012) #1"), "comics"], "saga", ["maker", "publisher"], True)],
}


# What some keys look like, to tell one that was copied wrong from one that isn't known there.
LOOKS = {
    "GOOGLE_BOOKS_KEY": r"AIza[\w-]{35}|AQ\.[\w-]+",
    "BGG_TOKEN": r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}",
    "DISCOGS_CLIENT_ID": r"[A-Za-z]{20}",
    "DISCOGS_CLIENT_SECRET": r"[A-Za-z]{32}",
}


def looks_right(name: str) -> bool:
    return bool(re.fullmatch(LOOKS[name], env.get(name)))


def saying_why(send):
    """Sends a request, and prints what a source says when it refuses one. Everyone can read this, so long
    numbers are left out: they can be those of someone's account."""

    def sent(*args, **kwargs):
        answer = send(*args, **kwargs)
        if answer.status_code in (400, 401, 403):
            said = " ".join(re.sub(r"<[^>]*>", " ", body_of(answer, 2000).decode(errors="replace")).split())
            print("  it says:", re.sub(r"\d{5,}", "***", said)[:400] or "nothing")
        return answer

    return sent


def with_keys() -> list:
    """What to ask the sources whose keys are there. It says which are left out."""
    for name in LOOKS:
        if env.get(name) and not looks_right(name):
            print(f"::warning title=Keys::HOARDSTUFF_{name} doesn't look like such a key usually does")
    asked = []
    for names, questions in WITH_KEYS.items():
        if lacking := [f"HOARDSTUFF_{name}" for name in names if not env.get(name)]:
            print(f"Not asked, {questions[0][0].__self__.name}: no {' or '.join(lacking)}")
        else:
            asked += questions
    return asked


def problem(ask, words, title, details, cover) -> str:
    try:
        found = ask(*words)
    except SourceError as error:
        return str(error)
    if not found:
        return "nothing found"
    first = found[0]
    # Not lookup.enrich, which keeps quiet about a source that is busy.
    try:
        first = loaded().plugins[first.source].enrich(first)
    except SourceError as error:
        return f"looking closer: {error}"
    print(f"  {len(found)} found. First: {first}"[:900])
    if title not in first.title.lower():
        return f"unexpected title {first.title!r}"
    if missing := [key for key in details if not (first.data.get(key) or getattr(first, key, ""))]:
        return f"missing {', '.join(missing)}"
    if first.pictures:
        address, picture = covers.fetch(first.pictures) or ("", None)
        print(f"  cover: {picture.size} from {address}" if picture else "  no cover")
        if cover and not picture:
            return "the cover didn't load"
    if first.source in asked_again():
        try:
            now = again(first.source, first.source_id, words[-1])
        except SourceError as error:
            return f"asked again: {error}"
        if not now or title not in now.title.lower():
            return f"asked again for {first.source_id}, it gave {now}"
    return ""


# The name of a series, one thing in it, the kind, how many things it has at least, and one of them
SERIES = [
    ("Discworld", Candidate("Small Gods", "", series="Discworld", maker="Terry Pratchett"), "books", 30, "mort"),
    (
        "Earthsea",
        Candidate("A Wizard of Earthsea", "", series="Earthsea", maker="Ursula K. Le Guin"),
        "books",
        4,
        "tehanu",
    ),
    ("Dune", Candidate("Dune Messiah", "", series="Dune", maker="Frank Herbert"), "books", 5, "children of dune"),
    (
        "Ghostbusters",
        Candidate("Ghostbusters", "", series="Ghostbusters", maker="Ivan Reitman", year=1984),
        "screen",
        3,
        "ghostbusters ii",
    ),
    (
        "Magic 2010",
        Candidate("Lightning Bolt", "", series="Magic 2010", series_number="146", maker="Magic: The Gathering"),
        "cards",
        240,
        "serra angel",
    ),
    ("Jungle", Candidate("Snorlax", "", series="Jungle", series_number="11", maker="Pokémon"), "cards", 60, "eevee"),
    (
        "Legend of Blue Eyes White Dragon",
        Candidate(
            "Dark Magician",
            "",
            series="Legend of Blue Eyes White Dragon",
            series_number="LOB-005",
            maker="Yu-Gi-Oh!",
        ),
        "cards",
        100,
        "blue-eyes white dragon",
    ),
    ("Portal", Candidate("Portal 2", "", series="Portal", maker="Valve", year=2011), "videogames", 2, "portal"),
]
# And what one maker made: an artist or a theme.
MADE_BY = [
    ("Björk", Candidate("Homogenic", "", maker="Björk", year=1997), "music", 8, "vespertine"),
    ("Icons", Candidate("Titanic", "", maker="Icons", data={"set_number": "10294"}), "lego", 40, "titanic"),
]
if METRON := env.get("METRON_TOKEN"):
    # The server has none for everyone, so this is as if whoever runs the check had entered theirs.
    Metron.lookup_login = classmethod(lambda cls: ("", METRON))
    SERIES.append(
        (
            "Saga (2012)",
            Candidate("Saga #1", "", series="Saga (2012)", series_number="1", data={"format": "Single issue"}),
            "comics",
            60,
            "saga #54",
        )
    )


def check_series() -> int:
    """How many of the series aren't listed as they should be."""
    failed = 0
    for name, thing, kind, least, one, by in [*((*one, "") for one in SERIES), *((*one, "maker") for one in MADE_BY)]:
        try:
            whole = whole_series(name, [thing], kind, by)
        except SourceError as error:
            print(f"::warning title=Series::{name}: {error}")
            continue
        members = whole.members if whole else []
        print(f"Series {name}, {len(members)} from {whole and whole.source}:")
        for member in members[:60]:
            print(f"  {member.number or '-'} {member.title} ({member.date}) {member.maker}{' *' * member.beside}")
        counted = [member.title.lower() for member in members if not member.beside]
        if len(counted) < least or one not in counted or len(set(counted)) * 2 < len(counted):
            failed += 1
            print(f"::error title=Series::{name} has {len(counted)} counted things, or lacks {one!r}")
    return failed


def check_additions() -> int:
    """Whether a source still says what was made for well-known games. One may lack a game, but not all of them."""
    known, busy = 0, False
    for kind, title, year in (
        ("boardgames", "Catan", 1995), ("boardgames", "Carcassonne", 2000), ("boardgames", "Dominion", 2008),
        ("videogames", "The Witcher 3: Wild Hunt", 2015), ("videogames", "The Elder Scrolls V: Skyrim", 2011),
    ):  # fmt: skip
        game = Candidate(title, "", year=year)
        try:
            whole = additions(game, kind)
            there = "" if whole else f" (the game at Wikidata: {Wikidata._number_of(game, kind) or 'not found'})"
        except SourceError as error:
            print(f"::warning title=Expansions::{title}: {error}")
            busy = True
            continue
        members = whole.members if whole else []
        known += bool(members)
        print(f"What goes with {title}, {len(members)} from {whole and whole.source}{there}:")
        for member in members[:20]:
            print(f"  {member.title} ({member.date}){' *' * member.beside}")
    if not known and not busy:
        print("::error title=Expansions::no source has any for any of these games")
    return int(not known and not busy)


def check_amazon() -> int:
    """How many sources no longer give Amazon's number for any of the editions of something well known."""
    failed = 0
    for source, look in (
        (MusicBrainz, lambda: MusicBrainz.search(Words(title="nevermind", maker="nirvana", year=1991))),
        (OpenLibrary, lambda: OpenLibrary.editions(OpenLibrary.search(Words("The Hobbit Tolkien"))[0])[0]),
        (UpcItemDb, lambda: UpcItemDb.in_shops("029877030712")),
    ):
        try:
            found = look()
        except SourceError as error:
            print(f"::warning title={source.name}::Amazon's numbers: {error}")
            continue
        known = [(one.title, one.amazon) for one in found if amazon.parse(one.amazon)]
        print(f"Amazon's numbers from {source.name}: {len(known)} of {len(found)}, such as {known[:3]}")
        if not known:
            failed += 1
            print(f"::error title={source.name}::no numbers of Amazon's")
    return failed


def check_coin() -> int:
    """Whether Numista still says what a coin is worth, in two of the 2,000 requests a month that a key gives. Its
    licence forbids publishing what it says, and everyone can read this log: so never print the price."""
    if not (key := env.get("NUMISTA_KEY")):
        print("Not asked, Numista: no HOARDSTUFF_NUMISTA_KEY")
        return 0
    # In HoardStuff everyone has their own. Here there is nobody, so it comes from the environment.
    Numista.lookup_login = classmethod(lambda cls: ("", key))
    coin = {"numista": "1492", "grade": "Very fine", "mint_mark": "S"}
    try:
        worth = Numista().worth(Thing("Morgan Dollar", "coins", year=1881, data=coin), "USD")
    except SourceError as error:
        busy = error.status in (0, 429) or error.status >= 500
        print(f"::{'warning' if busy else 'error'} title=Numista::{error}")
        return int(not busy)
    if not worth or worth.amount <= 0 or worth.currency != "USD":
        print("::error title=Numista::no price for a well-known coin")
        return 1
    print("Numista says what a coin is worth")
    return 0


def show_what_shops_say() -> None:
    """How shops sort things, which the scanner goes by: `sold_as` in the packages of the types. Only shown, since
    they answer few questions a day and not about everything."""
    for code in ("673419340526", "883929665310", "711719541028", "093624932147", "820650853098", "9780441013593"):
        found = find("barcode", code)
        print("A shop's words for", code, "are", found.shop, "so it is for", found.sold_as, *found.problems)


# Who made things, and when they were born: what the plugin About the makers finds by name.
MAKERS = [
    ("books", "Ursula K. Le Guin", "1929-10-21"), ("books", "J.R.R. Tolkien", "1892-01-03"),
    ("comics", "Art Spiegelman", "1948-02-15"), ("music", "Björk", "1965-11-21"), ("music", "Daft Punk", ""),
    ("screen", "Ridley Scott", "1937-11-30"), ("boardgames", "Klaus Teuber", "1952-06-25"),
    ("art", "Vincent van Gogh", "1853-03-30"),
]  # fmt: skip
# Shown only, to see how many it finds of what people have.
MORE_MAKERS = {
    "books": ["Martha Wells", "Neal Stephenson", "Terry Pratchett", "Robin Wall Kimmerer", "Andy Weir"],
    "comics": ["Jeff Smith", "Matt Fraction"], "music": ["Pink Floyd", "Joni Mitchell", "John Coltrane", "R.E.M."],
    "screen": ["Denis Villeneuve", "Jonathan Lynn", "Joel Coen"], "boardgames": ["Uwe Rosenberg", "Cole Wehrle"],
}  # fmt: skip


def check_makers() -> int:
    installed, failed = running.loaded()["about-makers"], 0
    find_maker = sys.modules[type(installed.feature).__module__].find
    work = working.Work(installed)
    try:
        for kind, name, born in MAKERS:
            found = find_maker(work, name, kind)
            print(f"{name}:", found)
            if not found.get("page") or found["born"] != born:
                failed += 1
                print(f"::error title=About the makers::{name} ({kind}): {found}")
                asked = {"action": "wbsearchentities", "search": name, "language": "en", "limit": 10, "format": "json"}
                answer = work.ask("https://www.wikidata.org/w/api.php", asked)
                print([(one["id"], one.get("label"), one.get("description")) for one in answer["search"]])
        for kind, names in MORE_MAKERS.items():
            for name in names:
                print(f"{name}:", find_maker(work, name, kind) or "not sure who")
    except SourceError as error:
        print(f"::warning title=About the makers::{error}")
    return failed


def main() -> None:
    call_command("migrate", verbosity=0)
    requests.get, requests.post = saying_why(requests.get), saying_why(requests.post)
    failed, answered, hiccups = 0, set(), []
    for ask, words, *expected in [*QUESTIONS, *with_keys()]:
        print(f"{ask.__self__.name}, {ask.__name__}: {', '.join(map(str, words))}")
        name, wrong = ask.__self__.name, problem(ask, words, *expected)
        if not wrong:
            answered.add(name)
        elif name == BoardGameGeek.name and "refused" in wrong and not looks_right("BGG_TOKEN"):
            # They look at each application themselves, so something else stands in for the token until then.
            print(f"::warning title={name}::{wrong} It isn't a token yet.")
        elif re.search(r"\(5\d\d\)|could not be reached|cover didn't load|too many requests", wrong):
            hiccups.append((name, wrong))
        else:
            failed += 1
            print(f"::error title={name}::{ask.__name__}({', '.join(map(str, words))}): {wrong}")
    # A source that answered something else in this run was only slow or busy. One that answered
    # nothing may have moved, except MusicBrainz, which often turns away GitHub's shared addresses, and one that
    # says those have used up what it allows in a day, as UPCitemdb does.
    for name, wrong in hiccups:
        passing = name in answered or "(503)" in wrong or "too many requests" in wrong
        failed += not passing
        print(f"::{'warning' if passing else 'error'} title={name}::{wrong}")
    # The whole way, for a thing whose database doesn't know barcodes.
    result = find("boardgames", "029877030712")
    print("Barcode to game:", result.product, "->", [c.title for c in result.candidates], result.problems)
    failed += not (result.product or any("too many requests" in problem for problem in result.problems))
    # A video game's barcode, and the platforms Wikidata has for one.
    result = find("videogames", "045496590420")
    print("Barcode to video game:", result.product, "->", result.candidates[:3], result.problems)
    game = next((c for c in find("videogames", "Breath of the Wild").candidates if c.platforms), None)
    print("Platforms:", game and game.platforms)
    failed += not game or "Nintendo Switch" not in game.platforms
    # Spines of a few albums. Not every one has a picture of it, but the archive should answer and some should.
    spines, asked = 0, 0
    for words in ("Homogenic Björk", "OK Computer Radiohead", "Nevermind Nirvana", "Discovery Daft Punk"):
        try:
            for album in MusicBrainz.search(Words(words)):
                where, picture, asked = MusicBrainz.spine(album.source_id), None, asked + 1
                if where:
                    picture = fetch_spine("musicbrainz", album.source_id)
                    spines += bool(picture)
                    print(f"Spine of {album.title} ({album.source_id}): {picture and picture.size}, {where}")
        except SourceError as error:
            print(f"::warning title=Spines::{words}: {error}")
    print(f"{spines} spines for {asked} albums")
    failed += asked > 20 and not spines
    # A card in every game that has a source, and its printings.
    result = find("cards", "dragon")
    print("Cards:", [(c.title, c.maker) for c in result.candidates], result.problems)
    failed += len({c.maker for c in result.candidates}) < len(card_sources())
    for source, name in ((Scryfall, "Lightning Bolt"), (YgoProDeck, "Dark Magician")):
        first = source.search(Words(name))[0]
        failed += first.title != name  # and not a card with a longer name
        prints = editions(first, Words())
        print(f"Printings of {name}:", len(prints.candidates), prints.candidates[:2], prints.problems)
        failed += not any(c.series and c.series_number and c.year for c in prints.candidates)
    # The early sets that a photo can't tell apart, and what each says to look for.
    alpha = Scryfall.search(Words("Lightning Bolt", publisher="lea"))[0]
    groups = Scryfall().look_alikes(alpha)
    for group in groups:
        print("Look alike:", [(c.series, c.series_number, c.how_to_tell) for c in group])
    named = {c.series for group in groups for c in group}
    early = {f"Limited Edition {name}" for name in ("Alpha", "Beta")} | {"Unlimited Edition", "Revised Edition"}
    failed += not early <= named or not all(c.how_to_tell for group in groups for c in group)
    first = TcgDex.search(Words("Charizard 4/102"))[0]
    print("Charizard 4/102 is from", first.series)
    failed += first.series != "Base Set"
    # What cards sell for.
    for source, asked, finish in (
        (Scryfall, Words(publisher="m10", number="146"), "Foil"), (TcgDex, Words("Charizard 4/102"), "Foil"),
        (YgoProDeck, Words("LOB-005"), ""),
    ):  # fmt: skip
        card = source.search(asked)[0]
        thing = Thing(card.title, "cards", card.source, card.source_id, data={"finish": finish})
        price = source().worth(thing, "USD")
        print(f"{card.title} from {source.name} is worth {price}")
        failed += not price or price.amount <= 0
        if source.prices_together:
            both = source().worths([thing, thing], "USD")
            print("Asked about several at once:", both)
            failed += both != [price, price]
    # From a book's title to the copy in hand.
    work = find("books", "The Hobbit Tolkien").candidates[0]
    copies = editions(work, Words(publisher="Houghton"))
    print(f"Editions of {work.title}, {copies.total or 'all'}:", copies.candidates[:3], copies.problems)
    failed += not any(c.identifier and c.data["publisher"] for c in copies.candidates)
    failed += check_series()
    failed += check_additions()
    failed += check_amazon()
    failed += check_coin()
    failed += check_makers()
    show_what_shops_say()
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
