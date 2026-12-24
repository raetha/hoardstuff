"""Short tasks over the page they were started from: what popup.js gets instead of a whole page."""

from datetime import date

import pytest
from django.urls import reverse

from hoardstuff.inventory.models import Item
from hoardstuff.lending.models import Loan
from hoardstuff.lookup import Candidate
from hoardstuff.wishes.models import Wish, WishList

POPUP = {"X-Popup": "1"}
DONE = "X-Popup-Done"

pytestmark = pytest.mark.django_db


@pytest.fixture
def dune(shelf):
    return Item.objects.create(collection=shelf, title="Dune")


@pytest.fixture
def robin(client, people):
    client.force_login(people["robin"])
    return client


def test_page_leaves_out_what_is_around_it_only_for_a_popup(robin, dune):
    url = reverse("item_lend", args=[dune.pk])
    whole, popup = robin.get(url), robin.get(url, headers=POPUP)
    assert whole.text.startswith("<!doctype html>") and 'class="bar"' in whole.text and "popup.js" in whole.text
    assert popup.text.strip().startswith('<main id="main"') and popup.text.strip().endswith("</main>")
    assert "<h1>Lend it</h1>" in whole.text and "<h1>Lend it</h1>" in popup.text


def test_end_of_a_task_is_told_instead_of_shown(robin, dune):
    given = {"name": "Kim", "lent_on": date.today().isoformat(), "copies": "1"}
    answer = robin.post(reverse("item_lend", args=[dune.pk]), given, headers=POPUP)
    assert answer.status_code == 200 and answer[DONE] == reverse("item", args=[dune.pk])
    assert "Dune is lent to Kim." in answer.text and "<main" not in answer.text
    assert Loan.objects.get().name == "Kim"
    # It was said, so the next page doesn't say it again.
    assert "is lent to Kim." not in robin.get(reverse("item", args=[dune.pk])).text


def test_refused_form_comes_back(robin, shelf):
    answer = robin.post(reverse("item_new", args=[shelf.pk]), {"save": "1", "title": ""}, headers=POPUP)
    assert DONE not in answer and "Some fields need another look." in answer.text
    assert 'name="another"' not in answer.text


def test_adding_says_what_was_added_with_its_spine(robin, shelf):
    signed = Candidate("Dune", "", source_id="").signed
    for name, more in (("item_quick_add", {}), ("item_new", {"save": "1", "title": "Dune", "copies": "1"})):
        answer = robin.post(reverse(name, args=[shelf.pk]), {"candidate": signed, **more}, headers=POPUP)
        assert DONE in answer and "added." in answer.text and "<template>" in answer.text
    assert shelf.items.count() == 2


def test_second_edition_comes_from_the_same_answers(robin, shelf, web):
    found = {
        "numFound": 1,
        "docs": [{"key": "/works/OL1W", "title": "The Hobbit", "author_name": ["J. R. R. Tolkien"]}],
    }
    entries = [
        {
            "key": f"/books/OL{n}M",
            "title": "The Hobbit",
            "publishers": [f"Publisher {n}"],
            "publish_date": f"{1990 + n}",
        }
        for n in range(1, 4)
    ]
    web.answers |= {"search.json": found, "/works/OL1W/editions.json": {"size": 3, "entries": entries}}
    page = reverse("item_find", args=[shelf.pk])
    work = robin.get(page, {"q": "the hobbit"}, headers=POPUP).context["result"].candidates[0]
    editions = robin.get(page, {"editions": work.signed}, headers=POPUP).context["result"].candidates
    assert len(editions) == 3
    robin.post(reverse("item_quick_add", args=[shelf.pk]), {"candidate": editions[0].signed}, headers=POPUP)
    before = len(web.asked)
    robin.post(reverse("item_quick_add", args=[shelf.pk]), {"candidate": editions[1].signed}, headers=POPUP)
    new = [address for address, _ in web.asked[before:]]
    again = robin.get(page, {"editions": work.signed}, headers=POPUP).context["result"].candidates
    assert not any("search.json" in address or "editions.json" in address for address in new)
    assert [bool(edition.owned) for edition in again] == [True, True, False] and shelf.items.count() == 2


def test_search_in_a_popup_is_only_the_search(robin, shelf):
    page = robin.get(reverse("item_find", args=[shelf.pk]), headers=POPUP)
    assert "auto-add" not in page.text and 'id="again"' in page.text


def test_signing_in_is_not_the_end_of_a_task(client, dune):
    url = reverse("item_lend", args=[dune.pk])
    for answer in (client.post(url, headers=POPUP), client.get(url, headers=POPUP)):
        assert answer.status_code == 302 and "login" in answer.url


def test_a_popup_leaves_what_signing_in_has_to_say_to_the_page_itself(client, dune):
    door = client.post(reverse("item_lend", args=[dune.pk]), headers=POPUP).url
    assert "You were signed out" not in client.get(door, headers=POPUP).text
    assert "You were signed out" in client.get(door).text


def test_choosing_a_wish_list_leads_on_to_the_form(robin, people):
    start = reverse("wish_start")
    answer = robin.post(f"{start}?title=Dune", {"name": "Christmas"}, headers=POPUP)
    found = WishList.objects.get(owner=people["robin"])
    form = reverse("wish_new", args=[found.pk])
    assert answer.status_code == 302 and answer.url == f"{form}?title=Dune"
    # With one list there is nothing to choose.
    assert robin.get(f"{start}?title=Dune", headers=POPUP).url == f"{form}?title=Dune"


def test_problem_found_on_the_way_is_told(robin, dune):
    Loan.objects.create(item=dune, name="Kim", lent_on=date.today())
    answer = robin.get(reverse("item_lend", args=[dune.pk]), headers=POPUP)
    assert answer[DONE] == reverse("item", args=[dune.pk]) and 'class="error"' in answer.text


def test_wish_from_the_results(robin, people):
    found = WishList.objects.create(owner=people["robin"], name="Christmas")
    signed = Candidate("Dune", "", source_id="").signed
    answer = robin.post(reverse("wish_add", args=[found.pk]), {"type": "books", "candidate": signed}, headers=POPUP)
    assert DONE in answer and "Dune is on Christmas." in answer.text and Wish.objects.count() == 1


def test_choosing_where_things_go_keeps_the_search(robin, shelf):
    page = robin.get(reverse("item_find", args=[shelf.pk]), {"title": "Dune", "where": "", "whose": ""})
    assert page.context["searched"] == [("q", ""), ("title", "Dune")]
