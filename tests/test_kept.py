"""Answers that stay in memory until something in the database changes."""

import pytest
from django.db import connection, transaction
from django.urls import reverse

from hoardstuff import kept, siteconfig
from hoardstuff.inventory import things
from hoardstuff.inventory.models import Collection, CollectionType, Item


@pytest.fixture
def real(transactional_db, monkeypatch):
    """Without the surroundings of other tests: changes are saved, and noticed, as they are on a server."""
    monkeypatch.undo()
    kept.watch(connection)
    kept.clear()


@pytest.fixture
def counted():
    """A question about the settings, and how often it was really asked."""
    asked = []

    @kept.until_changed(most=2)
    def names(which):
        asked.append(which)
        return siteconfig.saved().get(which)

    names.asked = asked
    yield names
    kept._all.remove(names)


def test_the_same_question_is_answered_once_until_something_changes(real, counted):
    assert [counted("site_name"), counted("site_name")] == [None, None]
    assert counted.asked == ["site_name"]
    siteconfig.save("site_name", "Ours")
    assert [counted("site_name"), counted("site_name")] == ["Ours", "Ours"]
    assert len(counted.asked) == 2


@pytest.mark.parametrize("change", ["update", "delete", "bulk", "raw"])
def test_every_way_of_writing_counts(real, counted, change):
    siteconfig.save("site_name", "Ours")
    counted("site_name")
    rows = siteconfig.models.Setting.objects
    if change == "update":
        rows.update(value="New")
    elif change == "delete":
        rows.all().delete()
    elif change == "bulk":
        rows.bulk_update([siteconfig.models.Setting(pk=row.pk, value="New") for row in rows.all()], ["value"])
    else:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE siteconfig_setting SET value = %s", ["New"])
    assert counted("site_name") == (None if change == "delete" else "New")


def test_nothing_is_kept_of_changes_that_may_never_come(real, counted):
    assert counted("site_name") is None
    with transaction.atomic():
        siteconfig.save("site_name", "Ours")
        assert counted("site_name") == "Ours"  # for whoever is making it
        transaction.set_rollback(True)
    assert counted("site_name") is None


def test_another_process_is_noticed(real, counted, settings):
    counted("site_name")
    (settings.DATA_DIR / kept.FILE).write_text("from somewhere else")
    counted("site_name")
    assert len(counted.asked) == 2


def test_nothing_is_kept_when_changes_cannot_be_told(real, counted, settings, tmp_path):
    settings.DATA_DIR = tmp_path / "gone"
    try:
        assert [counted("site_name"), counted("site_name")] == [None, None]
        assert len(counted.asked) == 2
    finally:
        for one in kept._all:
            one.off = False


def test_only_so_many_answers_stay(real, counted):
    for which in ("a", "b", "c", "a"):
        counted(which)
    assert counted.asked == ["a", "b", "c", "a"] and len(counted._found) == 2


def test_looking_around_changes_nothing(client, people, book):
    client.force_login(people["robin"])
    client.get(reverse("search"))
    before = things.seen_by(people["robin"])
    for page in ("home", "search", "statistics"):
        client.get(reverse(page))
    assert things.seen_by(people["robin"]) is before


def test_what_is_no_longer_shared_is_gone_at_once(client, people, shelf, book):
    share = shelf.memberships.create(user=people["sam"], role="viewer")
    client.force_login(people["sam"])
    assert "The Hobbit" in client.get(reverse("search")).text
    share.delete()
    assert "The Hobbit" not in client.get(reverse("search")).text
    assert client.get(reverse("collection", args=[shelf.pk])).status_code == 404


def test_each_person_gets_their_own(people, shelf, book):
    kind = CollectionType.objects.get(slug="books")
    Item.objects.create(
        collection=Collection.objects.create(owner=people["sam"], name="Sam's", type=kind), title="Emma"
    )
    assert [thing.title for thing in things.seen_by(people["sam"]).things] == ["Emma"]
    assert [thing.title for thing in things.seen_by(people["robin"]).things] == ["The Hobbit"]


def test_a_cover_takes_few_questions(client, people, book, picture, django_assert_max_num_queries):
    from hoardstuff.inventory import covers

    covers.show(book, covers.add(book, covers.read(picture())))
    book.save()
    page = reverse("item_cover", args=[book.pk, book.cover])
    client.force_login(people["robin"])
    client.get(page)
    with django_assert_max_num_queries(4):  # who asks takes three of them
        assert client.get(page).status_code == 200
    client.force_login(people["sam"])
    assert client.get(page).status_code == 404
