"""Turning off loans, wish lists and lists: everything of them is hidden, and nothing of it is changed."""

from datetime import timedelta

import pytest
from django.urls import get_resolver, reverse
from django.utils import timezone

from hoardstuff import extras, jobs, siteconfig
from hoardstuff.accounts import two_step
from hoardstuff.bundles.models import Bundle
from hoardstuff.exporting.gather import Export
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.jobs.models import Job
from hoardstuff.lending.models import BorrowRequest, Loan
from hoardstuff.lists.models import ThingList
from hoardstuff.market import catalog
from hoardstuff.notices.models import Muted
from hoardstuff.packages import checking, installed
from hoardstuff.wishes.models import Gift, Wish, WishList


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(installed, "data", lambda: tmp_path)


@pytest.fixture
def alex(client, people, monkeypatch):
    """A browser of whoever runs the server, who showed just now that it's them."""
    monkeypatch.setattr(two_step, "confirmed", lambda request: True)
    client.force_login(people["alex"])
    return client


@pytest.fixture
def dune(people):
    shelf = Collection.objects.create(name="Books", owner=people["alex"], type=CollectionType.objects.get(slug="books"))
    return Item.objects.create(collection=shelf, title="Dune", maker="Frank Herbert")


def turn(client, key, do):
    return client.post(reverse("package_change", args=[key]), {"do": do}, follow=True)


def page(client, name, *args) -> str:
    return client.get(reverse(name, args=args)).content.decode()


def test_the_names_are_the_same_everywhere():
    assert set(extras.APPS) == set(checking.TAKEN) == set(extras.every())
    names = get_resolver().reverse_dict
    for key, extra in extras.every().items():
        assert extra.key == key and extra.option.default == "true"
        assert all(name in names for name in {extra.page, *extra.pages})


@pytest.mark.parametrize("key", extras.APPS)
def test_turning_one_off_hides_it_and_closes_its_pages(alex, dune, key):
    extra = extras.every()[key]
    link = f'href="{reverse(extra.page)}"'
    assert link in page(alex, "home")
    said = turn(alex, key, "off").content.decode()
    assert "is turned off" in said
    assert link not in page(alex, "home")
    closed = alex.get(reverse(extra.page))
    assert closed.status_code == 404 and str(extra.is_off) in closed.content.decode()
    for name, args in (("item", [dune.pk]), ("collection", [dune.collection_id]), ("search", []), ("home_arrange", [])):
        assert alex.get(reverse(name, args=args)).status_code == 200
    turn(alex, key, "on")
    assert link in page(alex, "home") and alex.get(reverse(extra.page)).status_code == 200


def test_the_container_can_decide(alex, monkeypatch):
    monkeypatch.setenv("HOARDSTUFF_LOANS", "false")
    siteconfig.save("site_name", "Ours")  # anything that makes the settings be read again
    assert not extras.is_on("loans")
    said = page(alex, "package", "loans")
    assert "HOARDSTUFF_LOANS" in said and 'value="on"' not in said
    turn(alex, "loans", "on")
    assert not extras.is_on("loans")


def test_it_cant_be_removed_and_only_an_administrator_turns_it_off(alex, client, people):
    turn(alex, "loans", "remove")
    assert extras.is_on("loans")
    client.force_login(people["robin"])
    assert client.post(reverse("package_change", args=["loans"]), {"do": "off"}).status_code == 403


def test_loans_are_hidden_and_reminders_wait(alex, dune, people, outbox, monkeypatch):
    monkeypatch.setattr("hoardstuff.notices.reminding.MORNING", 0)
    past = timezone.localdate() - timedelta(days=9)
    Loan.objects.create(item=dune, borrower=people["sam"], lent_on=past, due_on=past)
    BorrowRequest.objects.create(item=dune, user=people["robin"])
    told = page(alex, "package", "loans")
    assert "1 loan is open." in told and "1 request to borrow waits" in told and "Sam" not in told
    assert "Sam" in page(alex, "item", dune.pk) and "should be back" in page(alex, "home")

    turn(alex, "loans", "off")
    assert "Sam" not in page(alex, "item", dune.pk) and "Lend it" not in page(alex, "item", dune.pk)
    assert "should be back" not in page(alex, "home") and "On loan" not in page(alex, "home")
    assert "Lent" not in page(alex, "search") and "Lent" not in page(alex, "collection", dune.collection_id)
    assert "loans" not in page(alex, "home_arrange").partition('class="arrange"')[2].partition("</ol>")[0]
    assert "borrow something of yours" not in page(alex, "account")
    jobs.run_due()
    assert not outbox
    assert Loan.objects.get().late_for is None
    # Whoever exports everything still gets what they wrote down.
    assert Export(people["alex"], [dune.collection], whole=True).document["collections"][0]["items"][0]["loans"]

    turn(alex, "loans", "on")
    assert "Sam" in page(alex, "item", dune.pk)
    Job.objects.all().delete()
    jobs.run_due()
    assert any("Dune" in message.subject for message in outbox)


def test_what_someone_chose_about_loans_is_kept(alex, people, outbox):
    user = people["alex"]
    Muted.objects.create(user=user, kind="late")
    user.home = {"order": ["loans", "going", "lately"], "hidden": ["loans"]}
    user.save()
    turn(alex, "loans", "off")
    alex.post(reverse("account_emails"), {"emails": []})
    assert set(user.muted.values_list("kind", flat=True)) == {"late", "groups", "wanted"}
    alex.post(reverse("home_arrange"), {"part": ["lately", "going"], "show": ["lately"]})
    user.refresh_from_db()
    assert user.home == {"order": ["loans", "lately", "going", "plugin-round-years"], "hidden": ["going", "loans"]}


def test_wish_lists_are_hidden_and_their_links_stop(alex, client, dune, people):
    theirs = WishList.objects.create(owner=people["robin"], name="Birthday", public_token="t" * 32)
    mine = WishList.objects.create(owner=people["alex"], name="Christmas")
    Gift.objects.create(wish=Wish.objects.create(list=theirs, title="Scarf"), person=people["alex"])
    for title in ("Socks", "Hat"):
        Gift.objects.create(wish=Wish.objects.create(list=mine, title=title), person=people["robin"])
    told = page(alex, "package", "wish-lists")
    assert "2 wish lists." in told and "1 has a public link." in told
    # Never how many there are on their own, only that those are left out.
    assert "1 thing is marked as a gift." in told and "stay a surprise" in told
    Gift.objects.filter(wish__list=mine).delete()
    assert page(alex, "package", "wish-lists").count("stay a surprise") == 1

    link = reverse("public_wishes", args=[theirs.public_token])
    turn(alex, "wish-lists", "off")
    assert alex.get(link).status_code == 404
    client.logout()
    answer = client.get(link)
    assert answer.status_code == 404 and "turned off" not in answer.content.decode()
    client.force_login(people["alex"])
    turn(alex, "wish-lists", "on")
    client.logout()
    assert client.get(link).status_code == 200


def test_nothing_leads_to_a_wish_list_that_is_off(people, dune):
    from hoardstuff.inventory import missing
    from hoardstuff.lookup import Member

    lacked = Member("Dune Messiah", number="2")
    assert "wishes" in missing.to_wish(dune.collection, lacked)
    extras.turn("wish-lists", False)
    assert missing.to_wish(dune.collection, lacked) == ""


def test_lists_are_hidden_and_come_back(alex, dune, people):
    best = ThingList.objects.create(owner=people["alex"], name="Best of 2026", public_token="t" * 32)
    best.entries.create(item=dune)
    chosen = {"items": str(dune.pk), "asked": f"in={dune.collection_id}", "do": "change"}
    assert "1 list." in page(alex, "package", "lists")
    assert "Best of 2026" in page(alex, "item", dune.pk) and "Best of 2026" in page(alex, "search")

    turn(alex, "lists", "off")
    for name, args in (("item", [dune.pk]), ("search", [])):
        said = page(alex, name, *args)
        assert "Best of 2026" not in said and "Favorite" not in said and "to-list" not in said
    said = alex.post(reverse("several_change"), {"items": str(dune.pk), "asked": chosen["asked"]}).content.decode()
    assert "list_in" not in said and "How far you are" in said
    alex.post(reverse("several_change"), {**chosen, "list_in": "New one"})
    assert alex.post(reverse("item_lists", args=[dune.pk]), {"favorite": "1"}).status_code == 404
    assert alex.get(reverse("public_list", args=[best.public_token])).status_code == 404
    assert ThingList.objects.count() == 1 and best.entries.count() == 1

    turn(alex, "lists", "on")
    assert "Best of 2026" in page(alex, "item", dune.pk)
    assert alex.get(reverse("public_list", args=[best.public_token])).status_code == 200


def test_a_plugin_says_what_it_keeps(alex, people):
    shelf = Collection.objects.create(
        name="Cards", owner=people["alex"], type=CollectionType.objects.get(slug="card-games")
    )
    for name in ("Goblins", "Elves"):
        Bundle.objects.create(collection=shelf, plugin="decks", kind="deck", name=name)
    told = page(alex, "package", "decks")
    assert "Decks: 2" in told and "Goblins" not in told


def test_a_new_server_can_start_without_them(db):
    shown = {one.key for one in catalog.every()}
    catalog.choose(shown - {"loans", "lists"}, shown)
    assert [key for key in extras.APPS if extras.is_on(key)] == ["wish-lists"]
    assert not {*extras.APPS} & {*installed.choices()["off"]}  # those are for packages
