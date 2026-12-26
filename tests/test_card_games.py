"""A file for each card game: hoardstuff/card_games. docs/card-games.md says how to add one."""

import importlib
import shutil
import sys
from pathlib import Path

import pytest
from django.contrib.staticfiles import finders

from hoardstuff import card_games, lookup
from hoardstuff.inventory.builtin_types import BUILTIN_TYPES
from hoardstuff.lookup import Candidate
from hoardstuff.plugins.loading import loaded
from hoardstuff.plugins.looking import Thing

LORCANA = """
from .base import REGULAR, CardGame, DeckType

GAME = CardGame(
    name="Disney Lorcana",
    also=("Lorcana",),
    finishes={REGULAR: "", "Cold foil": "It shines all over."},
    deck_types={"core": DeckType("Core", 60)},
)
"""


def test_a_new_file_is_a_new_game(tmp_path, monkeypatch):
    shutil.copytree(Path(card_games.__file__).parent, tmp_path / "more_games")
    (tmp_path / "more_games/lorcana.py").write_text(LORCANA)
    monkeypatch.syspath_prepend(tmp_path)
    try:
        games = importlib.import_module("more_games")
        assert set(games.GAMES) == {*card_games.GAMES, "Disney Lorcana"}
        assert games.of("lorcana").count("core", 12) == "12 of 60 cards"
        assert games.of("Lorcana").how_to_tell_finish(["Regular", "Cold foil"]) == "It shines all over."
        assert "Cold foil" in games.finishes() and set(card_games.finishes()) < set(games.finishes())
    finally:
        for name in [name for name in sys.modules if name.partition(".")[0] == "more_games"]:
            del sys.modules[name]


@pytest.mark.parametrize(
    ("typed", "name"),
    [("Magic: The Gathering", "Magic: The Gathering"), ("mtg", "Magic: The Gathering"), ("Pokemon", "Pokémon"),
     ("YuGiOh", "Yu-Gi-Oh!"), ("Disney Lorcana", "Disney Lorcana"), ("", ""), ("???", "???")],
)  # fmt: skip
def test_a_game_is_known_by_what_people_call_it(typed, name):
    assert card_games.of(typed).name == name


def test_every_source_of_a_game_is_for_one_with_a_file():
    sources = [plugin for plugin in loaded().plugins.values() if plugin.only]
    assert {plugin.only for plugin in sources} <= set(card_games.GAMES)
    assert all(plugin.site.startswith("https://") for plugin in sources) and lookup.card_sources()


def test_what_the_files_name_is_there():
    for game in card_games.GAMES.values():
        assert not game.small_print.early_sets or finders.find(game.small_print.early_sets)
        assert set(game.finishes) <= set(card_games.finishes())
        assert card_games.CUSTOM not in game.deck_types


def test_the_finishes_that_cards_have_stay():
    cards = next(one for one in BUILTIN_TYPES if one["slug"] == "card-games")
    finish = next(field for field in cards["fields"] if field["key"] == "finish")
    assert {"Regular", "Foil", "Reverse holo", "Etched foil"} <= set(finish["options"])


def test_the_file_says_how_to_tell_a_card():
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
