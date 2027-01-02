"""Undoing what isn't a column of a thing: its files, codes, loans and spine, and what is on a wish list."""

from datetime import timedelta

import pytest
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from hoardstuff import siteconfig
from hoardstuff.files import keeping
from hoardstuff.files.models import Attachment, StoredFile
from hoardstuff.inventory import covers, history, spines
from hoardstuff.inventory.models import Action, Item, OldPicture, Tag
from hoardstuff.lending.models import BorrowRequest, Loan
from hoardstuff.wishes.models import Gift, Wish, WishLink, WishList

from .test_undo import fresh, says, undo

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def shared(shelf, people):
    """Robin's books, which Sam looks at and Alex manages."""
    shelf.memberships.create(user=people["sam"], role="viewer")
    shelf.memberships.create(user=people["alex"], role="manager")
    return shelf


def attach(client, item, name="receipt.pdf", content=b"%PDF-1.7\nOne\n%%EOF", **more):
    given = {"what": "receipt", "file": SimpleUploadedFile(name, content), **more}
    return client.post(reverse("file_add", args=[item.pk]), given, follow=True)


def remove(client, item, one):
    return client.post(reverse("file_change", args=[item.pk, one.pk]), {"remove": 1}, follow=True)


def lend(client, item, name="Jo", **more):
    given = {"name": name, "lent_on": timezone.localdate(), **more}
    return client.post(reverse("item_lend", args=[item.pk]), given, follow=True)


def long_ago(rows) -> None:
    rows.update(dropped_at=timezone.now() - timedelta(days=31))


# ---- files


def test_a_removed_receipt_comes_back(robin, book):
    attach(robin, book)
    [one] = book.attachments.all()
    path = keeping.path(one.file.name)
    page = remove(robin, book, one)
    assert "File removed." in says(page) and "undo" in page.text
    assert not book.attachments.exists() and robin.get(one.href).status_code == 404
    assert "Receipt: receipt.pdf" in robin.get(reverse("item_history", args=[book.pk])).text

    assert "Undone." in says(undo(robin))
    assert [found.pk for found in book.attachments.all()] == [one.pk]
    assert robin.get(one.href).status_code == 200
    undo(robin)  # which is redoing it
    assert not book.attachments.exists() and default_storage.exists(path)


def test_an_added_or_shared_file_is_undone(robin, book, shared):
    attach(robin, book)
    [one] = book.attachments.all()
    robin.post(reverse("file_change", args=[book.pk, one.pk]), {"shared": "1"})
    undo(robin)
    one.refresh_from_db()
    assert not one.shared
    undo(robin, Action.objects.filter(kind="files").last())
    assert not book.attachments.exists()


def test_a_removed_file_goes_after_a_while(robin, book, django_capture_on_commit_callbacks):
    attach(robin, book)
    [one] = book.attachments.all()
    path = keeping.path(one.file.name)
    remove(robin, book, one)
    gone = Action.objects.first()
    history.forget()
    assert default_storage.exists(path)
    long_ago(Attachment.everything.all())
    with django_capture_on_commit_callbacks(execute=True):
        history.forget()
    assert not StoredFile.objects.exists() and not default_storage.exists(path)
    assert "gone for good" in says(undo(robin, gone))
    assert Action.objects.get(pk=gone.pk).can_undo


def test_a_removed_file_makes_way_for_another(robin, book, monkeypatch):
    attach(robin, book, content=b"%PDF-1.7\n" + b"a" * 600 + b"\n%%EOF")
    monkeypatch.setattr(keeping, "room", lambda: 1000)
    second = {"name": "other.pdf", "content": b"%PDF-1.7\n" + b"b" * 600 + b"\n%%EOF"}
    assert "Remove some first" in attach(robin, book, **second).text
    [one] = book.attachments.all()
    remove(robin, book, one)
    attach(robin, book, **second)
    assert [found.title for found in Attachment.everything.all()] == ["other.pdf"]
    assert StoredFile.objects.count() == 1


def test_the_same_file_can_be_added_again_after_it_was_removed(robin, book):
    attach(robin, book)
    [one] = book.attachments.all()
    remove(robin, book, one)
    gone = Action.objects.first()
    assert "File added." in says(attach(robin, book, name="again.pdf"))
    assert [found.title for found in Attachment.everything.all()] == ["again.pdf"]
    assert "changed again since" in says(undo(robin, gone))


# ---- codes


def test_a_code_goes_on_and_off_and_back(robin, book, shelf):
    other = Item.objects.create(collection=shelf, title="Dune")
    page = reverse("item_tags", args=[book.pk])
    assert "0007 is on" in says(robin.post(page, {"code": "0007"}, follow=True))
    undo(robin)
    assert not Tag.objects.exists()
    undo(robin)
    robin.post(page, {"remove": Tag.objects.get().pk})
    off = Action.objects.first()
    undo(robin)
    assert [str(tag) for tag in book.tags.all()] == ["0007"]

    # It moves to another thing, and undoing that gives it back.
    robin.post(reverse("item_tags", args=[other.pk]), {"code": "0007", "instead": 1})
    assert other.tags.exists() and not book.tags.exists()
    undo(robin)
    assert book.tags.exists() and not other.tags.exists()

    robin.post(page, {"remove": Tag.objects.get().pk})
    off = Action.objects.first()
    robin.post(reverse("item_tags", args=[other.pk]), {"code": "0007"})
    assert "on something else now" in says(undo(robin, off))
    assert other.tags.exists() and not book.tags.exists()


def test_a_copy_set_apart_for_a_code_is_counted_with_the_others_again(robin, book):
    Item.objects.filter(pk=book.pk).update(copies=3)
    robin.post(reverse("item_tags", args=[book.pk]), {"code": "0007", "which": "one"})
    assert Item.objects.count() == 2
    undo(robin)
    assert Item.objects.get().copies == 3 and not Tag.objects.exists()


# ---- loans


def test_every_change_to_a_loan_is_undone(robin, book):
    lend(robin, book, note="For the train")
    loan = Loan.objects.get()
    assert "Undone." in says(undo(robin))
    assert not Loan.objects.exists()
    undo(robin)
    assert Loan.objects.get().pk == loan.pk and Loan.objects.get().note == "For the train"

    robin.post(reverse("loan_back", args=[loan.pk]))
    assert Loan.objects.get().returned_on
    undo(robin)
    assert not Loan.objects.get().returned_on

    robin.post(reverse("loan_delete", args=[loan.pk]))
    undo(robin)
    found = Loan.objects.get()
    assert (found.name, found.lent_on, found.note) == ("Jo", loan.lent_on, loan.note)


def test_a_thing_is_not_lent_twice_by_undoing(robin, book):
    lend(robin, book)
    robin.post(reverse("loan_back", args=[Loan.objects.get().pk]))
    back = Action.objects.first()
    lend(robin, book, name="Kim")
    assert "lent to someone else now" in says(undo(robin, back))
    assert Loan.objects.filter(returned_on=None).count() == 1


def test_undoing_a_yes_or_no_leaves_the_question(robin, people, book, shared):
    asked = BorrowRequest.objects.create(item=book, user=people["sam"], message="Please?")
    for answer in ("yes", "no"):
        robin.post(reverse("request_answer", args=[asked.pk]), {answer: 1, "reply": "Well"})
        asked.refresh_from_db()
        assert asked.answer == answer
        undo(robin)
        asked.refresh_from_db()
        assert (asked.answer, asked.reply, Loan.objects.count()) == ("", "", 0)


def test_who_hears_of_a_loan_in_the_history(client, robin, people, book, shared):
    BorrowRequest.objects.create(item=book, user=people["sam"])
    lend(robin, book, name="Aunt Jo")
    action = reverse("change", args=[Action.objects.first().pk])
    assert "Aunt Jo" in robin.get(action).text
    client.force_login(people["alex"])  # who manages it
    assert "Aunt Jo" in client.get(action).text
    client.force_login(people["sam"])
    assert client.get(action).status_code == 404
    assert client.post(reverse("undo", args=[Action.objects.first().pk])).status_code == 404


def test_loans_that_are_off_stay_as_they_are(robin, book):
    lend(robin, book)
    action = Action.objects.first()
    siteconfig.save("loans", "")
    assert "Changed a loan" not in robin.get(reverse("changes")).text
    assert "Jo" not in robin.get(reverse("item_history", args=[book.pk])).text
    assert "Nothing changed" in says(undo(robin, action))
    assert Loan.objects.exists()


# ---- spines


def test_a_spine_comes_back(robin, book, django_capture_on_commit_callbacks):
    with history.doing(book.added_by, Action.Kind.PICTURE, book):
        spines.keep(book, Image.new("RGB", (40, 400), "red"), own=True)
    first = fresh(book).spine
    robin.post(reverse("item_spine", args=[book.pk]), {"remove": 1})
    assert not fresh(book).spine and default_storage.exists(covers.path(first))
    assert "Its spine on the shelf" in robin.get(reverse("item_history", args=[book.pk])).text
    undo(robin)
    assert fresh(book).spine == first and fresh(book).spine_own and not OldPicture.objects.exists()
    assert default_storage.exists(covers.path(first))

    undo(robin)
    gone = Action.objects.first()
    long_ago(OldPicture.objects.all())
    with django_capture_on_commit_callbacks(execute=True):
        history.forget()
    assert not default_storage.exists(covers.path(first))
    undo(robin, gone)
    assert not fresh(book).spine


def test_a_deleted_thing_takes_its_old_spines_along(people, book, django_capture_on_commit_callbacks):
    with history.doing(people["robin"], Action.Kind.PICTURE, book):
        spines.keep(book, Image.new("RGB", (40, 400), "red"), own=True)
        first = book.spine
        spines.keep(book, Image.new("RGB", (40, 400), "blue"), own=True)
    with django_capture_on_commit_callbacks(execute=True):
        book.delete()
    assert not OldPicture.objects.exists() and not default_storage.exists(covers.path(first))


# ---- wish lists


@pytest.fixture
def xmas(people):
    return WishList.objects.create(owner=people["robin"], name="Christmas")


@pytest.fixture
def dune(xmas, shelf):
    return Wish.objects.create(list=xmas, type=shelf.type, title="Dune", maker="Frank Herbert")


def test_a_removed_wish_comes_back_with_its_links_and_gifts(client, robin, people, xmas, dune):
    WishLink.objects.create(wish=dune, url="https://shop.example/dune", price=12)
    Gift.objects.create(wish=dune, person=people["sam"])
    xmas.memberships.create(user=people["sam"])
    page = robin.post(reverse("wish_delete", args=[xmas.pk, dune.pk]), follow=True)
    assert "Dune removed." in says(page) and not xmas.wishes.exists()
    for address in (reverse("changes"), reverse("change", args=[Action.objects.first().pk])):
        text = robin.get(address).text
        assert "Dune" in text and "gift" not in text.lower() and "sam" not in text.lower()

    answer = undo(robin)
    assert "Undone." in says(answer) and "gift" not in says(answer)
    assert xmas.wishes.get().links.get().price == 12
    client.force_login(people["sam"])
    assert "Dune" in client.get(reverse("wish_list", args=[xmas.pk])).text and Gift.objects.exists()
    assert client.get(reverse("change", args=[Action.objects.last().pk])).status_code == 404


def test_a_new_wish_is_undone_and_done_again(robin, xmas):
    form = {"title": "Wool socks", "count": 1}
    assert "Wool socks is on Christmas" in says(robin.post(reverse("wish_new", args=[xmas.pk]), form, follow=True))
    undo(robin)
    assert not xmas.wishes.exists()
    undo(robin)
    assert xmas.wishes.get().title == "Wool socks"


def test_an_edited_wish_is_as_it_was(robin, xmas, dune, picture):
    page = reverse("wish_edit", args=[xmas.pk, dune.pk])

    def edit(**more):
        form = {"title": "Dune", "maker": "Frank Herbert", "type": dune.type_id, "count": 1, **more}
        return robin.post(page, form, follow=True)

    def image(color):
        return SimpleUploadedFile("one.png", picture(color))

    edit(cover_file=image((200, 0, 0)))
    first = xmas.wishes.get().cover
    edit(title="Dune Messiah", count=2, cover_file=image((0, 0, 200)))
    second = xmas.wishes.get().cover
    undo(robin)
    found = xmas.wishes.get()
    assert (found.title, found.count, found.cover) == ("Dune", 1, first)
    assert default_storage.exists(covers.path(first)) and default_storage.exists(covers.path(second))
    assert [old.name for old in OldPicture.objects.all()] == [second]


def test_getting_a_wish_is_undone_on_both_sides(robin, shelf, xmas, dune):
    robin.post(reverse("wish_got", args=[xmas.pk, dune.pk]), {"to": shelf.pk})
    assert Item.objects.filter(title="Dune").exists() and Wish.objects.get().got_at
    undo(robin)
    assert not Item.objects.filter(title="Dune").exists() and not Wish.objects.get().got_at


def test_a_shop_link_comes_back(robin, xmas, dune):
    link = WishLink.objects.create(wish=dune, url="https://shop.example/dune", shop="Shop", price="12.50")
    robin.post(reverse("wish_links", args=[xmas.pk, dune.pk]), {"remove": link.pk})
    assert not dune.links.exists()
    undo(robin)
    assert (dune.links.get().url, str(dune.links.get().price)) == ("https://shop.example/dune", "12.50")


def test_a_removed_wish_goes_after_a_while(robin, xmas, dune):
    robin.post(reverse("wish_delete", args=[xmas.pk, dune.pk]))
    long_ago(Wish.everything.all())
    history.forget()
    assert not Wish.everything.exists()
    assert "gone from its wish list for good" in says(undo(robin))


def test_wish_lists_that_are_off_stay_as_they_are(robin, xmas, dune):
    robin.post(reverse("wish_delete", args=[xmas.pk, dune.pk]), follow=True)
    action = Action.objects.first()
    siteconfig.save("wish_lists", "")
    assert "Dune" not in robin.get(reverse("changes")).text
    assert "Nothing changed" in says(undo(robin, action))
    assert not Wish.objects.exists()
