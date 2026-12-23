"""The answers here follow each source's documentation, cut down to what is read from them."""

import gzip

import pytest
from django.urls import reverse

from hoardstuff import lookup, siteconfig
from hoardstuff.importing.filling import fill
from hoardstuff.importing.spreadsheet import guess
from hoardstuff.inventory.copies import same
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.lookup import Words, set_number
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
    assert client.get(reverse("collection", args=[binder.pk])).context["view"] == "covers"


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


@pytest.mark.parametrize("slug", ["sports-cards", "coins", "stamps"])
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
    assert "lego" in offered and not {"coins", "stamps", "sportscards"} & set(offered)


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
