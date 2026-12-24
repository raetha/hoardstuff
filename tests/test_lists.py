"""Favorites and lists: who sees what in them, and that a list opens nothing its owner couldn't open anyway."""

import json
import re

import pytest
from django.core.management import call_command
from django.urls import reverse

from hoardstuff import siteconfig
from hoardstuff.https.middleware import loggable
from hoardstuff.importing.saving import bring_in
from hoardstuff.inventory import covers
from hoardstuff.inventory.models import Collection, CollectionType, Item, PersonalType
from hoardstuff.lists.keeping import Lists, favorites_of, open_lists, put
from hoardstuff.lists.models import ListEntry, ThingList
from hoardstuff.lists.showing import Showing, may_open, shelves_of
from hoardstuff.plugins import Record


@pytest.fixture
def best(people, book):
    """Robin's list, with the book in it."""
    found = Lists(people["robin"]).named("Winter reading")
    put(found, [book.pk])
    return found


def _titles(client, found, **query):
    return [item.title for item in client.get(reverse("list", args=[found.pk]), query).context["page"]]


def _words(page) -> str:
    """The page without its form tokens, whose random letters can spell a short name."""
    return re.sub(r'(name="csrfmiddlewaretoken" value=)"\w+"', r"\1", page.text).replace("&#x27;", "'")


# ---- keeping them


def test_favorites_and_lists_belong_to_one_person(client, people, shelf, book):
    shelf.memberships.create(user=people["sam"], role="viewer")
    page, act = reverse("item", args=[book.pk]), reverse("item_lists", args=[book.pk])
    client.force_login(people["sam"])  # may only look, but this changes nothing for others
    client.post(act, {"favorite": "1"})
    client.post(act, {"name": "  To   borrow "})
    client.post(act, {"name": "to BORROW"})
    assert [(one.name, one.entries.count()) for one in ThingList.objects.filter(owner=people["sam"])] == [
        ("Favorites", 1),
        ("To borrow", 1),
    ]
    assert "To borrow" in client.get(page).text and 'aria-pressed="true"' in client.get(page).text
    client.force_login(people["robin"])
    assert "To borrow" not in client.get(page).text and 'aria-pressed="true"' not in client.get(page).text

    client.force_login(people["sam"])
    client.post(act, {"out": "favorite"})
    client.post(act, {"out": ThingList.objects.get(name="To borrow").pk})
    assert not ListEntry.objects.exists()


def test_only_things_and_lists_of_ones_own(client, people, best, book, shelf):
    client.force_login(people["sam"])
    act = reverse("item_lists", args=[book.pk])
    assert client.post(act, {"name": "Mine"}).status_code == 404  # can't see the book
    shelf.memberships.create(user=people["sam"], role="viewer")
    assert client.post(act, {"out": best.pk}).status_code == 404
    client.post(act, {"name": best.name})  # makes Sam's own
    assert best.entries.count() == 1 and ThingList.objects.filter(owner=people["sam"]).count() == 1


@pytest.mark.parametrize("name", ["", "   "])
def test_a_list_needs_a_name(client, people, book, name):
    client.force_login(people["robin"])
    client.post(reverse("item_lists", args=[book.pk]), {"name": name})
    client.post(reverse("lists"), {"name": name})
    assert not ThingList.objects.exists()


def test_a_list_spans_types_and_collections(client, people, best, book):
    films = Collection.objects.create(owner=people["robin"], name="Films", type=CollectionType.objects.get(slug="dvds"))
    alien = Item.objects.create(collection=films, title="Alien", maker="Ridley Scott", year=1979)
    put(best, [alien.pk])
    put(favorites_of(people["robin"]), [alien.pk, book.pk])  # another list with the same things doesn't mix them up
    client.force_login(people["robin"])
    assert _titles(client, best) == ["Alien", "The Hobbit"]
    assert _titles(client, best, sort="new") == ["Alien", "The Hobbit"]
    assert _titles(client, best, sort="year") == ["The Hobbit", "Alien"]
    assert _titles(client, best, type="dvds") == ["Alien"]
    assert _titles(client, best, q="tolkien") == ["The Hobbit"]
    for view in ("shelf", "covers", "list"):
        assert "Alien" in client.get(best.href, {"view": view}).text
    assert client.get(reverse("lists")).text.count("Alien") >= 2


def test_renaming_and_deleting(client, people, best, book):
    client.force_login(people["robin"])
    favorites = favorites_of(people["robin"])
    settings = reverse("list_settings", args=[best.pk])
    assert client.post(settings, {"name": "favorites", "wall": "moss"}).status_code == 200  # taken
    client.post(settings, {"name": "Best books", "wall": "moss", "note": "Read these"})
    best.refresh_from_db()
    assert (best.name, best.wall, best.note) == ("Best books", "moss", "Read these")
    client.post(reverse("list_settings", args=[favorites.pk]), {"name": "Other", "wall": "moss"})
    favorites.refresh_from_db()
    assert (favorites.name, favorites.wall) == ("Favorites", "moss")
    client.post(reverse("list_delete", args=[best.pk]))
    assert not ThingList.objects.filter(pk=best.pk).exists() and Item.objects.filter(pk=book.pk).exists()


def test_a_search_narrows_by_list_and_fills_one(client, people, best, book, shelf):
    Item.objects.create(collection=shelf, title="Dune", maker="Frank Herbert")
    unseen = Collection.objects.create(owner=people["sam"], name="Sam's", type=shelf.type)
    Item.objects.create(collection=unseen, title="Dune Messiah", maker="Frank Herbert")
    client.force_login(people["robin"])
    page = client.get(reverse("search"), {"list": best.pk})
    assert [item.title for item in page.context["page"]] == ["The Hobbit"]
    client.post(reverse("search_to_list"), {"asked": "q=dune", "name": "Desert"})
    assert [entry.item.title for entry in ListEntry.objects.filter(list__name="Desert")] == ["Dune"]
    client.force_login(people["sam"])
    assert best.name not in client.get(reverse("search")).text


# ---- showing them to others


def _pages(found, item):
    """Every address about one list: name, whether it changes something, whether only its owner may."""
    pages = [
        (reverse("list", args=[found.pk]), "get", False),
        (reverse("list_item", args=[found.pk, item.pk]), "get", False),
        (reverse("list_settings", args=[found.pk]), "get", True),
    ]
    return pages + [
        (reverse(name, args=[found.pk]), "post", True) for name in ("list_sharing", "list_public", "list_delete")
    ]


@pytest.mark.parametrize("shared", [False, True])
def test_others_only_look_and_only_when_shared(client, people, best, book, shared):
    if shared:
        best.memberships.create(user=people["sam"])
    client.force_login(people["sam"])
    for url, method, own in _pages(best, book):
        status = getattr(client, method)(url).status_code
        assert status == (404 if not shared else 403 if own else 200), url
    assert ("Winter reading" in client.get(reverse("lists")).text) == shared
    client.force_login(people["alex"])  # runs the server
    assert client.get(best.href).status_code == 404


def test_a_group_sees_it_while_one_is_in_the_group(client, people, best, family):
    family.people.create(user=people["robin"])
    client.force_login(people["robin"])
    client.post(reverse("list_sharing", args=[best.pk]), {"who": f"g{family.pk}"})
    client.force_login(people["sam"])
    assert _titles(client, best) == ["The Hobbit"]
    family.people.filter(user=people["sam"]).delete()
    assert client.get(best.href).status_code == 404


SECRETS = ("Blackwell", "Hidden drawer", "913.57", "Aunt Vera", "Christopher", "0261102214", "Robin's books", "Worn")


@pytest.fixture
def private_book(people, book, picture, settings, tmp_path):
    """The book with everything filled in that isn't for everyone."""
    settings.MEDIA_ROOT = tmp_path
    fields = [{"key": "my-from", "label": "From", "kind": "text"}]
    PersonalType.objects.create(user=people["robin"], type=book.collection.type, fields=fields)
    book = Item.objects.get(pk=book.pk)
    covers.show(book, covers.add(book, covers.read(picture())))
    book.other = covers.add(book, covers.read(picture(color=(1, 2, 3))))
    book.data["my-from"], book.signed_by, book.condition = "Aunt Vera", "Christopher", "worn"
    book.store, book.notes, book.price, book.series = "Blackwell's", "Hidden drawer", 913.57, "Middle-earth"
    book.save()
    return book


@pytest.mark.parametrize("public", [False, True])
def test_a_list_shows_no_more_than_a_public_link(client, people, best, private_book, public):
    if public:
        client.force_login(people["robin"])
        client.post(reverse("list_public", args=[best.pk]))
        client.logout()
        best.refresh_from_db()
        best.public = True
    else:
        best.memberships.create(user=people["sam"])
        client.force_login(people["sam"])
    pages = [f"{best.href}?view={view}" for view in ("shelf", "covers", "list")] + [best.href_of(private_book)]
    if not public:
        pages.append(reverse("lists"))
    for url in pages:
        page = client.get(url)
        assert page.status_code == 200 and "The Hobbit" in page.text, url
        assert ("noindex" in page.get("X-Robots-Tag", "")) == public
        text = _words(page)
        assert f"/items/{private_book.pk}/" not in text and f"/collections/{private_book.collection_id}/" not in text
        assert not [secret for secret in SECRETS if secret in text], url
    assert "Middle-earth" in client.get(best.href_of(private_book)).text
    for query, count in (("hobbit", 1), ("blackwell", 0), ("vera", 0), ("0261102214", 0), ("drawer", 0)):
        assert client.get(best.href, {"q": query}).context["page"].paginator.count == count
    assert client.get(best.cover_href_of(private_book, private_book.cover)).status_code == 200
    assert client.get(best.cover_href_of(private_book, private_book.other.name)).status_code == 404
    # The list lets nobody into the collection.
    for name in ("item", "item_edit", "item_history"):
        assert client.get(reverse(name, args=[private_book.pk])).status_code in (302, 404)


def test_who_can_see_the_collection_sees_the_thing_as_always(client, people, best, book, shelf):
    best.memberships.create(user=people["sam"])
    shelf.memberships.create(user=people["sam"], role="viewer")
    client.force_login(people["sam"])
    assert reverse("item", args=[book.pk]) in client.get(best.href).text
    assert client.get(reverse("list_item", args=[best.pk, book.pk])).headers["Location"] == book.href


def test_a_list_does_not_pass_on_what_someone_else_shared(client, people, best, shelf):
    """Robin sees Alex's book, and puts it in a list for Sam and the whole world."""
    lent = Collection.objects.create(owner=people["alex"], name="Alex's", type=shelf.type)
    lent.memberships.create(user=people["robin"], role="member")
    theirs = Item.objects.create(collection=lent, title="Secret Diary")
    own = Item.objects.create(collection=lent, title="Dune", owner=people["robin"])
    put(best, [theirs.pk, own.pk])
    best.memberships.create(user=people["sam"])
    ThingList.objects.update(public_token="token")
    client.force_login(people["robin"])
    assert _titles(client, best) == ["Dune", "The Hobbit", "Secret Diary"]
    told = client.get(reverse("list_settings", args=[best.pk])).text
    assert "1 thing in it isn't yours to show" in told
    client.force_login(people["sam"])
    assert _titles(client, best) == ["Dune", "The Hobbit"]
    assert "2 things" in client.get(reverse("lists")).text
    assert client.get(reverse("list_item", args=[best.pk, theirs.pk])).status_code == 404
    client.logout()
    public = reverse("public_list", args=["token"])
    assert "Secret" not in client.get(public).text and "2 things" in client.get(public).text
    assert client.get(reverse("public_list_item", args=["token", theirs.pk])).status_code == 404
    lent.memberships.create(user=people["sam"], role="viewer")  # now Alex has shown it to Sam too
    client.force_login(people["sam"])
    assert "Secret Diary" in _titles(client, best)


def test_a_thing_is_gone_once_the_lists_owner_cannot_see_it(client, people, best, shelf):
    lent = Collection.objects.create(owner=people["alex"], name="Alex's", type=shelf.type)
    share = lent.memberships.create(user=people["robin"], role="member")
    own = Item.objects.create(collection=lent, title="Dune", owner=people["robin"])
    put(best, [own.pk])
    ThingList.objects.update(public_token="token")
    best.memberships.create(user=people["alex"])  # who can see the thing, and still doesn't find it in the list
    share.delete()
    public = _words(client.get(reverse("public_list", args=["token"])))
    assert "Dune" not in public and "1 thing" in public
    for name in ("robin", "alex"):
        client.force_login(people[name])
        assert _titles(client, best) == ["The Hobbit"]


def test_a_list_follows_a_thing_that_moves_and_loses_one_that_is_deleted(client, people, best, book, shelf):
    other = Collection.objects.create(owner=people["robin"], name="Study", type=shelf.type)
    client.force_login(people["robin"])
    client.post(reverse("item_move", args=[book.pk]), {"to": other.pk})
    assert _titles(client, best) == ["The Hobbit"]
    client.post(reverse("item_remove", args=[book.pk]), {"why": "bin"})
    assert _titles(client, best) == []


@pytest.mark.parametrize("joint", [False, True])
@pytest.mark.parametrize("role", [None, "viewer", "member", "manager"])
def test_what_a_list_opens_is_what_its_owner_could_open_anyway(people, shelf, joint, role):
    """may_open says it for the database, and Item.can_move for one thing."""
    sam = people["sam"]
    Collection.objects.update(joint=joint)
    if role:
        shelf.memberships.create(user=sam, role=role)
    made = [
        Item.objects.create(collection=shelf, title=f"{owner} {by}", owner=people.get(owner), added_by=people[by])
        for owner in ("robin", "sam", "alex", "nobody")
        for by in ("robin", "sam")
    ]
    for person in (sam, people["robin"]):
        shelves = shelves_of(person)
        opened = set(Item.objects.filter(may_open(person, shelves.values())).values_list("pk", flat=True))
        could = set()
        for item in made:
            if shelf.pk not in shelves:
                continue
            item.collection = shelves[shelf.pk]
            if item.collection.owner_id == person.pk or item.can_move(person):
                could.add(item.pk)
        assert opened == could


def test_public_links_stop_with_the_setting_and_the_account(client, people, best):
    ThingList.objects.update(public_token="token")
    link = reverse("public_list", args=["token"])
    assert client.get(link).status_code == 200
    siteconfig.save("public_links", "")
    assert client.get(link).status_code == 404
    siteconfig.save("public_links", "true")
    people["robin"].is_active = False
    people["robin"].save()
    assert client.get(link).status_code == 404
    ThingList.objects.update(public_token="")
    assert client.get("/shared/list//").status_code == 404
    assert "token" not in loggable(link)


def test_stopping_a_link_ends_it_for_good(client, people, best):
    client.force_login(people["robin"])
    url = reverse("list_public", args=[best.pk])
    client.post(url)
    best.refresh_from_db()
    first = best.public_token
    client.post(url, {"stop": "1"})
    client.post(url)
    best.refresh_from_db()
    assert first and best.public_token not in ("", first)


def test_adding_to_a_shared_list_says_who_sees_it(client, people, best, shelf):
    best.memberships.create(user=people["sam"])
    dune = Item.objects.create(collection=shelf, title="Dune")
    client.force_login(people["robin"])
    page = client.post(reverse("item_lists", args=[dune.pk]), {"name": best.name}, follow=True).text
    assert "It is shared with Sam." in page


def test_a_persons_lists_go_with_their_account(people, best, book):
    kept = favorites_of(people["sam"])
    kept.memberships.create(user=people["robin"])
    people["robin"].delete()
    assert list(ThingList.objects.all()) == [kept] and not kept.memberships.exists()


def test_the_index_takes_as_many_queries_for_many_lists(client, people, best, book, django_assert_max_num_queries):
    for number in range(30):
        put(Lists(people["robin"]).named(f"List {number}"), [book.pk])
    client.force_login(people["robin"])
    with django_assert_max_num_queries(25):
        assert client.get(reverse("lists")).status_code == 200


def test_a_thing_in_two_lists_leads_to_the_right_page_from_each(client, people, best, book):
    second = Lists(people["robin"]).named("Second")
    put(second, [book.pk])
    for found in (best, second):
        found.memberships.create(user=people["sam"])
    client.force_login(people["sam"])
    page = client.get(reverse("lists")).text
    assert best.href_of(book) in page and second.href_of(book) in page


# ---- files


def _export(client, shelf, form):
    return client.get(reverse("export_file"), {"collection": shelf.pk, "format": form})


def test_an_export_has_only_the_lists_of_whoever_asks(client, people, best, book, shelf):
    shelf.memberships.create(user=people["sam"], role="manager")
    put(favorites_of(people["robin"]), [book.pk])
    client.force_login(people["robin"])
    [thing] = json.loads(_export(client, shelf, "json").content)["collections"][0]["items"]
    assert thing["yours"] == {"lists": ["Favorites", "Winter reading"]}
    assert "Favorites, Winter reading" in _export(client, shelf, "csv").content.decode()
    client.force_login(people["sam"])
    assert "Winter reading" not in _export(client, shelf, "json").content.decode()


def test_tags_from_a_file_become_lists_when_asked(people, shelf):
    records = [("goodreads", Record(title="Dune", tags=["sci-fi", "favourites"]))]
    bring_in(shelf, records, by=people["robin"])
    assert not ThingList.objects.exists()
    bring_in(shelf, records, by=people["robin"], tagged=True)
    assert {one.name: one.entries.count() for one in ThingList.objects.all()} == {"sci-fi": 1, "Favorites": 1}


@pytest.mark.django_db
def test_the_demo_has_a_list_shared_both_ways(client):
    call_command("demo")
    sunday = ThingList.objects.get(name="Rainy Sunday")
    robin = sunday.memberships.get().user
    client.force_login(robin)
    assert len(_titles(client, sunday)) == Showing(sunday, robin).items.count() > 8


# ---- lists that others add to


@pytest.fixture
def sams(people, shelf):
    """A book in a collection of Sam's own, which nobody else can open."""
    own = Collection.objects.create(owner=people["sam"], name="Sam's books", type=shelf.type)
    return Item.objects.create(
        collection=own, title="Dune", maker="Frank Herbert", store="Blackwell's", notes="Hidden drawer", price=913.57
    )


def _label(client, item):
    """What the page of a thing calls the one list of someone else that it offers."""
    [label] = [one.label for one in client.get(item.href).context["other_lists"] if "(from" in one.label]
    return label


def _joined(best, person):
    return best.memberships.create(user=person, adds=True)


def test_who_may_add_picks_the_list_by_its_owners_name(client, people, best, sams):
    share = best.memberships.create(user=people["sam"])
    act = reverse("item_lists", args=[sams.pk])
    client.force_login(people["sam"])
    assert "(from Robin)" not in client.get(sams.href).text + client.get(reverse("search")).text
    client.post(act, {"name": "Winter reading (from Robin)"})  # may only look, so this is a name like any other
    assert best.entries.count() == 1
    ThingList.objects.filter(owner=people["sam"]).delete()

    client.force_login(people["robin"])
    client.post(reverse("list_sharing", args=[best.pk]), {"member": share.pk, "role": "add"})
    client.force_login(people["sam"])
    assert _label(client, sams) in client.get(reverse("search")).text
    client.post(act, {"name": "Winter reading"})  # Sam's own, that starts here
    assert best.entries.count() == 1 and ThingList.objects.filter(owner=people["sam"]).count() == 1
    page = client.post(act, {"name": _label(client, sams)}, follow=True).text
    assert "It is shared with Robin." in page
    assert best.entries.get(item=sams).added_by == people["sam"]
    assert _titles(client, best) == ["Dune", "The Hobbit"]
    assert "You can add things" in client.get(best.href).text


def test_lists_of_the_same_name_can_be_told_apart(people, best):
    people["alex"].name = "Robin"
    people["alex"].save()
    other = Lists(people["alex"]).named(best.name)
    for one in (best, other):
        _joined(one, people["sam"])
    labels = {one.label: one for one in open_lists(people["sam"])}
    assert set(labels.values()) == {best, other}
    for label, one in labels.items():
        assert Lists(people["sam"], shared=True).named(f" {label.upper()} ") == one


def test_a_search_fills_someone_elses_list(client, people, best, sams):
    _joined(best, people["sam"])
    client.force_login(people["sam"])
    client.post(reverse("search_to_list"), {"asked": "q=dune", "name": _label(client, sams)})
    assert best.entries.get(item=sams).added_by == people["sam"]


@pytest.mark.parametrize("viewer", ["robin", "alex", None])
def test_what_others_add_shows_no_more_than_a_public_link(client, people, best, sams, viewer):
    """Also to the list's owner."""
    _joined(best, people["sam"])
    best.memberships.create(user=people["alex"])
    put(best, [sams.pk], by=people["sam"])
    ThingList.objects.update(public_token="token")
    best.refresh_from_db()
    if viewer:
        client.force_login(people[viewer])
    else:
        best.public = True
    pages = [f"{best.href}?view={view}" for view in ("shelf", "covers", "list")] + [best.href_of(sams)]
    pages += [reverse("lists")] if viewer else []
    for url in pages:
        text = _words(client.get(url))
        assert "Dune" in text and f"/items/{sams.pk}/" not in text, url
        assert not [secret for secret in (*SECRETS, "Sam's books") if secret in text.replace("Robin's books", "")], url
    for query, count in (("dune", 1), ("herbert", 1), ("blackwell", 0), ("drawer", 0)):
        assert client.get(best.href, {"q": query}).context["page"].paginator.count == count
    for url in (f"{best.href}?view=list", best.href_of(sams)):
        assert ("Sam" in _words(client.get(url))) == bool(viewer)
    assert client.get(reverse("item", args=[sams.pk])).status_code in (302, 404)


def test_the_owner_still_finds_their_own_things_by_everything(client, people, best, book, sams):
    Item.objects.filter(pk=book.pk).update(notes="Hidden drawer")
    book.refresh_from_db()
    book.save()
    _joined(best, people["sam"])
    put(best, [sams.pk], by=people["sam"])
    client.force_login(people["robin"])
    assert _titles(client, best, q="drawer") == ["The Hobbit"]


def test_who_can_take_out_what(client, people, best, book, sams):
    _joined(best, people["sam"])
    best.memberships.create(user=people["alex"], adds=True)
    put(best, [sams.pk], by=people["sam"])
    out = reverse("list_out", args=[best.pk, sams.pk])
    client.force_login(people["alex"])
    assert client.post(out).status_code == 403
    client.force_login(people["sam"])
    assert client.post(reverse("list_out", args=[best.pk, book.pk])).status_code == 403  # Robin's entry
    client.post(reverse("item_lists", args=[sams.pk]), {"out": best.pk})
    assert _titles(client, best) == ["The Hobbit"]
    put(best, [sams.pk], by=people["sam"])
    client.post(out)
    assert _titles(client, best) == ["The Hobbit"]
    put(best, [sams.pk], by=people["sam"])
    client.force_login(people["robin"])
    assert out in client.get(best.href_of(sams)).text and out in client.get(best.href, {"view": "list"}).text
    client.post(out)
    assert list(best.entries.values_list("item", flat=True)) == [book.pk]
    client.force_login(people["alex"])
    best.memberships.all().delete()
    assert client.post(out).status_code == 404


def test_taking_out_says_nothing_about_what_is_hidden(client, people, best, sams):
    """Alex adds a book that Sam showed only to Alex."""
    sams.collection.memberships.create(user=people["alex"], role="viewer")
    _joined(best, people["alex"])
    put(best, [sams.pk], by=people["alex"])
    client.force_login(people["alex"])
    assert _titles(client, best) == ["Dune", "The Hobbit"]
    client.force_login(people["robin"])
    assert _titles(client, best) == ["The Hobbit"]
    assert client.post(reverse("list_out", args=[best.pk, sams.pk])).status_code == 404
    assert "yours to show" not in client.get(reverse("list_settings", args=[best.pk])).text


def test_adding_what_is_not_yours_to_show_says_so(client, people, best, sams):
    sams.collection.memberships.create(user=people["robin"], role="viewer")
    best.memberships.create(user=people["alex"])
    client.force_login(people["robin"])
    page = client.post(reverse("item_lists", args=[sams.pk]), {"name": best.name}, follow=True).text
    assert "only people who can see it already" in page


@pytest.mark.parametrize("group", [False, True])
def test_what_someone_added_goes_when_they_lose_the_list(client, people, best, family, sams, group):
    share = best.memberships.create(**({"group": family} if group else {"user": people["sam"]}), adds=True)
    put(best, [sams.pk], by=people["sam"])
    client.force_login(people["robin"])
    assert _titles(client, best) == ["Dune", "The Hobbit"]
    share.adds = False  # Sam can still look, and take it out
    share.save()
    assert _titles(client, best) == ["Dune", "The Hobbit"]
    client.force_login(people["sam"])
    assert best in client.get(sams.href).context["on_lists"]
    if group:
        family.people.filter(user=people["sam"]).delete()
    else:
        share.delete()
    assert best not in client.get(sams.href).context["on_lists"]
    client.force_login(people["robin"])
    assert _titles(client, best) == ["The Hobbit"]
    assert "Dune" not in _words(client.get(reverse("lists")))


def test_a_thing_goes_by_whoever_can_show_it_to_more_people(client, people, best, sams):
    """Robin put Sam's book in, which Alex can't see. Then Sam adds it too."""
    sams.collection.memberships.create(user=people["robin"], role="viewer")
    _joined(best, people["sam"])
    best.memberships.create(user=people["alex"], adds=True)
    put(best, [sams.pk])
    client.force_login(people["alex"])
    assert _titles(client, best) == ["The Hobbit"]
    assert put(best, [sams.pk], by=people["sam"]) == 0
    assert _titles(client, best) == ["Dune", "The Hobbit"]
    put(best, [sams.pk])  # Robin again, which would hide it
    assert best.entries.get(item=sams).added_by == people["sam"]


def test_nobody_else_adds_to_favorites(client, people, sams):
    favorites = favorites_of(people["robin"])
    client.force_login(people["robin"])
    act = reverse("list_sharing", args=[favorites.pk])
    client.post(act, {"who": f"u{people['sam'].pk}", "role": "add"})
    share = favorites.memberships.get()
    client.post(act, {"member": share.pk, "role": "add"})
    share.refresh_from_db()
    assert not share.adds
    client.post(act, {"member": share.pk, "remove": "1"})
    assert not favorites.memberships.exists()


def test_what_someone_added_goes_with_their_account(people, best, book, sams):
    _joined(best, people["sam"])
    put(best, [sams.pk, book.pk], by=people["sam"])
    people["sam"].delete()
    assert [entry.item for entry in best.entries.all()] == [book]


def test_tags_from_a_file_stay_out_of_others_lists(people, best, sams):
    _joined(best, people["sam"])
    [label] = [one.label for one in open_lists(people["sam"])]
    bring_in(sams.collection, [("goodreads", Record(title="Emma", tags=[label]))], by=people["sam"], tagged=True)
    assert best.entries.count() == 1
