"""Decks of cards: what is in one, what stays right when cards change, and who may do what."""

from importlib import import_module
from types import SimpleNamespace

import pytest
from django.apps import apps
from django.db import connection
from django.urls import reverse
from django.utils import timezone

from hoardstuff import packages
from hoardstuff.bundles import keeping as bundles
from hoardstuff.bundles import showing
from hoardstuff.bundles.kinds import named
from hoardstuff.bundles.models import Bundle, Inside
from hoardstuff.inventory import copies, parting, places, removing, whereabouts
from hoardstuff.inventory.models import Collection, CollectionType, Item, Place
from hoardstuff.lookup import Candidate
from hoardstuff.plugins import running
from hoardstuff.plugins.here import Bundle as Deck
from hoardstuff.plugins.here import Here, Row
from hoardstuff.plugins.included.scryfall import Scryfall

MAGIC, POKEMON, YUGIOH = "Magic: The Gathering", "Pokémon", "Yu-Gi-Oh!"
pytestmark = pytest.mark.django_db


@pytest.fixture
def robin(people):
    return people["robin"]


@pytest.fixture
def sam(people):
    return people["sam"]


@pytest.fixture
def shelf(robin):
    return Collection.objects.create(
        owner=robin, name="Binder", type=CollectionType.objects.get(slug="card-games"), wall="plum"
    )


@pytest.fixture
def as_robin(client, robin):
    client.force_login(robin)
    return client


def card(shelf, title="Sol Ring", many=1, **more):
    data = more.pop("data", {})
    return shelf.items.create(
        title=title, maker=more.pop("maker", MAGIC), added_by=shelf.owner, copies=many, data=data, **more
    )


def deck(shelf, name="Artifacts", **more):
    owner, place = more.pop("owner", shelf.owner), more.pop("place", None)
    return bundles.start(named("decks", "deck"), shelf, name, {"game": MAGIC} | more, owner=owner, place=place)


def inside(found) -> dict:
    return {(row.item.title, row.part): row.count for row in bundles.inside_of(Bundle.objects.get(pk=found.pk))}


def page(name, found):
    return f"{found.href}{name}"


def new(shelf):
    return reverse("plugin_page", args=[shelf.pk, "decks", "new/"])


@pytest.fixture
def plugin():
    """The code of the plugin, by the name of each file."""
    running.loaded()
    return lambda name: import_module(f"hoardstuff_plugin_decks.{name}")


@pytest.fixture
def game_of(plugin):
    return lambda name: plugin("games").Game(name, packages.told("decks", name))


@pytest.fixture
def laid(rf, plugin):
    """A deck as the pages of the plugin show it."""

    def lay(found, person=None):
        request = rf.get("/")
        request.user = person or found.owner
        here = Here(request, found.collection, running.loaded()["decks"])
        rows = [Row(row, here) for row in bundles.inside_of(found)]
        return plugin("deck").Deck(here, Deck(found, here), rows)

    return lay


# ---- how many are where


def test_a_copy_is_in_one_deck_at_a_time(shelf):
    ring, one, two = card(shelf, many=3), deck(shelf), deck(shelf, "Goblins")
    assert bundles.put(one, ring, 2) == 2
    assert bundles.put(two, ring, 2) == 1  # there is no more that is free
    assert bundles.put(two, ring, 2, from_others=True) == 2
    assert (inside(one), inside(two)) == ({}, {("Sol Ring", "main"): 3})
    bundles.tell(ring)
    assert ring.free == 0


def test_fewer_copies_are_fewer_in_the_deck_and_back_again(shelf):
    ring, one, two = card(shelf, many=3), deck(shelf), deck(shelf, "Goblins")
    bundles.put(one, ring, 2)
    bundles.put(two, ring, 1)
    Item.objects.filter(pk=ring.pk).update(copies=1)
    assert (inside(one), inside(two)) == ({("Sol Ring", "main"): 1}, {})
    Item.objects.filter(pk=ring.pk).update(copies=3)
    assert (inside(one), inside(two)) == ({("Sol Ring", "main"): 2}, {("Sol Ring", "main"): 1})


def test_what_a_row_says_beyond_what_is_there_takes_nothing_later(shelf):
    ring, one, two = card(shelf, many=3), deck(shelf), deck(shelf, "Goblins")
    bundles.put(one, ring, 3)
    Item.objects.filter(pk=ring.pk).update(copies=1)
    bundles.take_out(one.inside.get())
    Item.objects.filter(pk=ring.pk).update(copies=3)
    assert bundles.put(two, ring, 3) == 3
    assert inside(one) == {}


def test_a_removed_card_is_out_of_the_deck_until_it_is_back(shelf, robin):
    ring, one = card(shelf), deck(shelf)
    bundles.put(one, ring)
    removing.put_in_bin(ring, by=robin)
    assert inside(one) == {}
    Item.everything.filter(pk=ring.pk).update(binned_at=None)
    assert inside(one) == {("Sol Ring", "main"): 1}


def test_a_copy_set_apart_and_counted_again(shelf, robin):
    ring, one = card(shelf, many=3), deck(shelf)
    bundles.put(one, ring, 3)
    apart = copies.set_apart(ring, by=robin)
    assert sorted(row.count for row in bundles.inside_of(one)) == [1, 2]
    assert copies.join(Item.objects.get(pk=ring.pk), apart, by=robin) == []
    assert inside(one) == {("Sol Ring", "main"): 3}


def test_setting_apart_leaves_the_deck_alone_while_enough_stay(shelf, robin):
    ring, one = card(shelf, many=3), deck(shelf)
    bundles.put(one, ring, 2)
    apart = copies.set_apart(ring, by=robin)
    assert not apart.inside_of.exists()
    assert inside(one) == {("Sol Ring", "main"): 2}


def test_who_leaves_a_collection_takes_their_decks(shelf, sam):
    shelf.memberships.create(user=sam, role="member")
    shelf = Collection.objects.visible_to(sam).with_people().get(pk=shelf.pk)
    hers = card(shelf, owner=sam)
    one = deck(shelf, owner=sam)
    bundles.put(one, hers)
    to = Collection.objects.create(owner=sam, name="Mine", type=shelf.type)
    parting._move(sam, shelf, to)
    one.refresh_from_db()
    assert one.collection == to
    assert inside(one) == {("Sol Ring", "main"): 1}


def test_how_many_are_in_which_deck(shelf, robin, sam):
    ring, one, two = card(shelf, many=5), deck(shelf), deck(shelf, "Goblins")
    loose = card(shelf, "Loose one")
    bundles.put(one, ring, 2)
    bundles.put(two, ring, 1)
    held = bundles.holding(robin, [ring, loose])
    assert {pk: [(row.bundle, many) for row, many in rows] for pk, rows in held.items()} == {
        ring.pk: [(one, 2), (two, 1)]
    }
    assert bundles.holding(sam, [ring]) == {ring.pk: [(None, 2), (None, 1)]}


# ---- what a deck is


@pytest.mark.parametrize(
    ("game", "kind", "total", "says"),
    [
        (MAGIC, "commander", 94, "94 of 100 cards"),
        (MAGIC, "commander", 101, "101 of 100 cards"),
        (MAGIC, "modern", 42, "42 of 60 cards"),
        (MAGIC, "modern", 61, "61 cards"),
        (MAGIC, "custom", 1, "1 card"),
        (POKEMON, "standard", 60, "60 of 60 cards"),
        ("Lorcana", "", 7, "7 cards"),
    ],
)
def test_how_many_cards_it_says(game_of, game, kind, total, says):
    assert game_of(game).count(kind, total) == says


def test_what_every_game_says_fits_together(game_of):
    assert set(packages.told_of("decks")) == {MAGIC, POKEMON, YUGIOH}
    for game in map(game_of, packages.told_of("decks")):
        assert "main" in game.parts and set(game.parts) <= set(named("decks", "deck").parts)
        assert bool(game.extra) == ("extra" in game.parts)


def test_every_copy_counts_and_the_sideboard_is_told_apart(shelf, laid):
    one = deck(shelf, format="modern")
    bundles.put(one, card(shelf, "Forest", 20), 20)
    bundles.put(one, card(shelf, "Naturalize", 3), 3, "side")
    assert laid(one).counted == "20 of 60 cards"
    assert [part["total"] for part in laid(one).beside] == [3]


def test_the_commander_says_the_colors(shelf, laid):
    one = deck(shelf, format="commander")
    bundles.put(one, card(shelf, "Forest", data={"colors": ["Green"]}))
    assert laid(one).colors == ["Green"]
    bundles.put(one, card(shelf, "Breya", data={"colors": ["Red", "Blue"]}), 1, "commander")
    assert laid(one).colors == ["Blue", "Red"]
    one.data["colors"] = ["White"]
    assert laid(one).colors == ["White"]


def test_cards_go_in_their_part_and_group(shelf, laid, game_of):
    magic, yugioh = game_of(MAGIC), game_of(YUGIOH)
    assert (yugioh.part_for("Fusion Monster"), yugioh.part_for("Normal Monster")) == ("extra", "main")
    for game, says, name in (
        (magic, "Basic Land — Forest", "Lands"), (magic, "Artifact Creature — Golem", "Creatures"),
        (magic, "Legendary Artifact", "Artifacts"), (magic, "Creature — Human // Land", "Creatures"),
        (game_of(POKEMON), "Pokémon, Fire, Basic", "Pokémon"), (yugioh, "Spell Card", "Spells"),
    ):  # fmt: skip
        assert game.kinds[game.kind_of(says)]["name"] == name
    assert magic.kind_of("") == len(magic.kinds)
    one = deck(shelf, format="commander")
    for title, kind, many, part in (
        ("Forest", "Basic Land — Forest", 20, ""), ("Elf", "Creature — Elf", 3, ""), ("Vault", "Artifact", 2, ""),
        ("Queen", "Legendary Creature — Elf", 1, "commander"), ("Other", "", 1, ""),
        ("Bolt", "Instant", 4, "side"),
    ):  # fmt: skip
        bundles.put(one, card(shelf, title, many, data={"kind": kind}), many, part)
    told = [(str(kind["name"]), kind["total"]) for kind in laid(one).kinds]
    assert told == [("Creatures", 4), ("Artifacts", 2), ("Lands", 20), ("Other cards", 1)]
    told = [(str(group["name"]), group["total"]) for group in laid(one).groups]
    assert told[:2] == [("Commander", 1), ("Creatures", 3)] and told[-1] == ("Sideboard", 4)


# ---- the pages


def test_starting_and_changing_a_deck(as_robin, shelf):
    form = as_robin.get(new(shelf), {"game": MAGIC})
    assert b"Commander" in form.content and b"Custom" in form.content
    given = {"game": MAGIC, "name": " Artifact  Deck ", "format": "commander", "format_name": "ignored"}
    answer = as_robin.post(new(shelf), given, follow=True)
    one = Bundle.objects.get()
    assert (one.name, one.data) == ("Artifact Deck", {"game": MAGIC, "format": "commander"})
    assert b"0 of 100 cards" in answer.content
    given |= {"format": "custom", "format_name": "At home"}
    answer = as_robin.post(page("edit/", one), given, follow=True)
    assert b"At home" in answer.content and b"0 cards" in answer.content
    assert b"Artifact Deck" in as_robin.get(reverse("collection", args=[shelf.pk]) + "?view=decks").content


def test_a_game_without_known_types_asks_for_words(as_robin, shelf):
    card(shelf, "Elsa", maker="Lorcana")
    given = {"game": "Lorcana", "name": "Ice", "format_name": "Core"}
    answer = as_robin.post(new(shelf), given, follow=True)
    assert (Bundle.objects.get().says("format"), b"Core" in answer.content) == ("custom", True)


def test_moving_cards_in_and_out(as_robin, shelf):
    ring, one, two = card(shelf, many=3), deck(shelf), deck(shelf, "Goblins")
    found = as_robin.get(page("fill/", one))
    assert b"Sol Ring" in found.content
    as_robin.post(page("fill/", one), {"item": ring.pk, f"count-{ring.pk}": 2})
    row = one.inside.get()
    assert inside(one) == {("Sol Ring", "main"): 2}
    as_robin.post(page("change/", one), {"row": row.pk, "more": 1})
    assert inside(one) == {("Sol Ring", "main"): 3}
    said = as_robin.post(page("change/", one), {"row": row.pk, "more": 1}, follow=True)
    assert b"no more of Sol Ring" in said.content
    as_robin.post(page("change/", one), {"row": row.pk, "fewer": 1})
    as_robin.post(page("change/", one), {"row": row.pk, "part": "commander"})
    assert inside(one) == {("Sol Ring", "main"): 1, ("Sol Ring", "commander"): 1}
    lead = one.inside.get(part="commander")
    as_robin.post(page("change/", one), {"row": lead.pk, "to": two.pk})
    assert inside(two) == {("Sol Ring", "main"): 1}
    as_robin.post(page("change/", one), {"row": one.inside.get().pk, "out": 1})
    assert inside(one) == {}
    for view in ("", "?view=pictures"):
        assert b"Sol Ring" in as_robin.get(two.href + view).content


def test_from_the_cards_own_page(as_robin, shelf):
    ring, one = card(shelf), deck(shelf)
    assert b"Put it in" in as_robin.get(reverse("item", args=[ring.pk])).content
    as_robin.post(reverse("item_into", args=[ring.pk]), {"into": one.pk, "count": 1})
    assert b"Artifacts" in as_robin.get(reverse("item", args=[ring.pk])).content
    as_robin.post(reverse("item_into", args=[ring.pk]), {"out": one.inside.get().pk})
    assert inside(one) == {}


def test_deleting_a_deck_keeps_its_cards(as_robin, shelf):
    ring, one = card(shelf), deck(shelf)
    bundles.put(one, ring)
    as_robin.post(page("delete/", one), {"keep": 1})
    assert inside(one) == {}
    as_robin.post(page("delete/", one))
    assert not Bundle.objects.exists() and Item.objects.filter(pk=ring.pk).exists()


def test_the_search_finds_decks_and_what_is_in_none(as_robin, shelf):
    one = deck(shelf, "Artifact Deck")
    bundles.put(one, card(shelf))
    card(shelf, "Loose one")
    assert one.href in as_robin.get(reverse("search"), {"q": "artifact deck"}).content.decode()
    names = [item.title for item in as_robin.get(reverse("search"), {"deck": one.pk}).context["page"]]
    assert names == ["Sol Ring"]
    names = [item.title for item in as_robin.get(reverse("search"), {"deck": "none"}).context["page"]]
    assert names == ["Loose one"]


# ---- adding while scanning


def found(title="Sol Ring", **more):
    return Candidate(title=title, maker=MAGIC, source="scryfall", source_id="abc", **more)


def test_scanning_into_a_deck(as_robin, shelf, monkeypatch):
    monkeypatch.setattr("hoardstuff.importing.filling.complete_soon", lambda *a, **k: None)
    monkeypatch.setattr("hoardstuff.inventory.looking_up.lookup.find", lambda *a, **k: _answer())
    one = deck(shelf, format="commander")
    asked = as_robin.get(reverse("item_find", args=[shelf.pk]), {"into": one.pk})
    assert b"0 of 100 cards" in asked.content
    given = {"candidate": found().signed, "copies": 3, "into": one.pk}
    said = as_robin.post(reverse("item_quick_add", args=[shelf.pk]), given, headers={"X-Popup": "1"})
    assert b"3 of 100 cards" in said.content
    ring = Item.objects.get()
    more = {"adding": 1, "copies": 2, "into": one.pk}
    said = as_robin.post(reverse("item_one_more", args=[ring.pk]), more, headers={"X-Popup": "1"})
    assert b"5 of 100 cards" in said.content
    # Without a deck it goes in none.
    as_robin.post(reverse("item_one_more", args=[ring.pk]), {"adding": 1})
    assert inside(one) == {("Sol Ring", "main"): 5}
    said = as_robin.post(reverse("bundle_put", args=[shelf.pk, one.pk]), {"item": ring.pk}, headers={"X-Popup": "1"})
    assert b"6 of 100 cards" in said.content


def _answer():
    raise AssertionError("nothing is looked up here")


def test_what_is_here_already_can_be_put_in(shelf, robin):
    ring, one, two = card(shelf, many=2), deck(shelf), deck(shelf, "Goblins")
    bundles.put(two, ring)
    result = found()
    result.owned, result.others = ring, []
    showing.tell_found(one, shelf, robin, [result])
    assert (result.could_go[0].free, result.could_go[0].elsewhere_in) == (1, [two])
    bundles.put(one, ring, 2, from_others=True)
    showing.tell_found(one, shelf, robin, [result])
    assert result.could_go == []


# ---- who may


def test_only_who_may_changes_a_deck(client, shelf, sam):
    ring, one = card(shelf), deck(shelf)
    client.force_login(sam)
    assert client.get(one.href).status_code == 404
    share = shelf.memberships.create(user=sam, role="viewer")
    assert client.get(one.href).status_code == 200
    ways = [
        (page("edit/", one), {"name": "x"}), (page("fill/", one), {"item": ring.pk}),
        (page("change/", one), {"row": 1}), (page("delete/", one), {}),
        (reverse("bundle_put", args=[shelf.pk, one.pk]), {"item": ring.pk}),
    ]  # fmt: skip
    for role in ("viewer", "member"):
        shelf.memberships.filter(pk=share.pk).update(role=role)
        assert {client.post(address, given).status_code for address, given in ways} <= {403, 404}
    assert client.post(new(shelf), {"name": "Hers", "game": MAGIC}).status_code == 302
    hers = Bundle.objects.get(owner=sam)
    client.post(page("fill/", hers), {"item": ring.pk})  # it isn't theirs to move
    assert not Inside.objects.exists()


def test_not_on_a_public_page_or_for_other_things(client, as_robin, shelf, robin):
    one = deck(shelf, "Secret plan")
    Collection.objects.filter(pk=shelf.pk).update(public_token="t" * 32)
    bundles.put(one, ring := card(shelf))
    client.logout()
    for address in (
        reverse("public", args=["t" * 32]) + "?view=decks",
        reverse("public_item", args=["t" * 32, ring.pk]),
    ):
        answer = client.get(address)
        assert answer.status_code == 200 and b"Secret plan" not in answer.content
    books = Collection.objects.create(owner=robin, name="Books", type=CollectionType.objects.get(slug="books"))
    client.force_login(robin)
    assert client.get(new(books)).status_code == 404


def test_where_a_deck_is_only_shows_to_who_sees_the_place(client, shelf, robin, sam):
    box = Place.objects.create(name="Hidden drawer", user=robin)
    one = deck(shelf, place=box)
    shelf.memberships.create(user=sam, role="manager")
    client.force_login(robin)
    assert b"Hidden drawer" in client.get(one.href).content
    assert b"Artifacts" in client.get(reverse("place", args=[box.pk])).content
    client.force_login(sam)
    assert b"Hidden drawer" not in client.get(one.href).content
    client.post(page("edit/", one), {"name": "Changed", "game": MAGIC})
    one.refresh_from_db()
    assert (one.name, one.place) == ("Changed", box)
    places.take_away(box)
    one.refresh_from_db()
    assert one.place is None


# ---- colors


@pytest.mark.parametrize(
    ("said", "colors"),
    [(["U", "W"], ["White", "Blue"]), ([], ["Colorless"]), (None, [])],
)
def test_scryfall_says_the_colors(said, colors):
    answer = {"id": "x1", "name": "A card", "oracle_id": "o1"} | ({"color_identity": said} if said is not None else {})
    assert Scryfall._card(answer, printing=True).data["colors"] == colors


def test_cards_from_before_are_asked_for_their_colors(shelf):
    old, other = card(shelf, source="scryfall", checked_at=timezone.now()), card(shelf, "Mine")
    move = import_module("hoardstuff.decks.migrations.0002_ask_colors")
    move.ask_again(apps, SimpleNamespace(connection=connection))
    old.refresh_from_db()
    other.refresh_from_db()
    assert old.checked_at.year == 2000 and other.checked_at is None


# ---- while copies move

RING = {"source": "scryfall", "source_id": "ring-1"}


def test_copies_that_come_to_a_pile_do_not_go_to_a_deck_that_once_had_more(shelf, robin):
    box = places.from_text("Box", robin)
    these, pile = (card(shelf, many=4, place=place, **RING) for place in (None, box))
    found = deck(shelf)
    bundles.put(found, pile, 4)
    Item.objects.filter(pk=pile.pk).update(copies=1)
    assert inside(found) == {("Sol Ring", "main"): 1}
    whereabouts.move(these, 2, box, by=robin)
    assert Item.objects.get(pk=pile.pk).copies == 3
    assert inside(found) == {("Sol Ring", "main"): 1}


def test_any_copy_will_do_but_a_foil_or_a_signed_one_is_not_any(shelf):
    plain, found = card(shelf, **RING), deck(shelf)
    card(shelf, **RING, data={"finish": "Foil"}, edited=["data.finish"])
    card(shelf, **RING, signed=True)
    assert bundles.put_any(found, plain, 3) == 1
