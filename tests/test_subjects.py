"""What things are about: following a keyword, theme or series finds everything that matches, and nothing unseen."""

from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse

from hoardstuff.inventory import finding, subjects, things
from hoardstuff.inventory.models import Collection, CollectionType, Item, PersonalType


def _shelf(person, slug: str, *rows) -> Collection:
    kind = CollectionType.objects.get(slug=slug)
    shelf = Collection.objects.create(owner=person, name=f"{person}'s {slug}", type=kind)
    for title, more in rows:
        Item.objects.create(collection=shelf, title=title, **more)
    return shelf


@pytest.fixture
def space(people):
    """Things of four types, each about Star Wars by another detail."""
    robin = people["robin"]
    return {
        "lego": _shelf(
            robin, "lego", ("X-Wing", {"maker": "Star Wars", "data": {"subtheme": "Ultimate Collector Series"}}),
            ("Fire Station", {"maker": "City"}),
        ),
        "books": _shelf(
            robin, "books",
            ("A star wars cookbook", {}),
            ("Heir to the Empire", {"series": "Star Wars: Thrawn", "data": {"subjects": ["Space", "War"]}}),
            ("Lost Stars", {"data": {"subjects": ["Love", "star wars"]}}),
            ("Star Warsaw", {}),
        ),
        "comics": _shelf(robin, "comics", ("Skywalker Strikes", {"series": "Star Wars (2015)"})),
        "dvds": _shelf(robin, "dvds", ("Star Wars: A New Hope", {"data": {"genre": ["Science Fiction"]}})),
    }  # fmt: skip


@pytest.fixture
def look(client, people):
    def get(name: str, person: str = "robin"):
        client.force_login(people[person])
        return client.get(reverse("matching"), {"name": name})

    return get


def _found(page) -> dict[str, list[str]]:
    return {group.kind.slug: [item.title for item in group.items] for group in page.context["groups"]}


def test_everything_that_matches_stands_by_type_and_details_go_before_titles(look, space):
    page = look("Star Wars")
    assert _found(page) == {
        "books": ["Lost Stars", "Heir to the Empire", "A star wars cookbook"],
        "comics": ["Skywalker Strikes"],
        "lego": ["X-Wing"],
        "dvds": ["Star Wars: A New Hope"],  # only its title says so, so this type is last
    }
    assert list(_found(page)) == ["books", "comics", "lego", "dvds"]
    for why in ("Subjects: star wars", "Series: Star Wars: Thrawn", "Theme: Star Wars", "In its title"):
        assert why in page.text
    assert "6 things that match, in 4 collections." in " ".join(page.text.split())
    # Another way to write it, and a run of a comic with its year, come to the same.
    assert _found(look("star-wars (1977)")) == _found(page)


def test_it_only_has_what_someone_may_see(look, client, people, space):
    assert _found(look("Star Wars", "sam")) == {}
    space["dvds"].memberships.create(user=people["sam"])
    assert _found(look("Star Wars", "sam")) == {"dvds": ["Star Wars: A New Hope"]}
    client.logout()
    assert client.get(reverse("matching"), {"name": "Star Wars"}).status_code == 302


def test_a_single_word_is_not_looked_for_in_the_middle_of_a_title(look, space, people):
    _shelf(people["robin"], "video-games", ("Sin City", {}), ("City Skylines", {}), ("Opera", {"series": "City Tales"}))
    assert _found(look("City")) == {"lego": ["Fire Station"], "video-games": ["Opera", "City Skylines"]}


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        ("The Lord of the Rings", "Lord of the Rings", True),
        ("Spider-Man", "spider man", True),
        ("Pokémon", "Pokemon", True),
        ("Assassin’s Creed", "Assassin's Creed", True),
        ("Batman (2016)", "Batman (2011 - 2016)", True),
        ("The A-Team", "A-Team", True),
        ("2001", "2010", False),
        ("!!!", "???", False),
    ],
)
def test_names_are_compared_by_their_words(one, other, same):
    assert (subjects.plain(one) == subjects.plain(other)) is same


def test_each_such_detail_leads_there_and_others_to_a_search(client, people, space):
    client.force_login(people["robin"])

    def leads(item) -> dict[str, str]:
        page = client.get(item.href)
        links = [*page.context["makers"], *(v for fact in page.context["facts"] for v in fact["linked"] or ())]
        found = {link["name"]: link["href"] for link in links}
        if item.series:
            assert f'<a href="{page.context["series_href"]}">{item.series}</a>' in page.text
            found[item.series] = page.context["series_href"]
        return found

    for item in Item.objects.filter(maker="") | Item.objects.filter(title="X-Wing"):
        for name, href in leads(item).items():
            assert urlsplit(href).path == reverse("matching"), name
            assert item in [one for group in client.get(href).context["groups"] for one in group.items], name
    book = Item.objects.create(collection=space["books"], title="Emma", maker="Jane Austen", data={"publisher": "Dent"})
    assert {urlsplit(href).path for href in leads(book).values()} == {reverse("search")}


def test_a_set_of_cards_leads_to_that_set(client, people):
    shelf = _shelf(people["robin"], "card-games", ("Pikachu", {"maker": "Pokémon", "series": "Base Set"}))
    client.force_login(people["robin"])
    page = client.get(shelf.items.get().href)
    assert not page.context["series_href"] and f"{reverse('collection', args=[shelf.pk])}?series=base" in page.text
    assert page.context["makers"][0]["href"] == subjects.href("Pokémon")


def test_lists_of_someones_own_types_and_fields_count(look, people, space):
    robin, sam = people["robin"], people["sam"]
    themes = {"key": "themes", "label": "Themes", "kind": "list"}
    made = CollectionType.objects.create(
        slug="posters", name="Posters", noun="poster", fields=[themes, {"key": "by", "label": "By", "kind": "text"}]
    )
    posters = Collection.objects.create(owner=robin, name="Posters", type=made)
    Item.objects.create(collection=posters, title="Hoth", data={"themes": ["Star Wars"]})
    Item.objects.create(collection=posters, title="Endor", data={"by": "Star Wars"})
    PersonalType.objects.create(
        user=robin, type=space["lego"].type,
        fields=[{"key": "my-films", "label": "Films", "kind": "list", "private": True}],
    )  # fmt: skip
    Item.objects.filter(title="Fire Station").update(data={"my-films": ["Star Wars"]})
    found = _found(look("Star Wars"))
    assert found["posters"] == ["Hoth"] and found["lego"] == ["Fire Station", "X-Wing"]
    # A private field tells others nothing.
    space["lego"].memberships.create(user=sam)
    assert _found(look("Star Wars", "sam")) == {"lego": ["X-Wing"]}


def test_a_search_has_the_same_things(client, people, space):
    client.force_login(people["robin"])
    page = client.get(reverse("search"), {"matching": "Star Wars"})
    assert page.context["page"].paginator.count == 6
    assert [text for text, _href in page.context["chips"]] == ["Matches Star Wars"]
    assert "matching" not in parse_qs(urlsplit(page.context["chips"][0][1]).query)
    books = client.get(reverse("search"), {"matching": "Star Wars", "type": "books", "q": "empire"})
    assert [item.title for item in books.context["page"]] == ["Heir to the Empire"]


def test_many_of_one_type_lead_on_to_all(look, client, people, space):
    for number in range(15):
        Item.objects.create(collection=space["dvds"], title=f"Part {number:02}", series="Star Wars")
    page = look("Star Wars")
    group = next(group for group in page.context["groups"] if group.kind.slug == "dvds")
    assert len(group.items) == 12 and "All 16 in DVDs &amp; Blu-rays" in page.text
    assert client.get(group.href).context["page"].paginator.count == 16
    # Each theme and series of this name has its own page, with what is missing.
    for group in page.context["groups"]:
        for _, href in group.lists():
            assert client.get(href).status_code == 200
    assert {group.kind.slug for group in page.context["groups"] if group.lists()} == {"comics", "dvds", "lego"}


def test_nothing_to_look_for(look, space):
    assert look("").url == reverse("search")
    assert "Nothing you can see matches this." in look("Dune").text
    assert _found(look("!")) == {}
    assert look("x" * 5000).status_code == 200


def test_keywords_seen_in_pictures_count(people, space, monkeypatch):
    kept = things.seen_by(people["robin"])
    item = next(thing for thing in kept.things if thing.title == "Fire Station")
    monkeypatch.setattr(item, "seen", ("Sea turtle",))
    match = subjects.Finder("Turtle").match(item)
    assert match.how == subjects.WITHIN and match.says == "In its pictures: Sea turtle"


def test_a_choice_leads_by_its_own_words(people):
    shelf = _shelf(people["robin"], "sports-cards", ("Jordan", {"data": {"sport": "Basketball", "team": "Bulls"}}))
    item = shelf.items.get()
    item.collection = shelf
    links = finding.linked(item)
    assert links["data.sport"][0]["href"] == subjects.href("Basketball")
    assert links["data.team"][0]["href"] == subjects.href("Bulls")
