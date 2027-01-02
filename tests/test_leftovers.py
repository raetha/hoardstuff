"""What is left of something that is turned off: whoever runs the server is asked, and deletes it only on purpose."""

import pytest
from django.urls import reverse
from django.utils import timezone

from hoardstuff import extras, siteconfig
from hoardstuff.accounts import two_step
from hoardstuff.bundles.models import Bundle, Inside, Learned
from hoardstuff.connections.models import Connection
from hoardstuff.inventory.models import Action, Collection, CollectionType, Item, ItemChange, MarketPrice
from hoardstuff.lending.models import BorrowRequest, Loan
from hoardstuff.lists.models import ListEntry, ThingList
from hoardstuff.market import catalog, leftovers
from hoardstuff.packages import installed
from hoardstuff.tracking.models import OutsideId
from hoardstuff.wishes.models import Wish, WishList

NOW = timezone.now()


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch, settings):
    monkeypatch.setattr(installed, "data", lambda: tmp_path)
    settings.DATA_DIR = tmp_path
    return tmp_path


@pytest.fixture
def alex(client, people, monkeypatch):
    monkeypatch.setattr(two_step, "confirmed", lambda request: True)
    client.force_login(people["alex"])
    return client


@pytest.fixture
def dune(people):
    shelf = Collection.objects.create(name="Books", owner=people["alex"], type=CollectionType.objects.get(slug="books"))
    return Item.objects.create(collection=shelf, title="Dune", maker="Frank Herbert")


def change(client, key, do, **more):
    return client.post(reverse("package_change", args=[key]), {"do": do, **more})


def page(client, name, *args) -> str:
    return client.get(reverse(name, args=args)).content.decode()


def fill(key, person, item):
    """Something of each feature, made on its own pages where what is kept for undoing counts."""
    if key == "lists":
        ListEntry.objects.create(list=ThingList.objects.create(owner=person, name="Best"), item=item, added_by=person)
    elif key == "wish-lists":
        Wish.objects.create(list=WishList.objects.create(owner=person, name="Birthday"), title="Hyperion")
    else:
        Loan.objects.create(item=item, name="Kim")
        BorrowRequest.objects.create(item=item, user=person)


ROWS = {"lists": (ThingList, ListEntry), "wish-lists": (WishList, Wish), "loans": (Loan, BorrowRequest)}


@pytest.mark.parametrize("key", extras.APPS)
@pytest.mark.parametrize("data", ["", "keep", "delete"])
def test_only_who_chooses_so_deletes_it(alex, people, dune, key, data):
    fill(key, people["alex"], dune)
    shown = page(alex, "package", key)
    assert 'value="keep" checked' in shown and 'value="delete"' in shown and 'value="delete" checked' not in shown
    change(alex, key, "off", **({"data": data} if data else {}))
    assert not extras.is_on(key)
    assert [model.objects.exists() for model in ROWS[key]] == [data != "delete"] * 2
    assert Item.objects.filter(pk=dune.pk).exists()
    assert ("Delete what is left" in page(alex, "package", key)) == (data != "delete")


@pytest.mark.parametrize("key", extras.APPS)
def test_what_is_left_can_be_deleted_later(alex, people, dune, key):
    fill(key, people["alex"], dune)
    change(alex, key, "clear")
    assert ROWS[key][0].objects.exists()  # it is on, so nobody was asked
    change(alex, key, "off")
    change(alex, key, "clear")
    assert not ROWS[key][0].objects.exists()


def test_without_anything_nothing_is_asked(alex):
    assert 'value="delete"' not in page(alex, "package", "loans") and "Delete what is left" not in page(
        alex, "package", "loans"
    )


def test_only_administrators_delete(client, people, dune, monkeypatch):
    monkeypatch.setattr(two_step, "confirmed", lambda request: True)
    fill("lists", people["alex"], dune)
    siteconfig.save("lists", "")
    client.force_login(people["sam"])
    change(client, "lists", "clear")
    client.post(reverse("packages_clear"), {"key": "lists"})
    assert ThingList.objects.exists()


def test_undo_does_not_bring_it_back(alex, people, dune):
    """What was done beside it can still be undone."""
    action = Action.objects.create(by=people["alex"], kind="edit", also={"lists": {"1": {}}, "places": {"2": {}}})
    alone = Action.objects.create(by=people["alex"], kind="edit", also={"lists": {"1": {}}})
    Action.objects.create(by=people["alex"], kind="lists", also={"lists": {"1": {}}})
    both = ItemChange.objects.create(action=action, item=dune, values={"title": ["Dun", "Dune"], "loans": [[], []]})
    only = ItemChange.objects.create(action=action, item=dune, values={"loans": [[], []]})
    for key in ("lists", "loans"):
        extras.every()[key].clear()
    action.refresh_from_db()
    both.refresh_from_db()
    assert action.also == {"places": {"2": {}}} and both.values == {"title": ["Dun", "Dune"]}
    assert not ItemChange.objects.filter(pk=only.pk).exists()
    assert [*Action.objects.all()] == [action] and alone != action


def test_a_plugin_with_all_it_kept(alex, people, dune, data, django_capture_on_commit_callbacks):
    (data / "fetched").mkdir()
    (data / "fetched/decks-prints").write_bytes(b"1")
    (data / "fetched/other-prints").write_bytes(b"1")
    people["alex"].write(home={"order": ["plugin-decks", "shelves"], "hidden": []})
    for plugin in ("decks", "coin-books"):
        bundle = Bundle.objects.create(collection=dune.collection, plugin=plugin, kind="deck", name="Elves")
        Inside.objects.create(bundle=bundle, item=dune, count=1)
    with django_capture_on_commit_callbacks(execute=True):
        leftovers.clear(catalog.entry("decks"))
    people["alex"].refresh_from_db()
    assert people["alex"].home["order"] == ["shelves"]
    assert [one.name for one in (data / "fetched").iterdir()] == ["other-prints"]
    assert [*Bundle.objects.values_list("plugin", flat=True)] == ["coin-books"] and Inside.objects.count() == 1


def test_a_service_keeps_what_it_filled_in(people, dune):
    Connection.objects.create(service="bgg", user=people["alex"], secret="x")
    Connection.objects.create(service="tmdb", user=people["alex"], secret="x")
    OutsideId.objects.create(service="bgg", user=people["alex"], item=dune, remote_id="1")
    entry = catalog.entry("boardgamegeek")
    assert len(entry.kept(people["alex"])) == 2
    leftovers.clear(entry)
    assert [*Connection.objects.values_list("service", flat=True)] == ["tmdb"] and not OutsideId.objects.exists()
    dune.refresh_from_db()
    assert dune.maker == "Frank Herbert" and entry.kept(people["alex"]) == []


def test_every_service_says_what_it_calls_itself(db):
    for entry in catalog.every():
        if entry.section == "services":
            assert leftovers.keys_of(entry.here), entry.key
    assert leftovers.keys_of(catalog.entry("boardgamegeek").here) == ["bgg"]


def test_what_was_removed_from_the_server(alex, people, dune):
    Bundle.objects.create(collection=dune.collection, plugin="stickers", kind="album", name="1994")
    Learned.objects.create(plugin="stickers", key="x", data={"a": 1}, learned_at=NOW, until=NOW)
    Connection.objects.create(service="gone", user=people["alex"], secret="x")
    Connection.objects.create(service="tmdb", user=people["alex"], secret="x")
    assert set(leftovers.of_nobody(catalog.every())) == {"stickers", "gone"}
    assert "Delete what is left of stickers" in page(alex, "packages")
    for key in ("stickers", "gone", "tmdb"):
        alex.post(reverse("packages_clear"), {"key": key})
    assert not Bundle.objects.exists() and not Learned.objects.exists() and not MarketPrice.objects.exists()
    assert [*Connection.objects.values_list("service", flat=True)] == ["tmdb"]
