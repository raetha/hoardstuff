"""The same work in several editions and formats: finding them, showing them together, adding another."""

import pytest
from django.urls import reverse

from hoardstuff.inventory.models import Collection, CollectionType, Item

HOBBIT = {"title": "The Hobbit", "maker": "J. R. R. Tolkien"}


@pytest.fixture
def ebook(shelf, book):
    data = {"format": "Ebook", "file": "EPUB", "summary": "There and back."}
    return Item.objects.create(collection=shelf, title="Hobbit", maker="J.R.R. Tolkien", data=data)


@pytest.fixture
def films(people):
    kind = CollectionType.objects.get(slug="dvds")
    return Collection.objects.create(owner=people["robin"], name="Films", type=kind)


def _editions(client, shelf, **more):
    return client.get(reverse("collection", args=[shelf.pk]), {"view": "editions", **more}).context["page"]


@pytest.mark.parametrize(
    ("title", "maker", "same"),
    [
        ("The Hobbit", "J.R.R. Tolkien", True),
        ("the hobbit!", "J. R. R. Tolkien, Alan Lee", True),
        ("The Hobbit", "Somebody Else", False),
        ("The Hobbit 2", "J. R. R. Tolkien", False),
        ("The Hobbit", "", False),
    ],
)
def test_which_things_are_one_work(shelf, book, title, maker, same):
    other = Item.objects.create(collection=shelf, title=title, maker=maker)
    assert (other.work_key == book.work_key) is same


def test_things_without_a_maker_are_never_taken_for_one_work(client, people, shelf):
    for _ in range(2):
        Item.objects.create(collection=shelf, title="Poems")
    client.force_login(people["robin"])
    page = client.get(reverse("collection", args=[shelf.pk]))
    assert "editions" not in page.context["views"]


def test_the_editions_view_reaches_into_other_collections_one_can_see(client, people, shelf, book, ebook):
    Item.objects.create(collection=shelf, title="Dune", maker="Frank Herbert")
    second = Collection.objects.create(owner=people["robin"], name="Audiobooks", type=shelf.type)
    spoken = Item.objects.create(collection=second, data={"format": "Audiobook"}, **HOBBIT)
    hidden = Collection.objects.create(owner=people["sam"], name="Sam's", type=shelf.type)
    Item.objects.create(collection=hidden, **HOBBIT)
    client.force_login(people["robin"])
    assert set(_editions(client, shelf)) == {book, ebook, spoken}
    assert set(_editions(client, second)) == {book, ebook, spoken}
    assert set(_editions(client, shelf, only="Ebook")) == {book, ebook, spoken}
    assert list(_editions(client, shelf, q="dune")) == []


def test_a_public_page_compares_only_what_is_on_it(client, people, shelf, book):
    second = Collection.objects.create(owner=people["robin"], name="Secret shelf", type=shelf.type)
    Item.objects.create(collection=second, **HOBBIT)
    shelf.public_token = "a-public-token"
    shelf.save()
    url = reverse("public", args=[shelf.public_token])
    assert "editions" not in client.get(url).context["views"]
    page = client.get(url, {"view": "editions"})
    assert list(page.context["page"]) == [] and "Secret shelf" not in page.text
    page = client.get(reverse("public_item", args=[shelf.public_token, book.pk]))
    assert "Secret shelf" not in page.text and "Add another edition" not in page.text


def test_a_view_that_a_collection_lacks_is_not_carried_into_it(client, people, shelf, book, ebook, films):
    client.force_login(people["robin"])
    _editions(client, shelf)
    assert client.get(reverse("collection", args=[films.pk])).context["view"] == "covers"
    assert client.get(reverse("collection", args=[shelf.pk])).context["view"] == "editions"


def test_another_edition_starts_with_what_they_share(client, people, shelf, ebook, films):
    client.force_login(people["robin"])
    form = client.get(reverse("item_new", args=[shelf.pk]), {"like": ebook.pk}).context["form"]
    assert (form["title"].value(), form["maker"].value()) == ("Hobbit", "J.R.R. Tolkien")
    assert form["data_summary"].value() == "There and back."
    assert not form["data_format"].value() and not form["data_file"].value()
    assert not client.get(reverse("item_new", args=[films.pk]), {"like": ebook.pk}).context["form"]["title"].value()


def test_another_edition_of_something_hidden_is_not_found(client, people, shelf, book):
    mine = Collection.objects.create(owner=people["sam"], name="Sam's", type=shelf.type)
    client.force_login(people["sam"])
    assert client.get(reverse("item_new", args=[mine.pk]), {"like": book.pk}).status_code == 404


def test_putting_editions_together_and_apart(client, people, shelf, book):
    german = Item.objects.create(collection=shelf, title="Der kleine Hobbit", maker=book.maker)
    client.force_login(people["robin"])
    page = client.get(reverse("item", args=[german.pk]))
    assert page.context["editions"] == [] and page.context["could_be_same"] == [book]
    client.post(reverse("item_same", args=[german.pk]), {"other": book.pk})
    page = client.get(reverse("item", args=[german.pk]))
    assert page.context["editions"] == [book] and page.context["others"] == []
    book.refresh_from_db()
    book.title = "The Hobbit, or There and Back Again"
    book.save()
    assert client.get(reverse("item", args=[book.pk])).context["editions"] == [german]
    client.post(reverse("item_same", args=[german.pk]), {"apart": "1"})
    assert client.get(reverse("item", args=[book.pk])).context["editions"] == []


def test_nothing_is_put_together_with_what_one_cannot_see(client, people, shelf, book, films):
    mine = Collection.objects.create(owner=people["sam"], name="Sam's", type=shelf.type)
    other = Item.objects.create(collection=mine, title="Hobbit?", maker=book.maker)
    client.force_login(people["sam"])
    assert client.post(reverse("item_same", args=[other.pk]), {"other": book.pk}).status_code == 404
    client.force_login(people["robin"])
    film = Item.objects.create(collection=films, title="The Hobbit", maker="Peter Jackson")
    assert client.post(reverse("item_same", args=[book.pk]), {"other": film.pk}).status_code == 404
    assert client.post(reverse("item_same", args=[book.pk]), {"other": "x"}).status_code == 404


def test_details_for_one_format_say_so(client, people, shelf, book, ebook):
    client.force_login(people["robin"])
    page = client.get(reverse("item_edit", args=[book.pk])).text
    assert 'data-only="Audiobook"' in page and 'data-only="Ebook,Audiobook"' in page
    # What is filled in stays in sight, whatever the format says.
    assert 'data-only="Ebook,Audiobook"' not in client.get(reverse("item_edit", args=[ebook.pk])).text
