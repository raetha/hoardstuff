"""Bringing back what was exported: nothing is lost, nothing comes twice, and nobody gets to do more that way."""

import io
import json
import zipfile
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from django.apps import apps
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import models
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from hoardstuff import siteconfig
from hoardstuff.accounts.middleware import BodyLimitMiddleware
from hoardstuff.bundles import keeping as bundles
from hoardstuff.bundles.kinds import named
from hoardstuff.bundles.models import Bundle
from hoardstuff.files import keeping
from hoardstuff.importing import bringing_back, receiving
from hoardstuff.importing.models import Restoring, Unfilled, Upload, clear_uploads, folder
from hoardstuff.inventory import additions, boxes, covers, details, places, removing, spines
from hoardstuff.inventory.models import Addition, AdditionList, Collection, CollectionType, Item, PersonalType, Place
from hoardstuff.lending.models import Loan
from hoardstuff.lists.keeping import favorites_of, put
from hoardstuff.lists.models import ThingList
from hoardstuff.seeing.models import Keywords
from hoardstuff.tracking.models import OutsideId
from hoardstuff.wishes.models import Gift, Wish, WishLink, WishList

LONG_AGO = datetime(2025, 3, 4, 5, 6, 7, tzinfo=UTC)

# Every table with something that people put in, by what an export has to hold of it. A new column has to come back,
# or be named here with why it doesn't.
WORKED_OUT = {
    "id",
    "sort_title",
    "series_key",
    "series_place",
    "search_text",
    "private_text",
    "work_key",
    "card_key",
    "key",
    "cover_color",
}
NOT_BACK = {
    "inventory.CollectionType": {
        "slug": "says which one it is on this server", "offered": "for this server's administrator to say",
    },
    "inventory.PersonalType": {},
    "inventory.Collection": {
        "public_token": "whoever has an old link shouldn't see it again by itself",
        "binned_at": "what is in the bin isn't exported", "binned_by": "the same",
    },
    "inventory.Item": {
        "retry_at": "only for asking the source again", "binned_at": "never exported", "binned_by": "the same",
        "spine_ratio": "worked out from the picture", "spine_asked_at": "only for asking the source again",
    },
    "inventory.Picture": {
        "color": "worked out from the picture", "dropped_at": "what was taken away isn't exported",
    },
    "inventory.Series": {
        "source": "asked again", "source_url": "asked again", "members": "asked again", "checked_at": "asked again",
        "retry_at": "asked again",
    },
    "inventory.Addition": {},
    "inventory.AdditionList": {
        "source": "asked again", "source_url": "asked again", "members": "asked again", "checked_at": "asked again",
        "retry_at": "asked again",
    },
    "files.StoredFile": {"name": "a new one each time", "added_at": "when it was kept here"},
    "tracking.Personal": {"changed_at": "when it was saved here"},
    "tracking.OutsideId": {"synced": "compared again at the next sync"},
    "lists.ThingList": {"public_token": "as with a collection"},
    "wishes.WishList": {"public_token": "as with a collection"},
    "wishes.WishLink": {"asked_at": "only for asking the shop again"},
    "bundles.Bundle": {}, "bundles.Inside": {},
    "wishes.Wish": {
        "ask_at": "only for asking the source again", "ask_tries": "the same",
        "dropped_at": "what was removed isn't exported",
    },
    "inventory.Membership": {}, "inventory.Place": {}, "inventory.Tag": {},
    "inventory.ItemChange": {"action": "undoing all of it together is for where it was done"},
    "lending.Loan": {"soon_for": "only for emails", "late_for": "only for emails"},
    "files.Attachment": {"dropped_at": "what was removed isn't exported"},
    "lists.ListEntry": {
        "added_by": "someone else's word that it may be shown, which only they can give",
    },
    "seeing.Keywords": {"words": "worked out from the pictures"},
    "lists.ListMembership": {},
    "wishes.WishListMembership": {},
}  # fmt: skip
# What holds things of people's and isn't in an export at all.
ELSEWHERE = {
    "seeing.Look": "worked out from the pictures",
    "inventory.Action": "holds numbers of people, places and lists here, and its changes are in the history",
    "inventory.OldPicture": "only for undoing", "bundles.Learned": "asked again, and about nobody here",
    "inventory.MarketPrice": "asked again", "lending.BorrowRequest": "someone else's, and over soon",
    "wishes.Gift": "a secret from whoever exports", "tracking.Link": "holds the way into an account elsewhere",
    "tracking.Synced": "goes with the link", "importing.Upload": "only waits", "importing.Restoring": "only waits",
    "importing.Unfilled": "only waits", "scans.Scan": "only waits",
    "notices.Muted": "one of their settings, tested by itself",
}  # fmt: skip
APPS = (
    "inventory",
    "bundles",
    "files",
    "seeing",
    "lending",
    "lists",
    "tracking",
    "wishes",
    "importing",
    "notices",
    "scans",
)


def everything(person) -> dict:
    """All that is in those tables, with names instead of numbers, so that two servers can be compared."""
    from hoardstuff.exporting.gather import _plain

    def called(value):
        if isinstance(value, Item):
            return ("Item", value.title, _plain(value.added_at))
        if isinstance(value, models.Model):
            return (type(value).__name__, str(getattr(value, "sha256", "") and "file" or value))
        return _plain(value)

    found = {}
    pictures = {one.name: one.caption for one in apps.get_model("inventory.Picture").objects.all()}
    for label, but in NOT_BACK.items():
        model = apps.get_model(label)
        rows = model._base_manager.all()
        if label == "inventory.CollectionType":
            rows = rows.filter(builtin=False)
        kept = [f.name for f in model._meta.concrete_fields if f.name not in WORKED_OUT | set(but)]
        lines = []
        for row in rows:
            line = {name: called(getattr(row, name)) for name in kept}
            if "spine" in line:
                line["spine"] = bool(line["spine"])
            for name in ("cover", "name"):  # a picture's file has another name on every server
                if name in line and label != "wishes.Wish":
                    line[name] = pictures.get(line[name], line[name])
            if label == "wishes.Wish":
                line["cover"] = bool(line["cover"])
            if label == "inventory.ItemChange":
                line["values"] = {
                    path: [pictures.get(value, value) if path == "cover" else value for value in pair]
                    for path, pair in line["values"].items()
                }
            lines.append(line)
        found[label] = sorted(lines, key=lambda line: json.dumps(line, sort_keys=True, default=str))
    return found


@pytest.fixture(autouse=True)
def _here_and_now(settings, tmp_path, monkeypatch):
    settings.MEDIA_ROOT = tmp_path
    monkeypatch.setattr(bringing_back, "begin", lambda waiting: bringing_back.run(waiting.pk))


def pdf(name="receipt.pdf", more=b""):
    return SimpleUploadedFile(name, b"%PDF-1.4 " + more)


@pytest.fixture
def hoard(people, picture, shelf):
    """Robin's: something of every kind that there is."""
    robin, sam = people["robin"], people["sam"]
    club = robin.group_memberships.create(
        group=robin.group_memberships.model._meta.get_field("group").related_model.objects.create(
            name="The club", kind="friends"
        )
    ).group
    PersonalType.objects.create(
        user=robin, type=shelf.type,
        fields=[
            {"key": "my-mood", "label": "Mood", "kind": "choice", "options": ["Glad", "Sad"], "private": True},
            {"key": "my-pages", "label": "Best pages", "kind": "list"},
        ],
    )  # fmt: skip
    Collection.objects.filter(pk=shelf.pk).update(
        wall="petrol", view="list", sections="maker", not_for_lending=True, created_at=LONG_AGO
    )
    shelf.refresh_from_db()
    shelf.memberships.create(user=sam, role="member")
    shelf.memberships.create(group=club, role="viewer")

    study = places.from_text("House > Study", robin)
    Place.objects.filter(name="House").update(note="12 High Street")
    places.from_text("An empty shed", robin)
    book = Item(
        collection=shelf, added_by=robin, title="The Hobbit", maker="J. R. R. Tolkien", year=1937,
        identifier="9780261102217", amazon="amazon.co.uk/dp/0261102214", series="Middle-earth", series_number="1",
        condition="fine", copies=2,
        signed_by="The author", acquired_on=date(2024, 5, 1), store="Blackwell's", price=Decimal("12.50"),
        value=Decimal(4321), valued_on=date(2025, 6, 7), notes="First line\nSecond", place=study,
        same_as="thehobbit|jrrtolkien", source="openlibrary", source_id="OL1M",
        source_url="https://openlibrary.org/books/OL1M", checked_at=LONG_AGO,
        synced={"title": "The hobbit", "data.pages": 300, "cover": "https://covers.openlibrary.org/1.jpg"},
        edited=["data.pages", "title"],
        data={"format": "Hardcover", "pages": 310, "subjects": ["Dragons"], "my-mood": "Glad", "my-pages": ["9", "88"]},
    )  # fmt: skip
    book.save()
    book.tags.create(code="K2M4P6R8")
    book.tags.create(code="0001")
    Keywords.objects.create(item=book, dropped=["Sea"])
    Place.objects.get(name="Study").tags.create(code="https://qr.example/aB1")
    first = covers.add(book, covers.read(picture()), by=robin, source_url="https://a.example/1.jpg", caption="Front")
    second = covers.add(book, covers.read(picture((1, 2, 200), (300, 500))), by=robin, caption="Signature")
    covers.show(book, first)
    book.save()
    spines.keep(book, Image.new("RGB", (30, 3000)), own=True)  # narrower than a cover may be
    with details.changing(book, by=robin):
        book.year = 1938
        covers.choose(book, second)
    with details.changing(book, source="openlibrary"):
        book.data = {**book.data, "language": "English"}
    keeping.add(book, pdf(), by=robin, what="receipt")
    keeping.add(book, pdf("map.pdf", b"map"), by=robin, what="other", shared=True)
    book.personal.create(
        user=robin, status="reading", rating=Decimal("4.5"), review="Good", times=2, pages_read=20,
        reads=[{"started": "2020-01-02", "finished": "2020-02-03"}, {"started": "2026-01-01"}],
    )  # fmt: skip
    OutsideId.objects.create(item=book, user=robin, service="hardcover", remote_id="427")
    Loan.objects.create(item=book, name="Aunt May", lent_on=date(2024, 1, 1), returned_on=date(2024, 2, 1), note="Late")
    Loan.objects.create(item=book, borrower=sam, copies=1, lent_on=date(2026, 1, 1), due_on=date(2026, 3, 1))
    shelf.series.create(series_key="middle-earth", name="Middle-earth", left_out=["OL9W"])
    shelf.series.create(series_key="dune", name="Dune", off=True)

    # Two that differ in nothing, one of Sam's, and one that was sold.
    for _ in range(2):
        details.save(Item(collection=shelf, added_by=robin, title="Dune", series="Dune"), before={}, by=robin)
    shelf.items.create(title="Sam's own", owner=sam, added_by=sam, price=3)
    drawn = shelf.items.create(title="A spine from its source", added_by=robin)
    spines.keep(drawn, covers.read(picture((9, 9, 9), (60, 600))), own=False)
    spines.stay_drawn(shelf.items.create(title="Drawn by choice", added_by=robin))
    sold = shelf.items.create(title="Sold one", added_by=robin)
    removing.let_go(sold, "sold", on=date(2025, 1, 2), to="Eve", got=Decimal("7.25"))
    binned = shelf.items.create(title="A mistake", added_by=robin)
    removing.put_in_bin(binned, by=robin)

    films = Collection.objects.create(
        owner=robin, name="Films", type=CollectionType.objects.get(slug="dvds"), joint=True
    )
    box = films.items.create(title="Alien box", added_by=robin, copies=2, owner=robin)
    inside = [films.items.create(title=name, added_by=robin, owner=robin, copies=2) for name in ("Alien", "Aliens")]
    assert boxes.fill(box, inside, by=robin) == 2
    films.items.create(title="Everyone's", added_by=robin, data={"seasons": ["1", "2"]})
    gone = films.items.create(title="Lost box", added_by=robin, owner=robin)
    part = films.items.create(title="In the lost box", added_by=robin, owner=robin)
    boxes.fill(gone, [part], by=robin)
    removing.let_go(gone, "lost")

    pens = CollectionType.objects.create(
        slug="fountain-pens", name="Fountain pens", noun="pen", maker_label="Brand", shape="case", signable=True,
        view="covers", sections="maker", additions="Inks",
        created_by=robin,
        fields=[
            {"key": "nib", "label": "Nib", "kind": "choice", "options": ["F", "M"], "column": True},
            {"key": "bought_with", "label": "Bought with", "kind": "text", "private": True},
        ],
    )  # fmt: skip
    desk = Collection.objects.create(owner=robin, name="Pens", type=pens)
    pen = desk.items.create(title="A pen", added_by=robin, data={"nib": "F", "bought_with": "Birthday money"})

    coins = Collection.objects.create(owner=robin, name="Coins", type=CollectionType.objects.get(slug="coins"))
    coins.items.create(title="Lincoln cent", added_by=robin, data={"mint_mark": "S", "variety": "VDB"})
    folder = named("coin-books", "book")
    bundles.start(folder, coins, "Wheat cents", {"printed": "us-cent-wheat", "left_out": ["1922||nod||||"]})
    bundles.start(folder, coins, "Pennies", {"maker": "Ireland", "face_value": "1 penny", "lines": "1928-1968\n? 1933"})

    cards = Collection.objects.create(owner=robin, name="Cards", type=CollectionType.objects.get(slug="card-games"))
    magic = "Magic: The Gathering"
    ring = cards.items.create(title="Sol Ring", maker=magic, added_by=robin, copies=3, data={"colors": ["Colorless"]})
    lead = cards.items.create(title="Breya", maker=magic, added_by=robin)
    combo = {"game": magic, "format": "commander", "style": "Combo", "colors": ["Blue"], "note": "More lands"}
    desk_place = Place.objects.filter(items__isnull=False).first()
    deck = bundles.start(named("decks", "deck"), cards, "Artifacts", combo, owner=robin, place=desk_place)
    at_home = {"game": magic, "format": "custom", "format_name": "At home"}
    house = bundles.start(named("decks", "deck"), cards, "House", at_home, owner=robin)
    bundles.put(deck, ring, 2)
    bundles.put(deck, lead, 1, "commander")
    bundles.put(house, ring, 1, "side")

    ink = desk.items.create(title="Some ink", added_by=robin)
    additions.join(ink, pen)
    games = Collection.objects.create(owner=robin, name="Games", type=CollectionType.objects.get(slug="board-games"))
    catan = games.items.create(title="Catan", added_by=robin, source="boardgamegeek", source_id="13")
    AdditionList.objects.create(item=catan, left_out=["bgg:926"])
    AdditionList.objects.create(item=games.items.create(title="Go", added_by=robin), off=True)
    for title in ("Catan: Seafarers", "Catan: Something else", "Root: The Exiles"):
        games.items.create(title=title, added_by=robin, data={"format": "Expansion"})
    additions.part(games.items.get(title="Catan: Something else"), catan)
    Addition.objects.create(
        item=games.items.get(title="Root: The Exiles"), title="Root", source="boardgamegeek", source_id="237182"
    )

    favorites = favorites_of(robin)
    put(favorites, [book.pk, pen.pk])
    best = ThingList.objects.create(owner=robin, name="Best", note="Of all", wall="petrol")
    best.memberships.create(user=sam, adds=True)
    best.memberships.create(group=club)
    put(best, [book.pk])
    ThingList.objects.create(owner=robin, name="Still empty")

    wishes = WishList.objects.create(owner=robin, name="Birthday", note="Size M", gifts=False)
    wishes.memberships.create(group=club)
    wish = Wish(
        list=wishes, type=shelf.type, title="Dune", maker="Frank Herbert", year=1965, identifier="9780441013593",
        note="The old cover", count=2, most_wanted=True, found={
            "title": "Dune", "source": "openlibrary", "source_id": "OL2M", "maker": "Frank Herbert", "year": 1965,
            "identifier": "", "amazon": "0441013597", "data": {"pages": 400},
            "series": "", "series_number": "", "cover_url": "",
            "cover_full": "", "source_url": "https://openlibrary.org/books/OL2M", "exact": False, "platforms": {},
            "show": False, "whole": False, "extends": [], "finishes": ["Regular", "Foil"],
        },
    )  # fmt: skip
    wish.show(covers.read(picture()))
    wish.save()
    WishLink.objects.create(wish=wish, url="https://shop.example/dune", shop="Shop", price=9, currency="USD",
                            priced_at=LONG_AGO)  # fmt: skip
    Wish.objects.create(list=wishes, type=pens, title="Another pen", got_at=LONG_AGO)
    Wish.objects.create(list=wishes, title="Socks")
    Gift.objects.create(wish=wish, person=sam, name="Sam gives this")

    # Each from a moment of its own, long ago.
    for number, model in enumerate(
        (Item, ThingList, WishList, Wish, *map(apps.get_model, (
            "inventory.Picture", "inventory.ItemChange", "inventory.Tag", "bundles.Bundle",
            "files.Attachment", "lists.ListEntry", "bundles.Inside",
        )))
    ):  # fmt: skip
        for row in model._base_manager.order_by("pk"):
            when = LONG_AGO + timedelta(days=number, minutes=row.pk)
            names = {f.name for f in model._meta.fields} & {"added_at", "changed_at", "created_at", "at"}
            model._base_manager.filter(pk=row.pk).update(**dict.fromkeys(names, when))
    # Two that came in at the very same second.
    twins = Item.objects.filter(title="Dune")
    twins.update(added_at=LONG_AGO, changed_at=LONG_AGO)
    return shelf


def download(client) -> bytes:
    return client.post(reverse("export_everything")).getvalue()


def send(client, content: bytes, name="export.zip"):
    return client.post(reverse("bring_back"), {"file": SimpleUploadedFile(name, content)})


def bring_back(client, content: bytes, **asked):
    """The whole way through the pages, with what they suggest unless *asked* says otherwise."""
    sent = send(client, content)
    assert sent.status_code == 302, sent.content
    page = client.get(sent.url)
    into = {f"into-{row['at']}": row["chosen"] for row in page.context["rows"]}
    answer = client.post(sent.url, {"save": 1, **into, **asked}, follow=True)
    return answer.context["outcome"], answer


def wipe():
    for label in ("inventory.Collection", "inventory.Place", "inventory.PersonalType"):
        apps.get_model(label)._base_manager.all().delete()
    for model in (ThingList, WishList):
        model.objects.all().delete()
    CollectionType.objects.filter(builtin=False).delete()


def test_every_table_is_thought_of():
    known = {
        f"{model._meta.app_label}.{model.__name__}" for name in APPS for model in apps.get_app_config(name).get_models()
    }
    assert known == set(NOT_BACK) | set(ELSEWHERE)


@pytest.mark.django_db(transaction=True)
def test_nothing_is_lost(hoard, robin, people):
    Item.everything.exclude(binned_at=None).delete()
    before = everything(people["robin"])
    content = download(robin)
    assert b"Sam gives this" not in b"".join(
        zipfile.ZipFile(io.BytesIO(content)).read(name) for name in zipfile.ZipFile(io.BytesIO(content)).namelist()
    )
    wipe()
    assert not Item.everything.exists() and not list((folder().parent / "covers").rglob("*.jpg"))

    outcome, page = bring_back(robin, content, share=1)
    after = everything(people["robin"])
    for label in before:
        assert after[label] == before[label], label
    assert outcome["added"] == len(before["inventory.Item"]) and outcome["wishes"] == 3
    assert not any(outcome[name] for name in ("known", "left", "strangers", "failed", "refused", "lost", "gone"))
    assert not outcome["without_pictures"] and not outcome["without_files"]
    assert "It&#x27;s back" in page.text or "It's back" in page.text

    # And the same again adds nothing.
    again, _page = bring_back(robin, content, share=1)
    assert again["added"] == 0 and again["known"] == outcome["added"] and again["wishes"] == 0
    assert everything(people["robin"]) == after


def test_their_settings_come_along(hoard, robin, people):
    me, films = people["robin"], Collection.objects.get(name="Films")
    me.theme, me.mode, me.time_zone, me.hours = "harbour", "dark", "Europe/Amsterdam", "12"
    me.home = {"order": [f"shelf-{films.pk}", "loans", f"shelf-{hoard.pk}", "shelf-999"], "hidden": ["lately"]}
    me.save()
    me.muted.create(kind="late")
    content = download(robin)
    wipe()
    me.muted.all().delete()
    me.theme, me.mode, me.time_zone, me.hours, me.home = "hoardstuff", "light", "", "", {}
    me.save()
    bring_back(robin, content)  # unless they want that
    me.refresh_from_db()
    assert me.theme == "hoardstuff" and not me.home
    wipe()
    assert "Bring your own settings back too" in robin.get(send(robin, content).url).text
    bring_back(robin, content, settings=1)
    me.refresh_from_db()
    assert (me.theme, me.mode, me.time_zone, me.hours) == ("harbour", "light", "Europe/Amsterdam", "12")
    films, books = (Collection.objects.get(name=name).pk for name in ("Films", "Robin's books"))
    assert me.home == {"order": [f"shelf-{films}", "loans", f"shelf-{books}"], "hidden": ["lately"]}
    assert me.muted.get().kind == "late"


@pytest.mark.parametrize("home", [["a"], {"order": 3, "hidden": [[], {}, True, 99, "shelf-1", "loans"]}])
def test_settings_that_make_no_sense_are_left(robin, people, home):
    export = {"format": "hoardstuff-export", "format_version": 1, "everything": True, "collections": [],
              "settings": {"theme": "x", "language": "xx", "hours": 7, "emails_off": ["x"], "home": home}}  # fmt: skip
    bring_back(robin, json.dumps(export).encode(), settings=1)
    me = people["robin"]
    me.refresh_from_db()
    assert (me.theme, me.language, me.hours, me.muted.count()) == ("hoardstuff", "", "", 0)
    assert me.home in ({}, {"order": [], "hidden": ["loans"]})


def test_what_changed_since_stays(hoard, robin, people):
    content = download(robin)
    book = Item.objects.get(title="The Hobbit")
    with details.changing(book, by=people["robin"]):
        book.year, book.notes, book.store = 1951, "New notes", ""
    book.personal.update(rating=2, review="")
    book.loans.filter(borrower=people["sam"]).update(returned_on=date(2026, 2, 2))
    removing.let_go(Item.objects.filter(title="Dune").first(), "given")
    outcome, _page = bring_back(robin, content)
    assert outcome["added"] == 0 and outcome["gone"] == 1  # what was in the bin isn't in the file
    book = Item.objects.get(title="The Hobbit")
    assert (book.year, book.notes, book.store) == (1951, "New notes", "Blackwell's")
    mine = book.personal.get()
    assert (mine.rating, mine.review) == (2, "Good")
    assert book.loans.count() == 2 and not book.loans.filter(returned_on=None).exists()
    assert book.pictures.count() == 2 and book.attachments.count() == 2


def test_only_what_was_deleted_comes_back(hoard, robin):
    content = download(robin)
    first, second = Item.objects.filter(title="Dune").order_by("pk")
    first.delete()
    outcome, _page = bring_back(robin, content)
    assert outcome["added"] == 1 and Item.objects.filter(title="Dune").count() == 2
    assert Item.objects.filter(pk=second.pk).exists()


def test_cut_off_and_started_again(hoard, robin, people, monkeypatch):
    content = download(robin)
    before = everything(people["robin"])
    wipe()
    real, count = bringing_back.Restorer._thing, 0

    def breaks(self, *args):
        nonlocal count
        count += 1
        if count == 4:
            raise KeyboardInterrupt  # the server is stopped
        return real(self, *args)

    monkeypatch.setattr(bringing_back.Restorer, "_thing", breaks)
    with pytest.raises(KeyboardInterrupt):
        bring_back(robin, content, share=1)
    assert robin.get(reverse("bring_back")).status_code == 302  # to how far it is
    bringing_back.carry_on()  # too soon
    assert count == 4
    Restoring.objects.update(beat_at=timezone.now() - timedelta(hours=1))
    bringing_back.carry_on()
    assert Restoring.objects.get().outcome["added"]
    after = everything(people["robin"])
    for label in before:
        if label != "inventory.Item":  # the one in the bin
            assert after[label] == before[label], label


def test_it_gives_up_in_the_end(hoard, robin):
    sent = send(robin, download(robin))
    Restoring.objects.update(asked={"into": {}, "share": False}, tries=5, beat_at=None)
    bringing_back.run(Restoring.objects.get().pk)
    assert "It didn" in robin.get(sent.url).text


def test_without_the_same_people(hoard, robin, people):
    """Unless someone asks for it, nothing is shared, and what was Sam's is marked as that."""
    content = download(robin)
    wipe()
    outcome, page = bring_back(robin, content)
    shelf = Collection.objects.get(name="Robin's books")
    assert not shelf.memberships.exists() and not ThingList.objects.get(name="Best").memberships.exists()
    assert outcome["strangers"] == 1 and "It is yours now" in page.text
    assert shelf.items.get(title="Sam's own").belongs_to == people["robin"]
    assert Loan.objects.get(returned_on=None).name == "Sam"


def test_just_the_json_file(hoard, robin, web):
    content = robin.get(reverse("export_file"), {"collection": hoard.pk, "format": "json"}).content
    wipe()
    answer = send(robin, content, "export.json")
    assert "no pictures" in robin.get(answer.url).text
    outcome, _page = bring_back(robin, content)
    book = Item.objects.get(title="The Hobbit")
    assert outcome["without_pictures"] == 3 and outcome["without_files"] == 2 and not book.cover
    # Its source is asked for the cover soon.
    assert Unfilled.objects.get().item == book
    assert {found.name for found in ThingList.objects.all()} == {"Best", "Favorites"}  # those with something from it
    assert not WishList.objects.exists() and not Place.objects.filter(name="An empty shed").exists()


def test_a_label_opens_its_place_again(robin, people):
    shed = places.from_text("Shed", people["robin"])
    attic = places.from_text("Attic", people["robin"])
    content = download(robin)
    wipe()
    # Someone else's place has the code of the shed by now, and there is a new attic.
    Place.objects.create(name="Taken", user=people["sam"], code=shed.code)
    here = places.from_text("Attic", people["robin"])
    bring_back(robin, content)
    assert Place.objects.get(name="Shed").code != shed.code
    assert Place.objects.get(name="Attic").code == here.code != attic.code
    Place.objects.all().delete()
    bring_back(robin, content)
    assert {Place.objects.get(name=one.name).code for one in (shed, attic)} == {shed.code, attic.code}


def test_no_email_again_about_a_loan_that_came_back(book, robin, people):
    today = timezone.localdate()
    for days in (-3, 1, 9):
        due = today + timedelta(days=days)
        Loan.objects.create(item=book, name=f"In {days}", lent_on=today - timedelta(days=20), due_on=due)
    content = download(robin)
    wipe()
    bring_back(robin, content)
    late, soon, later = Loan.objects.order_by("due_on")
    assert late.late_for == late.due_on and soon.soon_for == soon.due_on
    assert not (soon.late_for or later.soon_for or later.late_for)


def test_an_export_from_before_all_this(book, shelf, robin, people):
    """What the first version of the export had in it still comes back."""
    document = {
        "format": "hoardstuff-export", "format_version": 1, "collections": [{
            "name": "Old", "type": {"key": "books", "name": "Books"}, "owner": "Robin", "belongs_to_everyone": False,
            "fields": [{"name": "details.my-mood", "label": "Mood", "kind": "text", "added_by_owner": True}],
            "items": [{
                "id": 7, "title": "Emma", "owner": "Robin", "details": {"pages": 9, "my-mood": "Glad"},
                "place": ["Study"], "yours": {"lists": ["Best", "Favorites"]}, "added_at": "2026-01-02T03:04:05+00:00",
            }],
        }],
    }  # fmt: skip
    bring_back(robin, json.dumps(document).encode())
    item = Item.objects.get(title="Emma")
    assert item.data == {"pages": 9, "my-mood": "Glad"} and item.place.name == "Study"
    assert set(item.edited) == {"title", "data.pages", "data.my-mood"}
    assert ThingList.objects.count() == 2 and favorites_of(people["robin"]).entries.get().item == item


def test_decks_and_coin_books_as_exports_had_them_before(robin):
    magic = "Magic: The Gathering"
    cards = {
        "name": "Old cards", "type": {"key": "card-games", "name": "Cards"}, "owner": "Robin",
        "items": [{"id": 7, "title": "Sol Ring", "maker": magic, "copies": 3, "owner": "Robin"}],
        "decks": [{
            "name": "Artifacts", "owner": "Robin", "game": magic, "type": "commander", "style": "Combo",
            "colors": ["Blue", "Mauve"], "made_at": "2026-01-02T03:04:05+00:00",
            "cards": [{"id": 7, "count": 2, "part": "side"}, {"id": 7, "count": 1, "part": "shoe"}, {"id": 8}],
        }],
    }  # fmt: skip
    coins = {
        "name": "Old coins", "type": {"key": "coins", "name": "Coins"}, "owner": "Robin", "items": [],
        "slot_books": [
            {"name": "Cents", "printed": "us-cent-wheat", "left_out": ["1922||nod||||", 5]},
            {"name": "Pennies", "maker": "Ireland", "lines": "1928-1968"},
            {"name": "Nothing in it"}, {"name": "Unknown", "printed": "us-cent-made-of-gold"},
        ],
    }  # fmt: skip
    document = {"format": "hoardstuff-export", "format_version": 1, "collections": [cards, coins]}
    bring_back(robin, json.dumps(document).encode())
    deck, *books = Bundle.objects.order_by("pk")
    assert deck.data == {"game": magic, "format": "commander", "style": "Combo", "colors": ["Blue"]}
    assert deck.created_at.year == 2026 and [(row.part, row.count) for row in deck.inside.all()] == [("side", 2)]
    assert [(book.name, book.data) for book in books] == [
        ("Cents", {"printed": "us-cent-wheat", "left_out": ["1922||nod||||"]}),
        ("Pennies", {"maker": "Ireland", "lines": "1928-1968"}),
    ]


def test_stamp_books_from_when_the_plugin_for_coins_had_them(robin):
    says = {"lines": "1-3", "left_out": ["||||||1"]}
    shelf = {
        "name": "Old stamps", "type": {"key": "stamps", "name": "Stamps"}, "owner": "Robin", "items": [],
        "bundles": [{"plugin": "coin-books", "kind": "book", "name": "Early ones", "says": says}],
        "slot_books": [{"name": "Older ones", "lines": "4-6"}],
    }  # fmt: skip
    document = {"format": "hoardstuff-export", "format_version": 1, "collections": [shelf]}
    bring_back(robin, json.dumps(document).encode())
    found = {book.name: (book.plugin, book.data) for book in Bundle.objects.all()}
    assert found == {"Early ones": ("stamp-books", says), "Older ones": ("stamp-books", {"lines": "4-6"})}


@pytest.mark.parametrize(
    "bundle",
    [
        {"plugin": "decks", "kind": "book", "name": "A"}, {"plugin": "other", "kind": "deck", "name": "A"},
        {"plugin": "decks", "kind": "deck"}, {"plugin": ["decks"], "kind": "deck", "name": "A"}, "text",
        {"plugin": "coin-books", "kind": "book", "name": "A", "says": {"lines": "1950"}},
    ],
)  # fmt: skip
def test_what_no_plugin_can_keep_there_is_left(robin, bundle):
    long = {"plugin": "decks", "kind": "deck", "name": "B" * 999, "says": {"note": 5, "game": "x" * 999}}
    cards = {
        "name": "Cards", "type": {"key": "card-games", "name": "Cards"}, "owner": "Robin", "items": [],
        "bundles": [bundle, long],
    }  # fmt: skip
    document = {"format": "hoardstuff-export", "format_version": 1, "collections": [cards]}
    bring_back(robin, json.dumps(document).encode())
    [deck] = Bundle.objects.all()
    assert (deck.name, deck.data) == ("B" * 120, {"game": "x" * 300})


def test_from_a_collections_own_page(hoard, robin, people):
    """An export chosen where lists of other programs go leads to the same page, for that collection."""
    content = download(robin)
    target = Collection.objects.create(owner=people["robin"], name="New", type=hoard.type)
    files = {"files": SimpleUploadedFile("x.zip", content)}
    answer = robin.post(reverse("import", args=[target.pk]), files)
    assert not Upload.objects.exists()
    chosen = {row["name"]: row["chosen"] for row in robin.get(answer.url).context["rows"]}
    assert chosen == {"Robin's books": str(target.pk), "Films": "", "Pens": "", "Coins": "", "Cards": "", "Games": ""}
    # In one for something else it is read as any other list.
    films = Collection.objects.create(
        owner=people["robin"], name="Stamps", type=CollectionType.objects.get(slug="stamps")
    )
    answer = robin.post(reverse("import", args=[films.pk]), {"files": SimpleUploadedFile("x.zip", content)})
    assert Upload.objects.exists() and "back" not in answer.url


# ---- what someone may do with it


def _file(shelf_name, *items, **more) -> bytes:
    shelf = {"name": shelf_name, "type": {"key": "books"}, "owner": "Robin", "items": list(items), **more}
    document = {"format": "hoardstuff-export", "format_version": 1, "exported_by": "Robin", "collections": [shelf]}
    return json.dumps(document).encode()


@pytest.mark.parametrize(("role", "adds"), [("viewer", 0), ("member", 1), ("manager", 2)])
def test_someone_elses_collection(book, shelf, people, client, role, adds):
    shelf.memberships.create(user=people["sam"], role=role)
    client.force_login(people["sam"])
    change = {"year": {"was": 1, "now": 2}}
    known = {"title": book.title, "maker": book.maker, "identifier": book.identifier, "owner": "Robin",
             "store": "Mine now", "notes": "Hello", "series": "Filled", "yours": {"rating": 4},
             "loans": [{"to": "Eve", "lent_on": "2025-01-01"}],
             "history": [{"at": "2025-01-01T00:00:00+00:00", "by": "Robin", "changes": change}]}  # fmt: skip
    content = _file(shelf.name, known, {"title": "Mine", "owner": "Sam"}, {"title": "Planted", "owner": "Robin"})
    content = content.replace(b'"exported_by": "Robin"', b'"exported_by": "Sam"')
    outcome, _page = bring_back(client, content, **{"into-0": shelf.pk})
    assert outcome["added"] == adds and outcome["left"] == 2 - adds
    book.refresh_from_db()
    assert book.personal.get().rating == 4 and book.personal.get().user == people["sam"]
    assert (book.store == "Mine now") == (role == "manager") == (book.series == "Filled")
    assert book.loans.exists() == (role == "manager") and not book.changes.filter(by=people["robin"]).exists()
    if role == "member":
        assert shelf.items.get(title="Mine").owner == people["sam"]


def test_a_collection_that_isnt_yours_to_see(book, shelf, people, client):
    client.force_login(people["sam"])
    sent = send(client, _file("X", {"title": "Planted"}))
    answer = client.post(sent.url, {"save": 1, "into-0": shelf.pk})
    assert answer.status_code == 400 and shelf.items.count() == 1
    client.force_login(people["robin"])
    assert client.get(sent.url).status_code == 404


def test_made_up_values_are_dropped(robin):
    bad = {
        "title": "Bad\0\ud800 one", "year": 10**30, "copies": -3, "price": "free", "value": 1e300, "store": ["x"],
        "acquired_on": "soon", "condition": "odd", "added_at": "0001-01-01T00:00:00+00:00", "id": "seven",
        "details": {"pages": {"a": 1}, "subjects": [{"b": 2}, "Real"], "nonsense": "?"}, "box": 5, "place": "text",
        "source": {"key": "openlibrary", "id": "OL1M} or ../x", "url": "javascript:alert(1)", "says": []},
        "pictures": [{"file": "../../secret", "cover": True}, 3], "files": "x", "loans": [{"to": 5}], "history": {},
        "yours": {"status": "flying", "rating": 99, "reads": [7], "numbers": {"../x": "1", "tmdb": "a b"}},
    }  # fmt: skip
    linked = {"title": "Linked", "source": {"key": "openlibrary", "id": "OL1M", "url": "javascript:alert(1)"}}
    outcome, _page = bring_back(robin, _file("Odd", bad, linked, {"maker": "No title"}, "text"))
    assert not outcome["failed"] and outcome["added"] == 2 and outcome["left"] == 1
    item = Item.objects.get(title="Bad one")
    assert (item.year, item.copies, item.price, item.value, item.store) == (None, 1, None, None, "")
    assert item.data == {"subjects": ["Real"]} and not item.source and not item.source_url
    assert not item.personal.exists() and not OutsideId.objects.exists() and not item.loans.exists()
    linked = Item.objects.get(title="Linked")
    assert linked.source == "openlibrary" and not linked.source_url


@pytest.mark.parametrize(
    "content",
    [
        b"", b"Title,Author\nDune,Herbert\n", b"PK\x03\x04 broken", b"{}", b'{"format": "hoardstuff-export"',
        b'{"format": "hoardstuff-export"}', b'{"format": "hoardstuff-export", "format_version": 99}',
        b'{"format": "hoardstuff-export", "x": ' + b"[" * 100_000,
    ],
)  # fmt: skip
def test_other_files(robin, content):
    answer = send(robin, content)
    assert answer.status_code == 400 and not Restoring.objects.exists() and not list(folder().glob("*"))


def test_files_only_as_far_as_there_is_room(hoard, robin):
    content = download(robin)
    wipe()
    siteconfig.save("files_mb", "0")
    outcome, page = bring_back(robin, content)
    assert len(outcome["refused"]) == 2 and "receipt.pdf" in page.text and not outcome["failed"]


def test_a_new_type_isnt_made_twice(hoard, robin):
    content = download(robin)
    bring_back(
        robin,
        content,
        **{"into-1": "new", "into-0": "new", "into-2": "new", "into-3": "new", "into-4": "new", "into-5": "new"},
    )
    assert CollectionType.objects.filter(builtin=False).count() == 1
    assert Collection.objects.count() == 12 and PersonalType.objects.count() == 1


# ---- receiving and clearing up


def test_a_big_file_goes_to_the_data_folder(robin, hoard, monkeypatch):
    content = download(robin)
    monkeypatch.setattr(BodyLimitMiddleware, "KNOWN", 1000)
    assert send(robin, content).status_code == 302
    assert robin.post(reverse("import", args=[hoard.pk]), {"files": pdf(more=b"x" * 2000)}).status_code == 413
    monkeypatch.setattr(receiving, "SPARE", 2**60)
    answer = send(robin, content)
    assert answer.status_code == 400 and "enough room" in answer.text
    assert [path.is_dir() for path in folder().iterdir()] == [True]


def test_what_nobody_finished_is_cleared(robin, hoard, client):
    send(robin, download(robin))
    (folder() / "coming-1").write_text("cut off")
    clear_uploads()
    assert Restoring.objects.count() == 1
    import os

    old = (timezone.now() - timedelta(days=3)).timestamp()
    for path in folder().iterdir():
        os.utime(path, (old, old))
    Restoring.objects.update(created_at=timezone.now() - timedelta(days=3))
    clear_uploads()
    assert not Restoring.objects.exists() and not list(folder().iterdir())


def test_the_ways_there(robin, hoard):
    for page in (reverse("export"), reverse("account")):
        assert reverse("bring_back") in robin.get(page).text
    assert robin.get(reverse("export_everything")).status_code == 405
    wipe()
    assert reverse("bring_back") in robin.get("/").text
