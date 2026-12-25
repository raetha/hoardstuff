"""What goes with something else: a game's expansions, and whatever people say goes with a thing of their own types."""

import json
from functools import partial
from xml.etree import ElementTree

import pytest
from django.urls import reverse
from django.utils import timezone

from hoardstuff import lookup
from hoardstuff.inventory import additions, copies, details, picking, removing, sections, several
from hoardstuff.inventory.finding import Found
from hoardstuff.inventory.models import Action, Addition, AdditionList, Collection, CollectionType, Item
from hoardstuff.lending.models import Loan
from hoardstuff.lookup import Candidate, Member, WholeSeries
from hoardstuff.lookup.http import SourceError

pytestmark = pytest.mark.django_db
EXPANSION = {"format": "Expansion"}


@pytest.fixture
def games(people):
    return Collection.objects.create(
        owner=people["robin"], name="Games", type=CollectionType.objects.get(slug="board-games")
    )


@pytest.fixture
def catan(games):
    return games.items.create(title="Catan", year=1995, source="boardgamegeek", source_id="13")


@pytest.fixture
def robin(client, people):
    client.force_login(people["robin"])
    return client


def added(shelf, title, **more):
    return shelf.items.create(title=title, **{"data": dict(EXPANSION), **more})


def bases(item) -> list[str]:
    return [row.base.title for row in item.belongs_with.filter(apart=False, base__isnull=False).select_related("base")]


def opened(person, item) -> Item:
    item = Item.objects.get(pk=item.pk)
    item.collection = Collection.objects.with_people().get(pk=item.collection_id)
    return item


def on_shelf(client, shelf, **asked) -> list[str]:
    page = client.get(reverse("collection", args=[shelf.pk]), {"view": "covers", **asked})
    return [item.title for item in page.context["page"]]


# ---- finding out what belongs with what


@pytest.mark.parametrize("title", ["Catan: Seafarers", "Catan – Seafarers", "Catan (5-6 Player Extension)"])
def test_an_expansion_goes_with_the_game_it_is_named_after(games, catan, title):
    assert bases(added(games, title)) == ["Catan"]


def test_the_longest_name_wins(games, catan):
    games.items.create(title="Catan: Starfarers")
    assert bases(added(games, "Catan: Starfarers: 5-6 Players")) == ["Catan: Starfarers"]


def test_a_game_of_its_own_stays_on_its_own(games, catan):
    assert not bases(games.items.create(title="Catan: Dice Game", data={"format": "Base game"}))
    assert not bases(added(games, "Catania: Etna"))


def test_a_game_that_comes_later_takes_its_expansions_in(games):
    named, told = added(games, "Root: The Exiles"), added(games, "Marauders", source="boardgamegeek", source_id="9")
    additions.settle(told, [{"title": "Root", "source_id": "237182"}])
    assert not bases(named) and not bases(told)
    games.items.create(title="Root", source="boardgamegeek", source_id="237182")
    assert bases(named) == bases(told) == ["Root"]


def test_another_game_of_that_name_isnt_it(games):
    told = added(games, "Marauders", source="boardgamegeek", source_id="9")
    additions.settle(told, [{"title": "Root", "source_id": "237182"}])
    games.items.create(title="Root", source="boardgamegeek", source_id="5")
    assert not bases(told)


def test_what_a_source_says_is_kept_when_it_is_added(games, catan):
    item = Item(collection=games)
    found = Candidate(
        "Seafarers", "boardgamegeek", source_id="325", data=dict(EXPANSION),
        extends=[{"title": "Catan", "source_id": "13"}, {"title": "Catan Junior", "source_id": "27"}],
    )  # fmt: skip
    details.take(item, found)
    item.save()
    assert bases(item) == ["Catan"]
    assert set(item.belongs_with.values_list("title", flat=True)) == {"Catan", "Catan Junior"}


def test_an_add_on_for_another_console_doesnt_fit(people):
    shelf = Collection.objects.create(
        owner=people["robin"], name="Consoles", type=CollectionType.objects.get(slug="video-games")
    )
    told = [{"title": "The Witcher 3", "source_id": "1942"}]
    on = {name: shelf.items.create(title="The Witcher 3", data={"platform": name}, source="igdb",
                                   source_id=f"1942@{name}") for name in ("PC", "PlayStation 4")}  # fmt: skip
    extra = shelf.items.create(
        title="Blood and Wine", data={"platform": "PlayStation 4"}, source="igdb", source_id="13"
    )
    additions.settle(extra, told)
    assert extra.belongs_with.get().base == on["PlayStation 4"]


def test_someone_elses_game_isnt_guessed(games, catan, people):
    games.memberships.create(user=people["sam"], role="member")
    other = Collection.objects.create(owner=people["sam"], name="Sam's", type=games.type)
    assert not bases(added(other, "Catan: Seafarers"))


def test_a_type_without_additions_has_none(shelf):
    shelf.items.create(title="Dune")
    assert not shelf.items.create(title="Dune: Part two", data=dict(EXPANSION)).belongs_with.exists()


def test_nothing_goes_with_itself_or_in_a_circle(games, catan):
    one, two = added(games, "One"), added(games, "Two")
    assert additions.join(one, two) and additions.join(two, catan)
    assert not additions.join(catan, one) and not additions.join(one, one)


def test_apart_stays_apart(games, catan):
    item = added(games, "Catan: Seafarers")
    additions.part(item, catan)
    additions.settle(item, [{"title": "Catan", "source_id": "13"}])
    Item.objects.get(pk=item.pk).save()
    assert not bases(item)


# ---- on the shelf


def test_the_shelf_shows_the_game_with_how_many_go_with_it(robin, games, catan):
    added(games, "Catan: Seafarers")
    added(games, "Root: The Exiles")  # its game isn't here
    assert on_shelf(robin, games) == ["Catan", "Root: The Exiles"]
    page = robin.get(reverse("collection", args=[games.pk]), {"view": "covers"})
    assert "Expansions: 1" in page.text and "and 1 more that goes with one of them" in page.text
    assert on_shelf(robin, games, q="seafarers") == ["Catan: Seafarers"]
    removing.put_in_bin(catan, by=None)
    assert on_shelf(robin, games) == ["Catan: Seafarers", "Root: The Exiles"]


def test_a_shelf_asks_no_more_with_many(robin, asks, games, catan):
    count = partial(asks, robin, f"{reverse('collection', args=[games.pk])}?view=covers")
    added(games, "Catan: Seafarers")
    count()
    one = count()
    for number in range(20):
        games.items.create(title=f"Game {number}")
        added(games, f"Game {number}: More")
    assert count() == one


def test_sections_count_a_game_once(games, catan):
    Collection.objects.filter(pk=games.pk).update(sections="maker")
    Item.objects.filter(pk=catan.pk).update(maker="Klaus Teuber")
    added(games, "Catan: Seafarers", maker="Klaus Teuber")
    added(games, "Catan: By another", maker="Someone")
    shelf = Collection.objects.with_people().get(pk=games.pk)
    assert {one.name: one.total for one in sections.Sections(shelf)} == {"Klaus Teuber": 1, "Someone": 1}


def test_an_expansion_is_only_picked_when_nothing_else_is_left(people, games, catan):
    from django.http import QueryDict

    added(games, "Catan: Seafarers")
    added(games, "Root: The Exiles")

    def picks(query=""):
        found = Found(people["robin"], QueryDict(query))
        return [item.title for item in picking.to_pick_from(found.items, found.lent, people["robin"])]

    assert picks() == ["Catan"]
    assert picks("q=seafarers") == ["Catan: Seafarers"]


# ---- on its page


@pytest.fixture
def listed(catan):
    members = [
        {"title": "Catan: Seafarers", "source_id": "325", "date": "1997"},
        {"title": "Catan: Cities & Knights", "source_id": "926", "date": "1998"},
        {"title": "Catan: Traders", "source_id": "2807", "date": "2007"},
        {"title": "Catan: Promo hex", "source_id": "5", "beside": True},
        {"title": "Catan: Tomorrow", "source_id": "6", "date": "2999"},
    ]
    return AdditionList.objects.create(
        item=catan, source="boardgamegeek", source_url="https://boardgamegeek.com/boardgame/13", members=members,
        checked_at=timezone.now(),
    )  # fmt: skip


def shown(client, item):
    return client.get(reverse("item", args=[item.pk])).context["additions"]


def test_a_games_page_shows_what_is_here_and_what_is_missing(robin, games, catan, listed):
    item = added(games, "Catan: Seafarers", source="boardgamegeek", source_id="325")
    page = robin.get(reverse("item", args=[catan.pk]))
    found = page.context["additions"]
    assert [one.title for one in found.had] == ["Catan: Seafarers"]
    assert [spot.title for spot in found.missing] == ["Catan: Cities & Knights", "Catan: Traders"]
    assert [spot.title for spot in found.beside] == ["Catan: Promo hex"]
    assert [spot.title for spot in found.coming] == ["Catan: Tomorrow"]
    assert "title=Catan%3A+Traders" in page.text and "Wish for it: Catan: Traders" in page.text
    other = robin.get(reverse("item", args=[item.pk]))
    assert f'Goes with <a href="{reverse("item", args=[catan.pk])}">Catan</a>' in other.text


def test_leaving_one_out_and_not_wanting_to_know(robin, catan, listed):
    change = partial(robin.post, reverse("additions_change", args=[catan.pk]))
    key = Member(**listed.members[1]).key
    change({"leave": key})
    change({"leave": "nothing in there"})
    assert [spot.title for spot in shown(robin, catan).left] == ["Catan: Cities & Knights"]
    listed.refresh_from_db()
    assert listed.left_out == [key]
    change({"count": key})
    assert len(shown(robin, catan).missing) == 3
    change({"off": 1})
    assert not shown(robin, catan).spots
    change({"on": 1})
    assert shown(robin, catan).missing


def test_something_added_from_the_list_goes_with_its_game(robin, games, catan, listed):
    robin.post(reverse("item_new", args=[games.pk]), {"save": 1, "title": "Catan: Traders", "copies": 1})
    assert bases(games.items.get(title="Catan: Traders")) == ["Catan"]


def test_a_public_page_never_shows_what_is_missing(client, people, games, catan, listed):
    item = added(games, "Catan: Seafarers")
    secret = Collection.objects.create(owner=people["robin"], name="Secret", type=games.type)
    additions.join(added(secret, "Hidden one"), catan)
    additions.join(item, secret.items.create(title="Hidden game"))
    Collection.objects.filter(pk=games.pk).update(public_token="t" * 22)
    page = client.get(reverse("public_item", args=["t" * 22, catan.pk]))
    assert page.status_code == 200 and "Catan: Seafarers" in page.text
    assert not any(word in page.text for word in ("Traders", "Hidden", "Missing", "Choose which"))
    page = client.get(reverse("public_item", args=["t" * 22, item.pk]))
    assert "Goes with" in page.text and "Hidden" not in page.text


def test_a_viewer_isnt_told_of_a_game_they_cant_see(client, people, games, catan):
    item = added(games, "Seafarers")
    secret = Collection.objects.create(owner=people["robin"], name="Secret", type=games.type)
    additions.join(item, secret.items.create(title="Hidden game"))
    Addition.objects.create(item=item, title="Absent game")
    games.memberships.create(user=people["sam"], role="viewer")
    client.force_login(people["sam"])
    page = client.get(reverse("item", args=[item.pk]))
    assert page.status_code == 200 and "Hidden" not in page.text and "Absent" not in page.text
    for name in ("item_additions", "item_goes_with"):
        assert client.get(reverse(name, args=[item.pk])).status_code == 403
    assert client.post(reverse("additions_change", args=[catan.pk]), {"off": 1}).status_code == 403
    client.force_login(people["robin"])
    page = client.get(reverse("item", args=[item.pk]))
    assert "Hidden game" in page.text and "Absent game, which isn't here" in page.text.replace("&#x27;", "'")


# ---- saying what goes with what


def test_ticking_what_goes_with_a_game(robin, games, catan):
    one, two = added(games, "One"), added(games, "Two")
    page = reverse("item_additions", args=[catan.pk])
    assert {found.title for found in robin.get(page).context["found"]} == {"One", "Two"}
    robin.post(page, {"item": [one.pk, two.pk]})
    assert bases(one) == bases(two) == ["Catan"]
    robin.post(page, {"out": one.pk})
    assert not bases(one) and bases(two)
    robin.post(page, {"item": one.pk})  # and back
    assert bases(one) == ["Catan"]


def test_ticking_what_an_expansion_goes_with(robin, games, catan):
    one = added(games, "One")
    junior = games.items.create(title="Catan Junior")
    page = reverse("item_goes_with", args=[one.pk])
    robin.post(page, {"item": [catan.pk, junior.pk]})
    assert bases(one) == ["Catan", "Catan Junior"]
    assert robin.get(page).status_code == 200


def test_nobody_puts_someone_elses_things_together(client, people, games, catan):
    mine = added(games, "Robin's own")
    games.memberships.create(user=people["sam"], role="member")
    theirs = games.items.create(title="Sam's game", owner=people["sam"])
    client.force_login(people["sam"])
    client.post(reverse("item_additions", args=[theirs.pk]), {"item": [mine.pk]})
    assert not bases(mine)
    client.post(reverse("item_goes_with", args=[theirs.pk]), {"item": [catan.pk]})
    assert bases(theirs) == ["Catan"]


def test_a_type_of_your_own_can_have_them(robin, people):
    asked = {
        "name": "Cameras", "noun": "camera", "shape": "box", "lookup": "none", "additions": "Lenses",
        "row-TOTAL_FORMS": 0,
    }  # fmt: skip
    robin.post(reverse("type_new"), asked)
    kind = CollectionType.objects.get(name="Cameras")
    assert kind.additions == "Lenses"
    shelf = Collection.objects.create(owner=people["robin"], name="Cameras", type=kind)
    camera, lens = shelf.items.create(title="Nikon F3"), shelf.items.create(title="50 mm")
    robin.post(reverse("item_additions", args=[camera.pk]), {"item": lens.pk})
    page = robin.get(reverse("item", args=[camera.pk]))
    assert "Lenses</h2>" in page.text and "50 mm" in page.text and "Look up what is missing" not in page.text
    assert on_shelf(robin, shelf) == ["Nikon F3"]


# ---- what happens to them


def test_moving_a_game_takes_them_along_unless_told_not_to(robin, people, games, catan):
    item = added(games, "Catan: Seafarers")
    other = Collection.objects.create(owner=people["robin"], name="Attic", type=games.type)
    robin.post(reverse("item_move", args=[catan.pk]), {"to": other.pk})
    item.refresh_from_db()
    assert item.collection_id == games.pk and bases(item) == ["Catan"]
    robin.post(reverse("item_move", args=[catan.pk]), {"to": games.pk})
    robin.post(reverse("item_move", args=[catan.pk]), {"to": other.pk, "along": "on"})
    item.refresh_from_db()
    assert item.collection_id == other.pk


def test_moving_several_leaves_what_another_game_needs(people, games, catan):
    junior = games.items.create(title="Catan Junior")
    both, one = added(games, "Catan: Both"), added(games, "Catan: One")
    additions.join(both, junior)
    other = Collection.objects.create(owner=people["robin"], name="Attic", type=games.type)
    _target, outcome = several.move(people["robin"], [catan.pk], str(other.pk))
    assert outcome.changed == 2
    assert set(other.items.all()) == {catan, one} and both in games.items.all()
    several.move(people["robin"], [junior.pk], str(other.pk))
    assert both in other.items.all()


def test_removing_a_game_keeps_them_unless_asked(robin, games, catan):
    item = added(games, "Catan: Seafarers")
    asked = {"why": "sold", "to": "Eve"}
    robin.post(reverse("item_remove", args=[catan.pk]), asked)
    assert item in games.items.all() and catan not in games.items.all()
    robin.post(reverse("item_put_back", args=[catan.pk]))
    robin.post(reverse("item_remove", args=[catan.pk]), {**asked, "along": "on"})
    item = Item.everything.get(pk=item.pk)
    assert (item.gone, item.gone_to) == ("sold", "Eve")


def test_deleting_a_game_for_good_leaves_its_name(games, catan):
    item = added(games, "Catan: Seafarers")
    catan.delete()
    assert item.belongs_with.get().base is None
    games.items.create(title="Catan")
    assert bases(item) == ["Catan"]


def test_lending_a_game_with_some_of_them(robin, games, catan):
    one, two = added(games, "Catan: One"), added(games, "Catan: Two")
    page = reverse("item_lend", args=[catan.pk])
    assert "Lend these with it" in robin.get(page).text
    robin.post(page, {"name": "Eve", "lent_on": "2026-01-02", "along": [one.pk]})
    assert set(Loan.objects.values_list("item", "name")) == {(catan.pk, "Eve"), (one.pk, "Eve")}
    assert not Loan.objects.filter(item=two).exists()


def test_what_isnt_a_games_own_cant_be_lent_with_it(robin, games, catan, shelf):
    added(games, "Catan: One")
    stranger = shelf.items.create(title="A book")
    asked = {"name": "Eve", "lent_on": "2026-01-02", "along": [stranger.pk]}
    robin.post(reverse("item_lend", args=[catan.pk]), asked)
    assert not Loan.objects.exists()


def test_copies_keep_what_goes_with_them(people, games, catan):
    item = added(games, "Catan: One", copies=2)
    apart = copies.set_apart(opened(people["robin"], item), by=people["robin"])
    assert bases(apart) == ["Catan"]
    second = games.items.create(title="Catan", year=1995, source="boardgamegeek", source_id="13")
    additions.join(more := added(games, "More"), second)
    copies.join(opened(people["robin"], catan), opened(people["robin"], second), by=people["robin"])
    assert bases(more) == ["Catan"] and more.belongs_with.get().base == catan


# ---- asking the sources


def test_looking_them_up_puts_what_is_here_with_the_game(robin, monkeypatch, games, catan):
    item = games.items.create(title="Seafarers of Catan", source="boardgamegeek", source_id="325")
    whole = WholeSeries("Catan", [Member("Seafarers", "325"), Member("Traders", "2807")], source="boardgamegeek")
    monkeypatch.setattr(lookup, "additions", lambda asked, kind: whole)
    monkeypatch.setattr(lookup, "kinds_with_additions", lambda: {"boardgames"})
    robin.post(reverse("additions_change", args=[catan.pk]), {"look": 1})
    assert bases(item) == ["Catan"]
    assert [spot.title for spot in shown(robin, catan).missing] == ["Traders"]


def test_a_source_that_fails_leaves_what_was_known(robin, monkeypatch, catan, listed):
    def fail(asked, kind):
        raise SourceError("BoardGameGeek didn't answer.")

    monkeypatch.setattr(lookup, "additions", fail)
    monkeypatch.setattr(lookup, "kinds_with_additions", lambda: {"boardgames"})
    page = robin.post(reverse("additions_change", args=[catan.pk]), {"look": 1}, follow=True)
    assert "answer." in page.text and shown(robin, catan).missing
    listed.refresh_from_db()
    assert listed.retry_at > timezone.now()


def test_games_are_looked_up_by_themselves_but_not_their_expansions(monkeypatch, games, catan):
    added(games, "Catan: Seafarers", source="boardgamegeek", source_id="325")
    games.items.create(title="Typed in")
    asked = []
    monkeypatch.setattr(lookup, "kinds_with_additions", lambda: {"boardgames"})
    monkeypatch.setattr(lookup, "additions", lambda one, kind: asked.append(one.title))
    additions.look_up_additions()
    additions.look_up_additions()
    assert asked == ["Catan"]


THING = """<items><item type="{type}" id="{id}"><name type="primary" value="{name}"/><yearpublished value="{year}"/>
{links}</item></items>"""


def test_boardgamegeek_lists_expansions(monkeypatch):
    from hoardstuff.plugins.included import boardgamegeek

    monkeypatch.setattr(boardgamegeek.BoardGameGeek, "ready", lambda: True)

    def link(number, name, more=""):
        return f'<link type="boardgameexpansion" id="{number}" value="{name}" {more}/>'

    def item(number, name, year, links=""):
        found = THING.format(type="boardgameexpansion", id=number, name=name, year=year, links=links)
        return found.removeprefix("<items>").removesuffix("</items>")

    monkeypatch.setattr(boardgamegeek.BoardGameGeek, "_get", classmethod(
        lambda cls, path, **asks: ElementTree.fromstring(answers(asks["id"]))
    ))  # fmt: skip
    base = THING.format(
        type="boardgame", id=13, name="Catan", year=1995,
        links=link(325, "Seafarers") + link(9, "Fan map") + link(8, "Promo hex") + link(1, "Older", 'inbound="true"'),
    )  # fmt: skip
    rest = f"""<items>{item(325, "Seafarers", 1997, link(13, "Catan", 'inbound="true"'))}
    {item(9, "Fan map", 2001, '<link type="boardgamefamily" id="1" value="Fan Expansion"/>')}</items>"""
    asked = []

    def answers(number):
        asked.append(number)
        return base if number == "13" else rest

    whole = boardgamegeek.BoardGameGeek.additions(Candidate("Catan", "bgg", source_id="13"), "boardgames")
    assert [(m.title, m.year, m.beside) for m in whole.members] == [
        ("Seafarers", 1997, False), ("Fan map", 2001, True), ("Promo hex", None, True),
    ]  # fmt: skip
    assert asked == ["13", "325,9,8"]
    found = boardgamegeek.BoardGameGeek.by_id("325", "boardgames")
    assert found.extends == [{"title": "Catan", "source_id": "13"}]


def test_igdb_lists_what_was_made_for_a_game(monkeypatch):
    from hoardstuff.plugins.included.igdb import Igdb

    games = [
        {"id": number, "name": name, "game_type": {"type": kind}, "first_release_date": 1_460_000_000}
        for number, (name, kind) in enumerate(
            [("Hearts of Stone", "DLC"), ("Blood and Wine", "Expansion"), ("On another console", "Port")], 1
        )
    ]
    monkeypatch.setattr(Igdb, "_games", classmethod(lambda cls, fields, rest: games))
    whole = Igdb.additions(Candidate("The Witcher 3", "igdb", source_id="1942@PC"), "videogames")
    assert [member.title for member in whole.members] == ["Hearts of Stone", "Blood and Wine"]
    parent = {"id": 1942, "name": "The Witcher 3"}
    assert Igdb._extends({**games[0], "parent_game": parent}) == [{"title": "The Witcher 3", "source_id": "1942"}]
    assert Igdb._extends({**games[2], "parent_game": parent}) == []


# ---- exporting


def test_an_export_names_only_what_someone_may_see(client, people, games, catan):
    item = added(games, "Seafarers")
    additions.join(item, catan)
    secret = Collection.objects.create(owner=people["robin"], name="Secret", type=games.type)
    additions.join(item, secret.items.create(title="Hidden game"))
    Addition.objects.create(item=item, title="Absent game")
    games.memberships.create(user=people["sam"], role="viewer")

    def told(who):
        client.force_login(people[who])
        content = client.get(reverse("export_file"), {"collection": games.pk, "format": "json"}).getvalue()
        things = json.loads(content)["collections"][0]["items"]
        return {row["title"] for thing in things for row in thing.get("goes_with", ())}

    assert told("sam") == {"Catan"}
    assert told("robin") == {"Catan", "Hidden game", "Absent game"}


def test_expansions_that_were_here_before_get_their_games(games, catan):
    from importlib import import_module
    from types import SimpleNamespace

    from django.apps import apps
    from django.db import connection

    seafarers = added(games, "Catan: Seafarers")
    lonely = added(games, "Root: The Exiles")
    Addition.objects.all().delete()
    fill = import_module("hoardstuff.inventory.migrations.0017_additions").put_expansions_with_their_games
    fill(apps, SimpleNamespace(connection=connection))
    row = seafarers.belongs_with.get()
    assert (row.base, row.title, row.source_id) == (catan, "Catan", "13")
    assert row.key == lookup.series.plain_title("Catan") and not lonely.belongs_with.exists()


def test_wikidata_knows_a_game_by_another_name_and_kind(monkeypatch):
    """Catan is "The Settlers of Catan" there, and a game can be filed as a kind that nobody thought of."""
    from hoardstuff.plugins.included.wikidata import Wikidata

    def entity(number, title, *also, year=None, of=""):
        claims = {"P577": {"time": f"+{year}-00-00T00:00:00Z"}} if year else {}
        claims |= {"P8646": {"id": of}} if of else {}
        return {
            "id": number,
            "labels": {"en": {"value": title}},
            "aliases": {"en": [{"value": name} for name in also]} if also else {},
            "claims": {prop: [{"mainsnak": {"datavalue": {"value": value}}}] for prop, value in claims.items()},
        }

    there = {
        "Q1": entity("Q1", "The Settlers of Catan", "Catan", year=1995),
        "Q2": entity("Q2", "Catan: Seafarers", year=1997, of="Q1"),
        "Q3": entity("Q3", "Catan", year=2008),  # a video game
    }

    def answer(**asked):
        if asked["action"] == "wbgetentities":
            return {"entities": {number: there[number] for number in asked["ids"].split("|")}}
        found = {"P31": ["Q3"], "P8646": ["Q2"], "P8646=Q1": ["Q2"]}
        words = asked["srsearch"].partition("haswbstatement:")[2]
        return {"query": {"search": [{"title": q} for q in found["P31" if words.startswith("P31") else words]]}}

    monkeypatch.setattr(Wikidata, "_get", answer)
    whole = Wikidata.additions(lookup.Candidate("Catan", "", year=1995), "boardgames")
    assert [member.title for member in whole.members] == ["Catan: Seafarers"] and whole.source_id == "Q1"
    assert Wikidata.additions(lookup.Candidate("Catan", "", year=2020), "boardgames") is None


# ---- undoing


def undo(client, action=None):
    return client.post(reverse("undo", args=[(action or Action.objects.first()).pk]), follow=True)


def test_putting_things_with_a_game_can_be_undone(robin, games, catan):
    one, other = added(games, "Seafarers"), added(games, "Traders")
    robin.post(reverse("item_additions", args=[catan.pk]), {"item": [one.pk, other.pk]})
    assert bases(one) == bases(other) == ["Catan"]
    page = robin.get(reverse("item_history", args=[one.pk])).text
    assert "Goes with" in page and "Catan" in page
    undo(robin)
    assert bases(one) == bases(other) == []
    undo(robin)  # which is done again
    assert bases(one) == bases(other) == ["Catan"]
    robin.post(reverse("item_additions", args=[catan.pk]), {"out": one.pk})
    assert bases(one) == []
    undo(robin)
    assert bases(one) == ["Catan"]


def test_what_was_changed_again_since_stays(robin, games, catan):
    one, root = added(games, "Seafarers"), games.items.create(title="Root")
    robin.post(reverse("item_goes_with", args=[one.pk]), {"item": [catan.pk]})
    first = Action.objects.first()
    robin.post(reverse("item_goes_with", args=[one.pk]), {"item": [root.pk]})
    assert "Nothing changed" in undo(robin, first).text
    assert sorted(bases(one)) == ["Catan", "Root"]
    change = first.changes.get()
    robin.post(reverse("item_restore", args=[one.pk]), {"change": change.pk, "path": "goes_with"})
    assert bases(one) == ["Root"]


def test_a_game_that_someone_cannot_see_is_not_named_or_joined(client, people, games, catan):
    one = added(games, "Seafarers")
    client.force_login(people["robin"])
    client.post(reverse("item_goes_with", args=[one.pk]), {"item": [catan.pk]})
    client.post(reverse("item_goes_with", args=[one.pk]), {"out": catan.pk})
    shared = Collection.objects.create(owner=people["sam"], name="Shared", type=games.type)
    Item.objects.filter(pk=one.pk).update(collection=shared, owner=None)
    client.force_login(people["sam"])
    page = client.get(reverse("item_history", args=[one.pk])).text
    assert "One that you can&#x27;t see" in page and "Catan" not in page
    client.post(reverse("item_restore", args=[one.pk]), {"change": one.changes.first().pk, "path": "goes_with"})
    assert bases(one) == []


@pytest.mark.parametrize("do", ["move", "remove"])
def test_what_went_along_comes_back_with_the_game(robin, people, games, catan, do):
    one = added(games, "Catan: Seafarers")
    assert bases(one) == ["Catan"]
    if do == "move":
        away = Collection.objects.create(owner=people["robin"], name="Away", type=games.type)
        robin.post(reverse("item_move", args=[catan.pk]), {"to": away.pk, "along": "on"})
        assert away.items.count() == 2
    else:
        robin.post(reverse("item_remove", args=[catan.pk]), {"why": "bin", "along": "on"})
        assert not games.items.exists()
    undo(robin)
    assert games.items.count() == 2 and bases(one) == ["Catan"]
