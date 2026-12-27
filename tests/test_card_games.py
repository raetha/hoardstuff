"""A package for each card game. docs/card-games.md says how to add one."""

import re

import pytest
from django.contrib.staticfiles import finders
from django.urls import reverse

from hoardstuff import card_games, lookup, packages
from hoardstuff.inventory.builtin_types import BUILTIN_TYPES
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.lookup import Candidate
from hoardstuff.packages import checking
from hoardstuff.plugins.loading import loaded
from hoardstuff.plugins.looking import Thing

LORCANA = {
    "format": 1, "package": "lorcana", "version": "1.0.0", "name": "Disney Lorcana", "about": "Cards with ink.",
    "of": "card-games", "is": {"maker": ["Disney Lorcana", "Lorcana"]},
    "choices": {"finish": {"options": {"Regular": "", "Cold foil": "It shines all over."}}},
    "plugins": {
        "decks": {"types": {"core": {"name": "Core", "size": 60}}, "kinds": [{"word": "song", "name": "Songs"}]},
    },
    "fields": [{"key": "ink", "label": "Ink cost", "kind": "number"}],
}  # fmt: skip


def test_a_package_makes_a_game():
    assert checking.subtype_problems(LORCANA) == []
    assert checking.beside_its_type(LORCANA, packages.about("cards")) == []
    game = card_games.made_from(LORCANA)
    assert (game.name, game.also, game.count("core", 12)) == ("Disney Lorcana", ("Lorcana",), "12 of 60 cards")
    assert game.how_to_tell_finish(["Regular", "Cold foil"]) == "It shines all over."
    assert game.kind_of("Action, Song") == 0 and game.part_for("Song") == "main" and not game.small_print.foil_mark


@pytest.fixture
def lorcana(monkeypatch):
    package = packages.Package(LORCANA)
    monkeypatch.setattr(packages, "SUBTYPES", [*packages.SUBTYPES, package])
    monkeypatch.setitem(packages._CALLED, ("card-games", "maker", "lorcana"), package)
    row = next(one for one in packages.COLLECTIONS if one.key == "card-games")
    return {field["key"]: field for field in packages._fields(row.spec)}


def test_a_type_has_what_its_subtypes_add(lorcana):
    assert lorcana["finish"]["options"][-1] == "Cold foil" and "Reverse holo" in lorcana["finish"]["options"]
    assert lorcana["ink"]["of"] == {"maker": ["Disney Lorcana", "Lorcana"]}


def test_a_card_is_only_asked_what_its_game_has(client, people, lorcana):
    kind = CollectionType.objects.get(slug="card-games")
    kind.fields = list(lorcana.values())
    kind.save()
    shelf = Collection.objects.create(owner=people["robin"], name="Binder", type=kind)
    client.force_login(people["robin"])

    def options(maker: str, **data) -> list[str]:
        card = Item.objects.create(collection=shelf, title="A card", maker=maker, data=data)
        page = client.get(reverse("item_edit", args=[card.pk])).text
        assert 'data-of="disneylorcana,lorcana" data-way="maker"' in page
        found = re.search(r'<select name="data_finish".*?</select>', page, re.DOTALL)[0]
        return re.findall(r'<option value="([^"]+)"', found)

    assert options("Pokemon") == ["Regular", "Foil", "Reverse holo"]
    assert options("Lorcana") == ["Regular", "Cold foil"]
    assert options("Pokémon", finish="Etched foil") == ["Regular", "Foil", "Reverse holo", "Etched foil"]  # what it has
    assert len(options("Uno")) == 5


@pytest.mark.parametrize(
    ("changes", "says"),
    [
        ({"is": {"maker": []}}, "“is” says by one detail"),
        ({"is": {"title": ["A"]}}, "“is” goes by maker"),
        ({"shape": "card"}, "“shape” isn't known"),
        ({"choices": {"finish": {"options": ["Foil"]}}}, "need “options”"),
        ({"choices": {"finish": {"options": {"Foil": 3}}}}, "how to tell one is a text"),
        ({"services": {"tcgplayer": "a/b"}}, "“services” says"),
        ({"plugins": {"games": {}}}, "no plugin “games”"),
        ({"plugins": {"decks": {"types": {"custom": {"name": "Own"}}}}}, "each of the “types”"),
        ({"plugins": {"decks": {"parts": ["side"]}}}, "“parts” has main"),
        ({"plugins": {"decks": {"kinds": [{"word": "Song", "name": "Songs"}]}}}, "each of the “kinds”"),
        ({"plugins": {"decks": {"last": "song"}}}, "“last” is the word"),
        ({"plugins": {"decks": {"extra": "fusion"}}}, "“extra” is a list"),
        ({"plugins": {"decks": {"styles": ["Aggro"]}}}, "at least two"),
        ({"plugins": {"decks": {"colors": {"Amber": "orange"}}}}, "each of the “colors”"),
        ({"plugins": {"decks": {"colorless": "Grey"}}}, "“colorless” is one"),
        ({"plugins": {"card-scanning": {"small_print": {"promo_set": "(a+)+"}}}}, "“promo_set” in “small_print”"),
        ({"plugins": {"card-scanning": {"small_print": {"promo_set": "("}}}}, "“promo_set” in “small_print”"),
        ({"plugins": {"card-scanning": {"small_print": {"early_sets": "../x.bin"}}}}, "“early_sets” in"),
        ({"plugins": {"card-scanning": {"small_print": {"foil_mark": [1, 2, 3]}}}}, "“foil_mark” in"),
        ({"plugins": {"card-scanning": {"look_alikes": {"lea": "Black"}}}}, "“look_alikes” is a list"),
        ({"plugins": {"card-scanning": {"backs": ["ff"]}}}, "a fingerprint"),
    ],
)  # fmt: skip
def test_what_is_wrong_with_a_subtype(changes, says):
    assert says in "\n".join(checking.subtype_problems(LORCANA | changes))


@pytest.mark.parametrize(
    ("changes", "says"),
    [
        ({"fields": [{"key": "rarity", "label": "Rarity", "kind": "text"}]}, "“rarity” is there already"),
        ({"choices": {"rarity": {"options": {"Rare": ""}}}}, "isn't a choice in"),
        ({"is": {"data.game": ["Lorcana"]}}, "doesn't have"),
        ({"statistics": {"charts": [{"count": "data.weight"}]}}, "is about one of"),
    ],
)
def test_what_does_not_fit_its_type(changes, says):
    assert says in "\n".join(checking.beside_its_type(LORCANA | changes, packages.about("cards")))
    assert checking.beside_its_type(LORCANA, None) and checking.beside_its_type(LORCANA, LORCANA)


@pytest.mark.parametrize(
    ("typed", "name"),
    [("Magic: The Gathering", "Magic: The Gathering"), ("mtg", "Magic: The Gathering"), ("Pokemon", "Pokémon"),
     ("YuGiOh", "Yu-Gi-Oh!"), ("Disney Lorcana", "Disney Lorcana"), ("", ""), ("???", "???")],
)  # fmt: skip
def test_a_game_is_known_by_what_people_call_it(typed, name):
    assert card_games.of(typed).name == name


def test_every_source_of_a_game_is_for_one_with_a_package():
    sources = [plugin for plugin in loaded().plugins.values() if plugin.only]
    assert {plugin.only for plugin in sources} <= set(card_games.GAMES)
    assert all(plugin.site.startswith("https://") for plugin in sources) and lookup.card_sources()


def test_what_the_packages_name_is_there():
    for game in card_games.GAMES.values():
        assert not game.small_print.early_sets or finders.find(game.small_print.early_sets)
        assert card_games.CUSTOM not in game.deck_types


def test_the_finishes_that_cards_have_stay():
    cards = next(one for one in BUILTIN_TYPES if one["slug"] == "card-games")
    finish = next(field for field in cards["fields"] if field["key"] == "finish")
    assert {"Regular", "Foil", "Reverse holo", "Etched foil"} <= set(finish["options"])


def test_the_package_says_how_to_tell_a_card():
    found = Candidate("Lightning Bolt", "scryfall", "a", source_url="https://scryfall.com/card/lea/161/lightning-bolt")
    assert "round corners" in found.how_to_tell and not found.how_to_tell_finish
    found.finishes = ["Regular", "Etched foil"]
    assert "metallic grain" in found.how_to_tell_finish and "LTC ★ EN" in found.how_to_tell_finish
    assert "rainbow" not in found.how_to_tell_finish
    holo = Candidate("Charizard", "tcgdex", "base1-4", finishes=["Regular", "Reverse holo"])
    assert holo.how_to_tell_finish.startswith("Regular doesn't") and not holo.how_to_tell
    assert not Candidate("Dune", "openlibrary", finishes=["Foil"]).how_to_tell_finish


@pytest.mark.parametrize(
    ("source", "game", "words"),
    [("scryfall", "magic", "Bolt+M10"), ("tcgdex", "pokemon", "Bolt+M10"), ("ygoprodeck", "yugioh", "Bolt+146")],
)
def test_todays_price_is_a_search_for_the_game(source, game, words):
    thing = Thing("Bolt", "cards", source, "a", series="M10", series_number="146")
    page = loaded().plugins[source].price_page(thing, "USD")
    assert page.startswith(f"https://www.tcgplayer.com/search/{game}/product?q=Bolt")
    assert words.partition("+")[2] in page
    assert loaded().plugins["openlibrary"].price_page(thing, "USD") == ""
