#!/usr/bin/env python3
"""Times the pages people wait for, with collections of 5,000 books, as many coins and as many board games:
.venv/bin/python scripts/measure.py [things]

Uses a new SQLite database in a temporary folder, or the empty one that HOARDSTUFF_MEASURE_DATABASE_URL names.
docs/audits.md has the figures of each review to compare with."""

import os
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["DJANGO_SETTINGS_MODULE"] = "tests.settings"
folder = tempfile.TemporaryDirectory(prefix="hoardstuff-measure-")
os.environ["HOARDSTUFF_DATA_DIR"] = folder.name
os.environ["HOARDSTUFF_DATABASE_URL"] = os.environ.get("HOARDSTUFF_MEASURE_DATABASE_URL", "")

import django  # noqa: E402

django.setup()

from django.core.management import call_command  # noqa: E402
from django.db import connection, transaction  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import CaptureQueriesContext  # noqa: E402
from django.utils import timezone  # noqa: E402

from hoardstuff import kept  # noqa: E402
from hoardstuff.accounts.models import User  # noqa: E402
from hoardstuff.groups.models import Group  # noqa: E402
from hoardstuff.importing.saving import bring_in  # noqa: E402
from hoardstuff.inventory import additions, places  # noqa: E402
from hoardstuff.inventory.models import AdditionList, Collection, CollectionType, Item  # noqa: E402
from hoardstuff.lists.keeping import Lists, put  # noqa: E402
from hoardstuff.plugins import Record  # noqa: E402

TIMES = 5
SUBJECTS = ("Fantasy", "Crime", "History", "Travel", "Poetry", "Science", "Horror", "Cooking")


def fill(total: int) -> tuple[User, Collection]:
    """A household where one person has a very large collection, shared with the other."""
    alex, sam = (
        User.objects.create_user(name, f"{name}@example.org", "a-long-secret", name=name) for name in ("Alex", "Sam")
    )
    family = Group.objects.create(name="Family")
    for person in (alex, sam):
        family.people.create(user=person, manager=person == alex)
    shelf = Collection.objects.create(owner=alex, name="Books", type=CollectionType.objects.get(slug="books"))
    shelf.memberships.create(group=family, role="member")
    rooms = [places.from_text(f"Home > Room {n // 8} > Shelf {n % 8}", family) for n in range(40)]
    for n in range(total):
        item = Item(
            collection=shelf, added_by=alex, title=f"Book {n * 7919 % total} of many", maker=f"Author {n % 900}",
            year=1900 + n % 125, series=f"Series {n % 400}" if n % 3 else "", place=rooms[n % 40], price=n % 40,
            acquired_on=date(2025, 1, 1) - timedelta(days=n % 4000), store=f"Shop {n % 30}",
            data={
                "format": ("Paperback", "Hardcover", "Ebook")[n % 3], "pages": 80 + n % 900,
                "publisher": f"Publisher {n % 200}", "subjects": [SUBJECTS[n % 8], SUBJECTS[n // 8 % 8]],
            },
        )  # fmt: skip
        item.save()
    return alex, shelf


def fill_coins(alex: User, total: int) -> tuple[Collection, int]:
    """As many coins, and one of our books for them."""
    shelf = Collection.objects.create(owner=alex, name="Coins", type=CollectionType.objects.get(slug="coins"))
    for n in range(total):
        Item.objects.create(
            collection=shelf, title=("Lincoln cent", "Jefferson nickel", "Loonie")[n % 3], year=1909 + n % 100,
            maker="Canada" if n % 3 == 2 else "United States",
            data={"face_value": ("1 cent", "5 cents", "1 dollar")[n % 3], "mint_mark": ("", "D", "S")[n // 3 % 3]},
        )  # fmt: skip
    return shelf, shelf.slot_books.create(name="Cents", printed="us-cent-wheat").pk


def fill_games(alex: User, total: int) -> Collection:
    """As many board games, four in five of which are expansions, and what a source lists for each game."""
    shelf = Collection.objects.create(owner=alex, name="Games", type=CollectionType.objects.get(slug="board-games"))
    for n in range(total // 5):
        game = Item.objects.create(collection=shelf, title=f"Game {n}", year=1990 + n % 35, source="wikidata")
        for part in "ABCD":
            Item.objects.create(collection=shelf, title=f"Game {n}: Part {part}", data={"format": "Expansion"})
        listed = [{"title": f"Game {n}: Part {part}", "source_id": f"{n}{part}"} for part in "ABCDEFGH"]
        AdditionList.objects.create(item=game, source="wikidata", members=listed, checked_at=timezone.now())
    return shelf


def timed(name: str, work, before=lambda: None) -> None:
    work()  # the first time also loads templates
    spent = []
    for _ in range(TIMES):
        before()
        begun = time.perf_counter()
        work()
        spent.append(time.perf_counter() - begun)
    before()
    with CaptureQueriesContext(connection) as queries:
        size = work()
    print(f"{name:<34}{sorted(spent)[TIMES // 2] * 1000:>7.0f} ms {len(queries):>4} queries {size / 1024:>7.0f} KB")


def main() -> None:
    total = int(sys.argv[1]) if len(sys.argv) > 1 else 5000
    call_command("migrate", verbosity=0)
    with transaction.atomic():
        alex, shelf = fill(total)
        coins, book = fill_coins(alex, total)
        games = fill_games(alex, total)
    client = Client()
    client.force_login(alex)

    def page(address):
        def get():
            answer = client.get(address)
            assert answer.status_code == 200, (address, answer.status_code)
            return len(b"".join(answer.streaming_content) if answer.streaming else answer.content)

        return get

    best = Lists(alex).named("Best")
    put(best, shelf.items.values_list("pk", flat=True))
    best.public_token = "open"
    best.save()

    game = games.items.get(title="Game 1").pk
    here, thing = f"/collections/{shelf.pk}/", shelf.items.first().pk
    pages = {
        "Home": "/", "A collection": here, "A collection, as a list": f"{here}?view=list",
        "A collection, as series": f"{here}?view=series", "A collection, as editions": f"{here}?view=editions",
        "A collection, searched": f"{here}?q=book+42", "A thing": f"/items/{thing}/",
        "Editing a thing": f"/items/{thing}/edit/",
        "Search": "/search/?q=book+42", "Search, everything": "/search/", "Statistics": "/statistics/",
        "Places": "/places/", "Lists": "/lists/", "A list": f"/lists/{best.pk}/",
        "A list, by its link": "/shared/list/open/", "A list, by its link, searched": "/shared/list/open/?q=book+42",
        "Coins, as a tray": f"/collections/{coins.pk}/?part=unitedstates",
        "A coin book": f"/collections/{coins.pk}/books/{book}/",
        "Starting a coin book": f"/collections/{coins.pk}/books/new/",
        "Games": f"/collections/{games.pk}/", "A game": f"/items/{game}/",
        "What goes with a game": f"/items/{game}/additions/",
        "Export, JSON": f"/export/file/?collection={shelf.pk}&format=json",
        "Export, Excel": f"/export/file/?collection={shelf.pk}&format=xlsx",
    }  # fmt: skip
    print(f"With {total:,} books in one collection, as many coins in another, and as many games")
    for name, address in pages.items():
        timed(name, page(address))
    for name in ("Search, everything", "Statistics"):  # with nothing kept in memory: see hoardstuff/kept.py
        timed(f"{name}, after a change", page(pages[name]), before=kept.changed)

    records = [("goodreads", Record(title=f"New {n}", maker="Someone", source_id=str(n))) for n in range(1000)]
    begun = time.perf_counter()
    bring_in(shelf, records, by=alex)
    print(f"{'Bringing in 1,000 more':<34}{(time.perf_counter() - begun) * 1000:>7.0f} ms")
    records = [
        ("bgg", Record(title=f"Game {n}: Part Z", source_id=f"{n}Z", data={"format": "Expansion"}))
        for n in range(1000)
    ]  # fmt: skip
    begun = time.perf_counter()
    bring_in(games, records, by=alex)
    print(f"{'Bringing in 1,000 expansions':<34}{(time.perf_counter() - begun) * 1000:>7.0f} ms")
    new = Item.objects.create(collection=games, title="Something else")
    timed("Looking for it in every list", lambda: additions.find_listed(new) or 0)


if __name__ == "__main__":
    main()
