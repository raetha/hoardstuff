"""How collections of different things are shown: views, sections, and what stands for a thing."""

import re

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.urls import reverse
from django.utils import timezone

from hoardstuff import kept
from hoardstuff.inventory import looks, machines
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.lists import keeping
from hoardstuff.lists.models import ThingList
from hoardstuff.lookup import platforms


@pytest.fixture
def make(people):
    def collection(slug, *things, **more):
        kind = CollectionType.objects.get(slug=slug)
        shelf = Collection.objects.create(owner=people["robin"], name=f"Robin's {slug}", type=kind, **more)
        for thing in things:
            Item.objects.create(collection=shelf, **thing)
        return shelf

    return collection


def _at(thing) -> str:
    return reverse("item" if isinstance(thing, Item) else "collection", args=[thing.pk])


CARDS = [
    {"title": "Pikachu", "maker": "Pokémon", "series": "Jungle", "series_number": "60", "copies": 3},
    {"title": "Charizard", "maker": "Pokémon", "series": "Base Set", "series_number": "4"},
    {"title": "Lightning Bolt", "maker": "Magic: The Gathering", "series": "Alpha", "series_number": "161"},
    {"title": "A card without a game"},
]


def _titles(page) -> list[str]:
    return [item.title for item in page.context["page"]]


# ---- which view


@pytest.mark.parametrize(
    ("slug", "view"),
    [
        ("books", "shelf"), ("board-games", "shelf"), ("dvds", "covers"), ("music", "covers"),
        ("video-games", "covers"), ("comics", "covers"), ("lego", "covers"), ("card-games", "album"),
        ("sports-cards", "album"), ("coins", "album"), ("stamps", "album"),
        ("art", "covers"), ("jewelry", "covers"), ("furniture", "covers"),
    ],
)  # fmt: skip
def test_a_collection_opens_as_suits_its_type(robin, make, slug, view):
    shelf = make(slug, {"title": "One"})
    page = robin.get(_at(shelf))
    assert page.context["view"] == view
    # Only what has a spine can stand on a shelf, and only what is flat goes in an album.
    spine = view != "album" and slug not in ("art", "jewelry", "furniture")
    assert ("shelf" in page.context["views"], "album" in page.context["views"]) == (spine, not spine)


def test_every_built_in_type_has_a_case_above(db):
    assert CollectionType.objects.filter(builtin=True).count() == 14


def test_an_own_type_opens_as_suits_its_shape(people):
    for shape in CollectionType.Shape.values:
        kind = CollectionType(name=shape, shape=shape)
        assert kind.usual_view == ("album" if shape in ("card", "coin", "stamp", "object") else "shelf")
        assert CollectionType(name=shape, shape=shape, view="list").usual_view == "list"


def test_the_owner_chooses_how_a_collection_opens(robin, make):
    shelf = make("coins", {"title": "Penny", "maker": "Canada"}, {"title": "Franc", "maker": "France"})
    settings = f"{_at(shelf)}settings/"
    page = robin.get(settings).content.decode()
    assert "As usual for this type: Tray" in page and "As usual for this type: Country" in page
    form = {"name": shelf.name, "wall": shelf.wall, "view": "shelf", "sections": "data.kind"}
    assert robin.post(settings, form).status_code == 302
    shelf.refresh_from_db()
    assert (shelf.view, shelf.sections) == ("shelf", "data.kind")
    opened = robin.get(_at(shelf))
    assert opened.context["view"] == "shelf" and "shelf" in opened.context["views"]
    assert robin.post(settings, form | {"sections": "data.nothing-like-it"}).status_code == 200


def test_the_view_someone_picked_is_kept_for_that_collection_only(robin, make):
    cards, films = make("card-games", {"title": "Pikachu"}), make("dvds", {"title": "Alien"})
    robin.get(f"{_at(cards)}?view=list")
    assert robin.get(_at(cards)).context["view"] == "list"
    assert robin.get(_at(films)).context["view"] == "covers"


def test_a_binder_counts_copies_but_not_in_public(robin, make, client):
    shelf = make("card-games", *CARDS[:2], public_token="look")
    assert "×3" in robin.get(_at(shelf) + "?view=album").content.decode()
    client.logout()
    page = client.get("/shared/look/?view=album")
    assert page.status_code == 200 and "Pikachu" in page.content.decode() and "×3" not in page.content.decode()


def test_a_binder_asks_the_same_however_many_cards_there_are(robin, make, asks):
    shelf = make("card-games", *CARDS)
    pages = [_at(shelf), *(f"{_at(shelf)}?{more}" for more in ("part=_all", "view=series"))]
    asks(robin, *pages)  # which remembers the last view
    few = asks(robin, *pages)
    for number in range(40):
        Item.objects.create(collection=shelf, title=f"Card {number}", maker=f"Game {number % 4}", series="Jungle")
    assert asks(robin, *pages) == few


# ---- the level in between


def test_cards_open_with_a_choice_of_game(robin, make):
    shelf = make("card-games", *CARDS)
    page = robin.get(_at(shelf))
    assert [(one.name, one.total) for one in page.context["landing"]] == [
        ("Magic: The Gathering", 1), ("Pokémon", 2), ("Not said", 1),
    ]  # fmt: skip
    for one in page.context["landing"]:
        inside = robin.get(_at(shelf) + one.href)
        assert len(_titles(inside)) == one.total and not inside.context["landing"]
    together = robin.get(_at(shelf) + "?part=_all")
    assert len(_titles(together)) == 4 and not together.context["landing"]


def test_the_choice_of_sets_stays_whatever_else_is_picked(robin, make):
    more = {"Snorlax": ("Jungle", "Red"), "Mew": ("Base Set", "Blue")}
    more = [{"title": one, "maker": "Pokémon", "series": of, "data": {"colors": [c]}} for one, (of, c) in more.items()]
    shelf = make("card-games", *CARDS, *more)
    every = [name for _key, name in robin.get(_at(shelf) + "?part=_all").context["sets_in"]]
    assert "Jungle" in every and len(every) > 1
    # What is left is of one set, and later the game has only one.
    picked = robin.get(_at(shelf) + "?part=_all&data.colors=red")
    assert _titles(picked) == ["Snorlax"] and [name for _key, name in picked.context["sets_in"]] == every
    game = next(one.key for one in picked.context["sections"] if one.name == "Magic: The Gathering")
    assert 'id="series"' in robin.get(f"{_at(shelf)}?part={game}").content.decode()


def test_a_search_goes_through_everything(robin, make):
    shelf = make("card-games", *CARDS)
    page = robin.get(_at(shelf) + "?q=pikachu")
    assert _titles(page) == ["Pikachu"] and not page.context["landing"]


def test_one_game_needs_no_choice(robin, make):
    shelf = make("card-games", *CARDS[:2])
    page = robin.get(_at(shelf))
    assert not page.context["landing"] and len(_titles(page)) == 2


def test_nothing_as_a_choice_leaves_the_level_out(robin, make):
    shelf = make("card-games", *CARDS, sections="-")
    page = robin.get(_at(shelf))
    assert not page.context["landing"] and len(_titles(page)) == 4


def test_a_game_written_in_two_ways_is_one(robin, make):
    shelf = make(
        "card-games",
        {"title": "A", "maker": "Pokémon"},
        {"title": "B", "maker": "pokemon"},
        {"title": "C", "maker": "X"},
    )
    assert [one.total for one in robin.get(_at(shelf)).context["landing"]] == [2, 1]


def test_a_private_field_never_divides_a_collection(robin, make, client):
    kind = CollectionType.objects.create(
        name="Pens", slug="pens", noun="pen", shape="object",
        fields=[
            {"key": "my-ink", "label": "Ink", "kind": "text"},
            {"key": "my-worth", "label": "Insured for", "kind": "text", "private": True},
        ],
    )  # fmt: skip
    things = [{"title": "One", "data": {"my-worth": "Secret"}}, {"title": "Two", "data": {"my-worth": "Other"}}]
    shelf = make(kind.slug, *things, public_token="look", sections="data.my-worth")
    page = robin.get(f"{_at(shelf)}settings/").content.decode()
    assert "data.my-ink" in page and "data.my-worth" not in page
    client.logout()
    seen = client.get("/shared/look/")
    assert not seen.context["landing"] and "Secret" not in seen.content.decode()


def test_a_public_page_has_the_choice_too(client, make):
    make("card-games", *CARDS, public_token="look")
    page = client.get("/shared/look/")
    assert len(page.context["landing"]) == 3
    assert _titles(client.get("/shared/look/" + page.context["landing"][0].href)) == ["Lightning Bolt"]


def test_what_is_in_the_bin_is_in_no_section(robin, make):
    shelf = make("card-games", *CARDS)
    shelf.items.filter(maker="Magic: The Gathering").update(binned_at=timezone.now())
    kept.clear()
    assert len(robin.get(_at(shelf)).context["landing"]) == 2


# ---- sets


def test_cards_stand_by_set_and_number(robin, make):
    shelf = make("card-games", *CARDS)
    page = robin.get(_at(shelf) + "?part=_all")
    assert page.context["sort"] == "series"
    assert _titles(page) == ["Lightning Bolt", "Charizard", "Pikachu", "A card without a game"]
    assert _titles(robin.get(_at(shelf) + "?series=jungle")) == ["Pikachu"]


def test_a_large_set_shows_its_first_cards_and_leaves_room_for_the_others(robin, make):
    shelf = make("card-games")
    for name in ("Alpha", "Beta"):
        for number in range(1, 131):
            Item.objects.create(
                collection=shelf, title=f"{name} {number}", maker="Magic", series=name, series_number=str(number)
            )
    page = robin.get(_at(shelf) + "?view=series")
    assert [(one["name"], one["total"], len(one["row"])) for one in page.context["sets"]] == [
        ("Alpha", 130, 24), ("Beta", 130, 24),
    ]  # fmt: skip
    assert "Alpha 1" == page.context["sets"][0]["row"][0].title


# ---- one thing


def _spine(shelf, ratio, **data):
    default_storage.save("covers/spine.jpg", ContentFile(b"x"))
    item = Item(collection=shelf, title="Game", data=data, spine="spine.jpg", spine_ratio=ratio)
    return looks.of(item)


def test_cases_keep_their_size_whatever_a_photo_says(make):
    games = make("video-games")
    usual = looks.of(Item(collection=games, title="Game", data={"platform": "Nintendo Switch"}))
    taken = _spine(games, usual.width / usual.height * 1.3, platform="Nintendo Switch")
    assert (taken.height, taken.width) == (usual.height, usual.width) and taken.real
    assert _spine(games, 0.4, platform="Nintendo Switch").width > usual.width  # a steel box, or a set
    books = make("books")
    assert _spine(books, 0.3).width != _spine(books, 0.2).width


def test_every_platform_has_a_mark():
    unmarked = [name for name in platforms.NAMES if not machines.of(name)]
    assert unmarked == ["Other"]
    for name in platforms.NAMES[:-1]:
        machine = machines.of(name)
        assert re.fullmatch(r"[\w\s.,+-]+", str(machines.drawn(machine)).split(' d="')[1].split('"')[0])
        assert len(machine.short) < 10


def test_a_games_platform_shows_wherever_the_game_does(robin, make):
    shelf = make(
        "video-games",
        {"title": "Hades", "data": {"platform": "Windows", "format": "Digital", "shop": "Steam"}},
        {"title": "Zelda", "data": {"platform": "Nintendo Switch", "format": "Digital", "shop": "Nintendo eShop"}},
    )
    hades = shelf.items.get(title="Hades")
    for address in (
        *(f"{_at(shelf)}?view={view}" for view in ("shelf", "covers")), "/search/?q=hades",
    ):  # fmt: skip
        page = robin.get(address).content.decode()
        assert 'class="machine"' in page and "Steam" in page, address
    page = robin.get(_at(hades)).content.decode()
    assert 'class="machine"' in page and "Steam" in page
    assert "Switch" in robin.get(_at(shelf)).content.decode()


def test_a_card_shows_its_other_side(robin, make, people, client):
    shelf = make(
        "card-games", {"title": "Pikachu", "cover": "front.jpg", "data": {"rarity": "Rare"}}, public_token="look"
    )
    card = shelf.items.get()
    for name in ("front.jpg", "back.jpg"):
        card.pictures.create(name=name, width=500, height=700, color="#112233")
    page = robin.get(_at(card))
    assert page.context["other_side"].name == "back.jpg"
    assert "Its spine on the shelf" not in page.content.decode()
    assert [cell.text for cell in page.context["glance"]] == ["Rare"]
    client.logout()
    assert "back" not in client.get(f"/shared/look/{card.pk}/").content.decode()


def test_flat_things_show_their_front_beside_spines(robin, make):
    make("coins", {"title": "Penny"}, {"title": "Pound note", "data": {"kind": "Banknote"}})
    page = robin.get("/").content.decode()
    assert 'class="front coin"' in page and 'class="front note"' in page and 'class="spine' not in page


def test_a_thing_stands_on_every_shelf_as_its_collection_opens(robin, people, make):
    """LEGO sets are known by their picture, books by their spine, also side by side."""
    sets = make("lego", *({"title": f"X-Wing {n}", "series": "Star Wars", "maker": "LEGO"} for n in (1, 2)))
    books = make("books", {"title": "The Hobbit"})
    favorites = ThingList.objects.create(owner=people["robin"], name="Favorites")
    for item in Item.objects.all():
        keeping.put(favorites, [item.pk])
    here, thing = reverse("list", args=[favorites.pk]), sets.items.first()
    mixed = [("/", "Added lately"), (reverse("lists"), "Favorites"), (f"{here}?view=shelf", 'class="shelf"')]
    for page, start in mixed:
        text = robin.get(page).text.partition(start)[2].partition("</ul>")[0]
        assert text.count('class="front box"') == 2, page
        assert text.count('class="spine book') == 1, page
    for page in (_at(thing), f"{_at(sets)}?view=series", f"{reverse('series', args=[sets.pk])}?series=star%20wars"):
        text = robin.get(page).text
        assert 'class="front box"' in text and 'class="spine' not in text, page
    assert 'class="spine box' in robin.get(f"{_at(sets)}?view=shelf").text
    sets.view, books.view = "shelf", "covers"  # what their owner says counts
    sets.save()
    books.save()
    text = robin.get("/").text
    assert text.count('class="spine box') == 4 and text.count('class="front book"') == 2


def test_gaps_in_a_series_look_like_what_is_beside_them(robin, make):
    films = [{"title": f"Part {n}", "series": "The Parts", "series_number": str(n)} for n in (1, 3)]
    shelf = make("dvds", *films)
    page = f"{reverse('series', args=[shelf.pk])}?series=parts"
    assert 'class="front gap' in robin.get(page).text
    shelf.view = "shelf"
    shelf.save()
    text = robin.get(page).text
    assert 'class="spine gap' in text and 'class="front' not in text
