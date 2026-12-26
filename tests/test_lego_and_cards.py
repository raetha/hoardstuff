"""The answers here follow each source's documentation, cut down to what is read from them."""

import gzip
import json
from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from hoardstuff import lookup, siteconfig
from hoardstuff.importing.filling import fill
from hoardstuff.importing.spreadsheet import guess
from hoardstuff.inventory import values
from hoardstuff.inventory.copies import same
from hoardstuff.inventory.models import Collection, CollectionType, Item, MarketPrice
from hoardstuff.lookup import SourceError, Words, set_number
from hoardstuff.plugins.included.scryfall import Scryfall
from hoardstuff.plugins.included.tcgdex import TcgDex
from hoardstuff.plugins.included.ygoprodeck import YgoProDeck
from hoardstuff.plugins.looking import Thing
from hoardstuff.wishes.models import WishList

from .conftest import Answer
from .test_lookup import UPC

pytestmark = pytest.mark.django_db


def packed(text: str) -> bytes:
    return gzip.compress(text.strip().encode())


SETS = """
set_num,name,year,theme_id,num_parts,img_url
75192-1,Millennium Falcon,2017,171,7541,https://cdn.example/75192.jpg
7965-1,Millennium Falcon,2011,158,1254,https://cdn.example/7965.jpg
5005747-1,Millennium Falcon Key Chain,2019,158,0,
10294-1,Titanic,2021,721,9092,https://cdn.example/10294.jpg
"""
BRICKSET = {"status": "success", "matches": 1, "sets": [{
    "setID": 1, "number": "75192", "numberVariant": 1, "name": "Millennium Falcon", "year": 2017,
    "theme": "Star Wars", "subtheme": "Ultimate Collector Series", "pieces": 7541, "minifigs": 10,
    "ageRange": {"min": 16}, "barcode": {"EAN": "5702015869935"}, "bricksetURL": "https://brickset.com/sets/75192-1",
    "image": {"thumbnailURL": "https://images.example/s.jpg", "imageURL": "https://images.example/l.jpg"},
}]}  # fmt: skip
BOLT = {
    "id": "aaaa-1", "oracle_id": "orac-1", "name": "Lightning Bolt", "lang": "en", "released_at": "1993-08-05",
    "set": "lea", "set_name": "Limited Edition Alpha", "collector_number": "161", "rarity": "common",
    "artist": "Christopher Rush", "finishes": ["nonfoil"], "type_line": "Instant",
    "oracle_text": "Lightning Bolt deals 3 damage to any target.",
    "image_uris": {"normal": "https://cards.example/n.jpg", "large": "https://cards.example/l.jpg"},
    "scryfall_uri": "https://scryfall.com/card/lea/161?utm_source=api",
}  # fmt: skip
BOLT_2010 = BOLT | {
    "id": "aaaa-2", "set": "m10", "set_name": "Magic 2010", "collector_number": "146", "released_at": "2009-07-17",
    "finishes": ["nonfoil", "foil"],
}  # fmt: skip
CHARIZARD = {
    "id": "base1-4", "localId": "4", "name": "Charizard", "image": "https://assets.example/base1/4",
    "category": "Pokemon", "types": ["Fire"], "stage": "Stage2", "rarity": "Rare", "illustrator": "Mitsuhiro Arita",
    "set": {"id": "base1", "name": "Base Set"}, "variants": {"normal": False, "holo": True, "reverse": False},
    "attacks": [{"name": "Fire Spin", "effect": "Discard 2 Energy cards.", "damage": 100}],
}  # fmt: skip
MAGICIAN = {"data": [{
    "id": 46986414, "name": "Dark Magician", "type": "Normal Monster", "desc": "The ultimate wizard.",
    "ygoprodeck_url": "https://ygoprodeck.com/card/dark-magician-4003",
    "card_images": [{"image_url": "https://pics.example/46986414.jpg"}],
    "card_sets": [
        {"set_name": "Legend of Blue Eyes White Dragon", "set_code": "LOB-005", "set_rarity": "Ultra Rare"},
        {"set_name": "Starter Deck: Yugi", "set_code": "SDY-006", "set_rarity": "Ultra Rare"},
    ],
}]}  # fmt: skip


@pytest.fixture
def lego(web):
    web.answers |= {
        "/sets.csv.gz": packed(SETS),
        "/themes.csv.gz": packed("id,name,parent_id\n158,Star Wars,\n171,Ultimate Collector Series,158\n721,Icons,"),
        "/inventories.csv.gz": packed("id,version,set_num\n1,1,75192-1\n2,2,75192-1"),
        "/inventory_minifigs.csv.gz": packed("inventory_id,fig_num,quantity\n1,a,1\n2,a,7\n2,b,3"),
    }
    return web


@pytest.fixture
def cards(web):
    web.answers |= {
        "scryfall.com/sets": {"data": [
            {"code": "lea", "name": "Limited Edition Alpha"}, {"code": "m10", "name": "Magic 2010"},
        ]},
        "unique=prints": {"data": [BOLT_2010, BOLT], "has_more": False, "total_cards": 2},
        "unique=cards": {"data": [BOLT], "has_more": False, "total_cards": 1},
        "scryfall.com/cards/aaaa-2": BOLT_2010,
        "tcgdex.net/v2/en/series/tcgp": {"sets": [{"id": "A1", "name": "Genetic Apex"}]},
        "tcgdex.net/v2/en/sets/base1": {"id": "base1", "releaseDate": "1999-01-09", "cards": [CHARIZARD]},
        "tcgdex.net/v2/en/sets": [{"id": "base1", "name": "Base Set"}, {"id": "A1", "name": "Genetic Apex"}],
        "tcgdex.net/v2/en/cards/base1-4": CHARIZARD,
        "tcgdex.net/v2/en/cards?": [
            {"id": "A1-036", "localId": "036", "name": "Charizard ex"},
            {"id": "base1-4", "localId": "4", "name": "Charizard", "image": "https://assets.example/base1/4"},
        ],
        "ygoprodeck.com/api/v7/cardsets": [
            {"set_name": "Legend of Blue Eyes White Dragon", "set_code": "LOB", "tcg_date": "2002-03-08"},
        ],
        "ygoprodeck.com/api/v7/cardinfo": MAGICIAN,
    }  # fmt: skip
    return web


def _shelf(person, slug):
    return Collection.objects.create(owner=person, name=slug, type=CollectionType.objects.get(slug=slug))


# ---- LEGO


@pytest.mark.parametrize("asked", ["75192", "LEGO 75192-1", Words(number="75192"), Words("ultimate falcon")])
def test_a_set_by_its_number_or_name(lego, asked):
    found = lookup.find("lego", asked).candidates
    assert [one.source_id for one in found] == ["75192-1"]
    one = lookup.enrich(found[0])
    assert (one.title, one.maker, one.year) == ("Millennium Falcon", "Star Wars", 2017)
    assert one.data["subtheme"] == "Ultimate Collector Series"
    assert (one.data["pieces"], one.data["minifigs"]) == (7541, 10)


def test_newest_set_first_and_key_rings_last(lego):
    found = lookup.find("lego", "falcon").candidates
    assert [one.source_id for one in found] == ["75192-1", "7965-1", "5005747-1"]
    assert not found[2].cover_url
    assert [one.source_id for one in lookup.find("lego", Words("falcon", year=2011)).candidates] == ["7965-1"]


def test_what_someone_looks_for_is_not_sent(lego):
    lookup.find("lego", "millennium falcon")
    assert lego.asked and not any("falcon" in address.lower() for address, _ in lego.asked)


def test_a_damaged_list_is_said_plainly(web):
    web.answers["/themes.csv.gz"] = b"not a list"
    result = lookup.find("lego", "falcon")
    assert result.problems == ["Rebrickable sent something that can't be read."] and not result.candidates


def test_brickset_comes_first_with_a_key(lego):
    siteconfig.save("brickset_key", "hush")
    lego.answers["brickset.com"] = BRICKSET
    one = lookup.find("lego", "75192").candidates[0]
    assert (one.source, one.source_id, one.identifier) == ("brickset", "75192-1", "5702015869935")
    assert (one.data["min_age"], one.data["minifigs"]) == (16, 10)


def test_rebrickable_answers_when_brickset_is_used_up(lego):
    siteconfig.save("brickset_key", "hush")
    lego.answers["brickset.com"] = {"status": "error", "message": "API limit exceeded"}
    result = lookup.find("lego", "75192")
    assert result.problems == ["Brickset says: API limit exceeded."]
    assert result.candidates[0].source == "rebrickable"


@pytest.mark.parametrize(
    ("shop", "number"),
    [
        ("LEGO Star Wars Millennium Falcon 75192 Building Kit (7541 Pieces)", "75192"),
        ("LEGO Icons 10294 Titanic 9,090 pcs", "10294"),
        ("Lego 2021 Advent Calendar 60303", "60303"),
        ("LEGO City Police 2010", "2010"),
        ("LEGO Friends House", ""),
    ],
)
def test_set_numbers_in_shop_titles(shop, number):
    assert set_number(shop) == number


def test_a_scanned_box_leads_to_its_set(lego):
    title = "LEGO Star Wars Millennium Falcon 75192 Building Kit (7541 Pieces)"
    lego.answers["upcitemdb.com"] = {"items": [{"ean": "0" + UPC, "title": title}]}
    result = lookup.find("lego", UPC)
    assert [(one.source_id, one.identifier) for one in result.candidates] == [("75192-1", UPC)]
    assert not result.certain


@pytest.mark.parametrize("number", ["75192", "75192-1"])
def test_a_set_from_a_list_is_known_by_its_number(people, lego, number):
    item = _shelf(people["robin"], "lego").items.create(
        title="My big Falcon", data={"set_number": number}, edited=["title", "data.set_number"]
    )
    fill(item)
    item.refresh_from_db()
    assert (item.source_id, item.title, item.data["pieces"]) == ("75192-1", "My big Falcon", 7541)


# ---- cards


def test_every_game_is_asked_and_each_result_says_which(cards):
    result = lookup.find("cards", "a")
    assert {one.maker for one in result.candidates} == {"Magic: The Gathering", "Pokémon", "Yu-Gi-Oh!"}
    assert not result.more and not result.problems


def test_the_name_that_was_typed_comes_first(cards):
    assert lookup.find("cards", "dark magician").candidates[0].maker == "Yu-Gi-Oh!"


@pytest.mark.parametrize(("game", "maker"), [("pokemon", "Pokémon"), ("Yu Gi Oh", "Yu-Gi-Oh!")])
def test_one_game_only(cards, game, maker):
    assert {one.maker for one in lookup.find("cards", Words("a", maker=game)).candidates} == {maker}
    others = {"Pokémon": "ygoprodeck", "Yu-Gi-Oh!": "tcgdex"}
    assert not any(others[maker] in address or "scryfall" in address for address, _ in cards.asked)


def test_a_game_nobody_knows_gives_nothing(cards):
    result = lookup.find("cards", Words("Elsa", maker="Lorcana"))
    assert not result.candidates and not result.problems and not cards.asked


def test_a_source_that_fails_leaves_the_others(cards):
    cards.answers["ygoprodeck.com/api/v7/cardinfo"] = Answer({}, 500)
    result = lookup.find("cards", "a")
    assert len(result.problems) == 1 and "YGOPRODeck" in result.problems[0]
    assert {one.maker for one in result.candidates} == {"Magic: The Gathering", "Pokémon"}


def test_no_such_card_is_not_a_problem(cards):
    cards.answers["ygoprodeck.com/api/v7/cardinfo"] = Answer({"error": "No card matching your query"}, 400)
    assert not lookup.find("cards", Words("xyzzy", maker="yugioh")).problems


def test_printings_of_a_magic_card(cards):
    work = lookup.find("cards", Words("lightning bolt", maker="magic")).candidates[0]
    assert work.has_editions and not work.series and not work.year
    first, second = lookup.editions(work, Words()).candidates
    assert (first.series, first.series_number, first.year, first.data["finish"]) == ("Magic 2010", "146", 2009, "")
    assert (second.series, second.data["finish"], second.data["rarity"]) == (
        "Limited Edition Alpha", "Regular", "Common",
    )  # fmt: skip
    assert not first.has_editions and second.source_url == "https://scryfall.com/card/lea/161"
    assert [one.series for one in lookup.editions(work, Words(publisher="alpha")).candidates] == [second.series]
    assert lookup.again("scryfall", "aaaa-2", "cards").series_number == "146"
    assert lookup.again("scryfall", work.source_id, "cards").source_id == work.source_id


def test_a_magic_set_and_number_lead_to_the_printing(cards):
    found = lookup.find("cards", Words(publisher="alpha", number="161", maker="magic")).candidates
    assert found and not found[0].has_editions
    asked = next(address for address, _ in cards.asked if "cards/search" in address)
    assert "set%3Alea" in asked and "number%3A%22161%22" in asked and "m10" not in asked


def test_the_magic_card_itself_comes_before_longer_names(cards):
    longer = BOLT | {"id": "aaaa-9", "oracle_id": "orac-9", "name": "Emeritus of Conflict // Lightning Bolt"}
    cards.answers["unique=cards"] = {"data": [longer, BOLT], "has_more": False}
    found = lookup.find("cards", Words("lightning bolt", maker="magic")).candidates
    assert [one.title for one in found] == ["Lightning Bolt", longer["name"]]


@pytest.mark.parametrize("asked", ["Charizard 4/102", Words("Charizard", number="4/102", maker="pokemon")])
def test_the_size_of_a_pokemon_set_tells_two_printings_apart(cards, asked):
    cards.answers["tcgdex.net/v2/en/sets"] = [
        {"id": "base4", "name": "Base Set 2", "cardCount": {"total": 130, "official": 130}},
        {"id": "base1", "name": "Base Set", "cardCount": {"total": 102, "official": 102}},
    ]
    cards.answers["tcgdex.net/v2/en/cards?"] = [
        {"id": "base4-4", "localId": "4", "name": "Charizard"}, {"id": "base1-4", "localId": "4", "name": "Charizard"},
    ]  # fmt: skip
    found = [one for one in lookup.find("cards", asked).candidates if one.maker == "Pokémon"]
    assert [one.series for one in found] == ["Base Set", "Base Set 2"]


@pytest.mark.parametrize("asked", ["Charizard 4/102", Words(publisher="base set", number="004", maker="pokemon")])
def test_a_pokemon_card(cards, asked):
    found = [one for one in lookup.find("cards", asked).candidates if one.maker == "Pokémon"]
    assert [one.source_id for one in found] == ["base1-4"]
    one = lookup.enrich(found[0])
    assert (one.series, one.series_number, one.year) == ("Base Set", "4", 1999)
    assert (one.data["finish"], one.data["artist"]) == ("Foil", "Mitsuhiro Arita")
    assert one.data["rules"] == "Fire Spin: Discard 2 Energy cards."


def test_cards_that_only_exist_on_a_phone_are_left_out(cards):
    found = lookup.find("cards", Words("charizard", maker="pokemon")).candidates
    assert [one.source_id for one in found] == ["base1-4"]


def test_printings_of_a_yugioh_card(cards):
    work = lookup.find("cards", Words("dark magician", maker="yugioh")).candidates[0]
    assert work.has_editions and not work.cover_url and work.cover_full
    first, _ = lookup.editions(work, Words()).candidates
    assert (first.series_number, first.year, first.data["rarity"]) == ("LOB-005", 2002, "Ultra Rare")
    assert lookup.again("ygoprodeck", first.source_id, "cards").series == first.series
    found = [one for one in lookup.find("cards", "LOB-005").candidates if one.maker == "Yu-Gi-Oh!"]
    assert [one.source_id for one in found] == [first.source_id]


def test_from_a_search_to_the_binder(client, people, cards):
    binder = _shelf(people["robin"], "card-games")
    client.force_login(people["robin"])
    find = reverse("item_find", args=[binder.pk])
    page = client.get(find, {"title": "lightning bolt", "maker": "magic"})
    assert ">Printings</button>" in page.text and 'name="number"' in page.text
    work = page.context["result"].candidates[0]
    page = client.get(find, {"editions": work.signed})
    assert "Printings of Lightning Bolt" in page.text and "Magic 2010 146" in page.text
    for one in page.context["result"].candidates:
        client.post(reverse("item_quick_add", args=[binder.pk]), {"candidate": one.signed})
    new, old = Item.objects.order_by("pk")
    assert new.work_key == old.work_key and not same(new, old)
    assert "release" not in new.data
    page = client.get(reverse("item", args=[old.pk])).text
    assert "<dt>Set</dt>" in page and "Limited Edition Alpha" in page
    assert client.get(reverse("collection", args=[binder.pk])).context["view"] == "album"


def test_a_foil_is_another_copy(people):
    binder = _shelf(people["robin"], "card-games")
    known = {"title": "Bolt", "maker": "Magic: The Gathering", "series": "Magic 2010", "series_number": "146"}
    plain = binder.items.create(**known, data={"finish": "Regular"})
    foil = binder.items.create(**known, data={"finish": "Foil"})
    assert not same(plain, foil)
    assert same(plain, binder.items.create(**known, data={"finish": "Regular"}))
    assert not same(plain, binder.items.create(**known | {"series_number": "1"}))


def test_a_card_from_a_list_takes_only_what_is_sure(people, cards):
    binder = _shelf(people["robin"], "card-games")
    known = binder.items.create(title="Charizard", maker="Pokémon", series="Base Set", series_number="4")
    fill(known)
    known.refresh_from_db()
    assert known.source_id == "base1-4" and known.data["finish"] == "Foil"
    vague = binder.items.create(title="Lightning Bolt", maker="Magic: The Gathering")
    fill(vague)
    vague.refresh_from_db()
    assert vague.data == {"kind": "Instant", "rules": BOLT["oracle_text"]} and not vague.series and not vague.cover


# ---- filled in by hand


@pytest.mark.parametrize("slug", ["sports-cards", "coins", "stamps", "art", "jewelry"])
def test_types_without_a_source_go_straight_to_the_form(client, people, slug):
    shelf = _shelf(people["sam"], slug)
    client.force_login(people["sam"])
    assert client.get(reverse("item_find", args=[shelf.pk])).url == reverse("item_new", args=[shelf.pk])
    assert client.get(reverse("item_new", args=[shelf.pk])).status_code == 200


def test_a_card_can_be_wished_for_and_coins_only_by_hand(client, people, cards):
    wishes = WishList.objects.create(owner=people["sam"], name="Birthday")
    client.force_login(people["sam"])
    page = client.get(reverse("wish_add", args=[wishes.pk]), {"type": "card-games", "q": "lightning bolt"})
    assert "Printings</button>" in page.content.decode()
    offered = {kind.slug for kind in page.context["kinds"]}
    assert {"lego", "card-games"} <= offered and not {"sports-cards", "coins", "stamps"} & offered
    picked = {"type": "card-games", "candidate": page.context["result"].candidates[0].signed}
    client.post(reverse("wish_add", args=[wishes.pk]), picked)
    assert [(one.title, one.type.slug) for one in wishes.wishes.all()] == [("Lightning Bolt", "card-games")]


def test_own_types_are_not_offered_what_only_built_in_ones_use(client, people):
    client.force_login(people["sam"])
    offered = [key for key, _ in client.get(reverse("type_new")).context["form"].fields["lookup"].choices]
    assert "lego" in offered and not {"coins", "stamps", "sportscards", "art", "jewelry"} & set(offered)


def test_columns_of_a_card_list():
    headings = ["Card Name", "Set Name", "Card Number", "Rarity", "Quantity"]
    found = ["title", "series", "series_number", "data.rarity", "copies"]
    assert guess(headings, "cards") == dict(zip(headings, found, strict=True))


def test_cards_come_in_sets_and_not_in_series(client, people):
    binder = _shelf(people["robin"], "card-games")
    binder.items.create(title="Charizard", maker="Pokémon", series="Base Set", series_number="4")
    client.force_login(people["robin"])
    page = client.get(reverse("collection", args=[binder.pk]), {"view": "list"})
    assert page.context["views"]["series"] == "Sets"
    assert "Set" in [column.label for column in page.context["columns"]]


# ---- what cards are worth


def _card(source, source_id, **more):
    data = more.pop("data", {}) | {key: more.pop(key) for key in ("finish", "edition", "grade") if key in more}
    return Thing("A card", "cards", source, source_id, data=data, **more)


def test_magic_prices(cards):
    prices = {"usd": "1.50", "usd_foil": "9.75", "usd_etched": None, "eur": "1.20", "eur_foil": None}
    cards.answers["scryfall.com/cards/aaaa-2"] = BOLT_2010 | {"prices": prices}
    ask = Scryfall().worth
    foil = ask(_card("scryfall", "aaaa-2", finish="Foil"), "USD")
    assert (foil.amount, foil.currency, foil.about) == (Decimal("9.75"), "USD", "Foil")
    assert foil.url == "https://scryfall.com/card/lea/161"
    plain = ask(_card("scryfall", "aaaa-2"), "EUR")
    assert (plain.amount, plain.currency, plain.about) == (Decimal("1.20"), "EUR", "Regular")
    # A foil that only has a price in dollars, and one that has none at all.
    assert ask(_card("scryfall", "aaaa-2", finish="Foil"), "EUR").currency == "USD"
    assert ask(_card("scryfall", "aaaa-2", finish="Etched foil"), "USD") is None
    # Nobody said which printing it is, or another service found it.
    assert ask(_card("scryfall", "oracle:orac-1"), "USD") is None and ask(_card("tcgdex", "aaaa-2"), "USD") is None


def test_pokemon_prices(cards):
    pricing = {
        "tcgplayer": {"holofoil": {"marketPrice": 410.5}, "1st-edition-holofoil": {"marketPrice": 6100}},
        "cardmarket": {"unit": "EUR", "trend": 350.25, "trend-holo": 0},
    }
    cards.answers["tcgdex.net/v2/en/cards/base1-4"] = CHARIZARD | {"pricing": pricing}
    ask = TcgDex().worth
    found = ask(_card("tcgdex", "base1-4"), "USD")
    assert (found.amount, found.currency, found.about) == (Decimal("410.5"), "USD", "Foil")
    assert ask(_card("tcgdex", "base1-4", finish="Foil"), "EUR").amount == Decimal("350.25")
    first = ask(_card("tcgdex", "base1-4", finish="Foil", edition="1st Edition"), "EUR")
    assert (first.amount, first.currency, first.about) == (6100, "USD", "Foil, 1st edition")
    assert ask(_card("tcgdex", "base1-4", finish="Regular", edition="1st Edition"), "USD") is None
    assert ask(_card("tcgdex", "base1-4", finish="Reverse holo"), "USD") is None


def test_pokemon_prices_of_a_card_with_several_finishes(cards):
    cardmarket = {"trend": 0.1, "trend-holo": 0.8}
    card = CHARIZARD | {"pricing": {"tcgplayer": None, "cardmarket": cardmarket}}
    ask, address = TcgDex().worth, "tcgdex.net/v2/en/cards/base1-"
    cards.answers[address + "5"] = card | {"variants": {"normal": True, "holo": False, "reverse": True}}
    cards.answers[address + "6"] = card | {"variants": {"normal": True, "holo": True, "reverse": True}}
    cards.answers[address + "7"] = card | {"pricing": None}
    assert ask(_card("tcgdex", "base1-5"), "EUR").amount == Decimal("0.1")
    assert ask(_card("tcgdex", "base1-5", finish="Reverse holo"), "EUR").amount == Decimal("0.8")
    assert ask(_card("tcgdex", "base1-6", finish="Reverse holo"), "EUR") is None  # or the foil
    assert ask(_card("tcgdex", "base1-7"), "EUR") is None


def test_yugioh_prices(cards):
    card = MAGICIAN["data"][0]
    sets = [one | {"set_price": price} for one, price in zip(card["card_sets"], ("1,045.20", "0"), strict=True)]
    cards.answers["ygoprodeck.com/api/v7/cardinfo"] = {"data": [card | {"card_sets": sets}]}
    ask = YgoProDeck().worth
    found = ask(_card("ygoprodeck", "46986414|LOB-005|Ultra Rare"), "EUR")
    assert (found.amount, found.currency) == (Decimal("1045.20"), "USD") and found.url.startswith("https://")
    assert not ask(_card("ygoprodeck", "46986414|SDY-006|Ultra Rare"), "EUR").amount  # which counts as no price
    assert ask(_card("ygoprodeck", "46986414|LOB-005|Common"), "EUR") is None
    assert ask(_card("ygoprodeck", "46986414"), "EUR") is None


@pytest.mark.parametrize(
    "more", [{"grade": "PSA 6"}, {"condition": "damaged"}, {"condition": "worn"}, {"data": {"language": "Japanese"}}]
)
def test_a_card_that_is_unlike_most_gets_no_price(cards, more):
    cards.answers["scryfall.com/cards/aaaa-2"] = BOLT_2010 | {"prices": {"usd": "1.50"}}
    assert Scryfall().worth(_card("scryfall", "aaaa-2"), "USD")
    assert Scryfall().worth(_card("scryfall", "aaaa-2", **more), "USD") is None


def _posted(monkeypatch, answer):
    """What a service answers to a question it is sent, and what it was sent."""
    sent = []

    def ask(name, url, headers, last, body=None):
        sent.append(json.loads(body)["identifiers"])
        if isinstance(answer, Exception):
            raise answer
        return json.dumps(answer).encode()

    monkeypatch.setattr("hoardstuff.lookup.http._ask", ask)
    return sent


def test_the_job_prices_cards_for_everyone_who_may_know(cards, people, monkeypatch):
    _posted(monkeypatch, {"data": [BOLT_2010 | {"id": "aaaa-2", "prices": {"usd": "1.50"}}]})
    shelf = _shelf(people["robin"], "card-games")
    bolt = Item.objects.create(collection=shelf, title="Lightning Bolt", source="scryfall", source_id="aaaa-2")
    by_hand = Item.objects.create(collection=shelf, title="Mickey Mouse", maker="Lorcana")
    values.refresh_prices()
    bolt.refresh_from_db()
    assert (bolt.market_price.amount, bolt.market_price.holder) == (Decimal("1.50"), None)
    assert not MarketPrice.objects.filter(item=by_hand).exists()  # nobody could know


def test_many_magic_cards_take_one_request(cards, people, monkeypatch):
    shelf = _shelf(people["robin"], "card-games")
    made = [
        Item.objects.create(collection=shelf, title="Bolt", source="scryfall", source_id=source_id, **more)
        for source_id, more in (
            ("aaaa-1", {}), ("aaaa-2", {}), ("aaaa-2", {"data": {"finish": "Foil"}}), ("aaaa-2", {"condition": "worn"}),
            ("gone", {}),
        )
    ]  # fmt: skip
    sent = _posted(monkeypatch, {"data": [
        BOLT_2010 | {"id": "aaaa-2", "prices": {"usd": "1.50", "usd_foil": "9.75"}},
        BOLT_2010 | {"id": "aaaa-1", "prices": {"usd": "400"}},
    ]})  # fmt: skip
    values.refresh_prices()
    assert sent == [[{"id": "aaaa-1"}, {"id": "aaaa-2"}, {"id": "gone"}]]
    assert [MarketPrice.objects.get(item=one).amount for one in made] == [
        400,
        Decimal("1.50"),
        Decimal("9.75"),
        None,
        None,
    ]
    values.refresh_prices()
    assert len(sent) == 1
    # They have new ones every day, and an answer isn't kept for the next.
    long_ago = timezone.now() - timedelta(hours=25)
    Item.objects.update(changed_at=long_ago - timedelta(days=1))
    MarketPrice.objects.update(asked_at=long_ago)
    values.refresh_prices()
    assert len(sent) == 2


def test_a_request_about_many_that_fails(cards, people, monkeypatch):
    shelf = _shelf(people["robin"], "card-games")
    monkeypatch.setattr(Scryfall, "prices_together", 2)
    for n in range(5):
        Item.objects.create(collection=shelf, title="Bolt", source="scryfall", source_id=f"aaaa-{n}")
    sent = _posted(monkeypatch, SourceError("Too many.", 429))
    values.refresh_prices()
    values.refresh_prices()
    assert len(sent) == 1 and MarketPrice.objects.filter(amount=None).count() == 2  # it is left alone


def test_many_yugioh_cards_take_one_request(cards):
    card = MAGICIAN["data"][0]
    sets = [one | {"set_price": price} for one, price in zip(card["card_sets"], ("1,045.20", "3"), strict=True)]
    cards.answers["ygoprodeck.com/api/v7/cardinfo"] = {"data": [card | {"card_sets": sets}]}
    asked = ("46986414|LOB-005|Ultra Rare", "46986414|SDY-006|Ultra Rare", "46986414", "1|LOB-001|Common")
    found = YgoProDeck().worths([_card("ygoprodeck", one) for one in asked], "USD")
    assert [one and one.amount for one in found] == [Decimal("1045.20"), 3, None, None]
    assert len(cards.asked) == 1 and "id=46986414%2C1" in cards.asked[0][0]


def test_a_card_has_its_price_right_after_it_was_added(client, cards, people):
    cards.answers["scryfall.com/cards/aaaa-2"] = BOLT_2010 | {"prices": {"usd": "1.50"}}
    shelf = _shelf(people["robin"], "card-games")
    client.force_login(people["robin"])
    found = Scryfall._card(BOLT_2010 | {"id": "aaaa-2"}, printing=True)
    client.post(reverse("item_quick_add", args=[shelf.pk]), {"candidate": found.signed})
    bolt = shelf.items.get()
    assert bolt.market_price.amount == Decimal("1.50") and "$1.50" in client.get(reverse("item", args=[bolt.pk])).text
