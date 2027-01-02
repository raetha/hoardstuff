"""Whose word a detail is: what the source says, what someone changed, the history of both, and pictures."""

import io
import time
from datetime import timedelta

import pytest
from django.core.files.storage import default_storage
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from hoardstuff import lookup, siteconfig
from hoardstuff.inventory import boxes, covers, details
from hoardstuff.inventory.models import Item, PersonalType
from hoardstuff.inventory.refresh import refresh, refresh_details
from hoardstuff.lookup import Candidate
from hoardstuff.lookup.series import _titles, plain_name


def _found(**more):
    data = {"pages": 412, "publisher": "Ace", "subjects": ["Deserts", "Science fiction"], **more.pop("data", {})}
    return Candidate("Dune", "openlibrary", source_id="OL1M", maker="Frank Herbert", year=1965, data=data, **more)


@pytest.fixture
def dune(shelf, people):
    item = Item(collection=shelf, added_by=people["robin"])
    details.take(item, _found())
    item.save()
    return item


@pytest.fixture
def says(monkeypatch):
    """Sets what the source answers from now on."""

    def answer(found):
        def again(*_):
            if isinstance(found, Exception):
                raise found
            return found

        monkeypatch.setattr(lookup, "again", again)

    return answer


def _edit(client, person, item, **changed):
    """Saves the edit form the way a browser does, with only these fields different."""
    client.force_login(person)
    url = reverse("item_edit", args=[item.pk])
    form = client.get(url).context["form"]
    sent = {field.html_name: field.value() for field in form if field.name != "cover_file"}
    sent = {name: value for name, value in sent.items() if value not in (None, False)}
    sent |= {"data_subjects": form["data_subjects"].value()} if "data_subjects" in form.fields else {}
    if isinstance(sent.get("data_subjects"), list):
        sent["data_subjects"] = ", ".join(sent["data_subjects"])
    answer = client.post(url, sent | changed)
    assert answer.status_code == 302, answer.context["form"].errors
    item.refresh_from_db()


def test_saving_the_form_unchanged_changes_nothing(client, people, dune):
    _edit(client, people["robin"], dune)
    assert dune.edited == [] and not dune.changes.exists()
    assert dune.data["subjects"] == ["Deserts", "Science fiction"]


def test_a_refresh_takes_over_what_is_new_but_never_someones_own_value(client, people, dune, says):
    _edit(client, people["robin"], dune, title="Dune, my copy", data_language="Klingon")
    assert dune.edited == ["data.language", "title"]

    says(_found(data={"pages": 420, "language": "English"}, series="Dune", series_number="1"))
    assert refresh(dune)
    dune.refresh_from_db()
    assert (dune.title, dune.data["pages"], dune.data["language"]) == ("Dune, my copy", 420, "Klingon")
    assert (dune.series, dune.series_number, dune.synced["title"]) == ("Dune", "1", "Dune")

    newest, mine = dune.changes.all()
    assert (newest.by, newest.source) == (None, "openlibrary")
    assert newest.values == {"series": [None, "Dune"], "series_number": [None, "1"], "data.pages": [412, 420]}
    assert mine.by == people["robin"] and mine.values["title"] == ["Dune", "Dune, my copy"]

    details.go_back(dune, ["title", "data.language", "maker"], by=people["robin"])
    dune.refresh_from_db()
    assert (dune.title, dune.data["language"], dune.edited) == ("Dune", "English", [])
    assert not refresh(dune)  # nothing new, so nothing in the history


def test_an_emptied_detail_stays_empty(client, people, dune, says):
    _edit(client, people["robin"], dune, data_publisher="")
    assert "publisher" not in dune.data and dune.edited == ["data.publisher"]
    says(_found())
    refresh(dune)
    dune.refresh_from_db()
    assert "publisher" not in dune.data


def test_typing_what_the_source_says_ends_the_own_value(client, people, dune):
    _edit(client, people["robin"], dune, data_pages="5")
    _edit(client, people["robin"], dune, data_pages="412")
    assert dune.edited == []


def test_what_a_source_stops_giving_stays(dune, says):
    says(Candidate("Dune", "openlibrary", source_id="OL1M", identifier="9780441013593"))
    assert refresh(dune)
    dune.refresh_from_db()
    assert dune.data["pages"] == 412 and dune.identifier == "9780441013593"
    says(_found(identifier="9780441172719"))  # another edition's: the one we have stays
    refresh(dune)
    dune.refresh_from_db()
    assert dune.identifier == "9780441013593"


def test_a_thing_typed_in_by_hand_keeps_its_words_when_it_gets_a_source(client, people, shelf):
    client.force_login(people["robin"])
    sent = {"save": "1", "title": "dune", "copies": "1", "data_pages": "400"}
    client.post(reverse("item_new", args=[shelf.pk]), sent)
    item = shelf.items.get()
    details.take(item, _found())
    assert (item.title, item.data["pages"], item.maker) == ("dune", 400, "Frank Herbert")
    assert item.synced["title"] == "Dune"


def test_what_a_list_and_the_source_both_say_is_nobodys_own(people, shelf):
    item = Item(collection=shelf, title="Dune", maker="F. Herbert", data={"pages": 412})
    details.save(item, before={}, by=people["robin"])
    assert item.edited == ["data.pages", "maker", "title"]
    details.take(item, _found())
    assert item.edited == ["maker"] and item.maker == "F. Herbert"
    details.take(item, _found(data={"pages": 420}))
    assert item.data["pages"] == 420


def test_another_source_replaces_what_only_the_first_one_said(dune):
    details.take(dune, Candidate("Dune", "googlebooks", source_id="x", data={"pages": 500}))
    assert dune.data == {"pages": 500} and dune.maker == ""


def test_details_are_checked_against_their_fields(shelf):
    PersonalType.objects.create(
        user=shelf.owner, type=shelf.type, fields=[{"key": "my-x", "label": "X", "kind": "text"}]
    )
    item = Item(collection=shelf)
    details.take(item, _found(data={"pages": "many", "format": "Scroll", "language": " x " * 400, "my-x": "y"}))
    assert set(item.data) == {"publisher", "subjects", "language"} and len(item.data["language"]) <= 500


@pytest.mark.parametrize(
    ("typed", "values"),
    [("a, b,, a", ["a", "b"]), ("Martin Luther King, Jr., Someone Else", ["Martin Luther King, Jr.", "Someone Else"])],
)
def test_values_between_commas(typed, values):
    assert details.split(typed) == values


def test_a_long_text_takes_no_time(shelf, people):
    """Finding patterns in a long gap can take minutes, in which nobody else gets a page."""
    gap = f"x{' ' * 200_000}x"
    box = Item.objects.create(collection=shelf, title="Box")
    started = time.perf_counter()
    assert details.split(gap) == [gap]
    assert plain_name(gap) == "x"
    assert [item.title for item in boxes.add_titles(box, gap, by=people["alex"])] == ["x"]
    assert time.perf_counter() - started < 5


@pytest.mark.parametrize(
    ("name", "plain"),
    [
        ("The Dune saga", "dune"),
        ("Dune  (Vol. 2) book series ", "dune"),
        ("Ms. Marvel (2014)", "msmarvel2014"),
        ("Ms. Marvel (2014) (Marvel Comics)", "msmarvel2014"),
        ("Dune (never closed", "duneneverclosed"),
        ("Series", "series"),
    ],
)
def test_a_series_by_any_name(name, plain):
    assert plain_name(name) == plain


@pytest.mark.parametrize(
    ("title", "found"),
    [
        ("Dune: A Novel", ["duneanovel", "dune", "novel"]),
        ("Alien - Director's Cut", ["aliendirectorscut", "alien"]),
        ("Dune: Messiah - Special Edition", ["dunemessiahspecialedition", "dune", "messiahspecialedition"]),
        ("Dune (Dune #1) [Hardcover]", ["dunedune1hardcover", "dune"]),
        ("Spider-Man: Blue", ["spidermanblue"]),
    ],
)
def test_what_a_title_may_be_called(title, found):
    assert _titles(title, "Dune") == found


# ---- the job


def _age(item, days=31):
    Item.objects.filter(pk=item.pk).update(checked_at=timezone.now() - timedelta(days=days))


def test_only_old_details_are_asked_for_again(dune, says):
    says(_found(data={"pages": 1}))
    refresh_details()
    dune.refresh_from_db()
    assert dune.data["pages"] == 412
    _age(dune)
    siteconfig.save("refresh_days", "0")
    refresh_details()
    dune.refresh_from_db()
    assert dune.data["pages"] == 412
    siteconfig.save("refresh_days", "30")
    refresh_details()
    dune.refresh_from_db()
    assert dune.data["pages"] == 1 and timezone.now() - dune.checked_at < timedelta(minutes=1)


def test_a_source_that_fails_is_left_alone_for_a_day(dune, says):
    _age(dune)
    says(lookup.SourceError("Open Library could not be reached."))
    refresh_details()
    says(_found(data={"pages": 1}))
    refresh_details()
    dune.refresh_from_db()
    assert dune.data["pages"] == 412 and dune.retry_at > timezone.now()


def test_one_thing_that_goes_wrong_does_not_stop_the_rest(dune, says):
    _age(dune)
    says(TypeError("a source's answer that nobody expected"))
    refresh_details()
    dune.refresh_from_db()
    assert dune.retry_at > timezone.now()


# ---- pictures


@pytest.fixture
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


def test_own_picture_stays_and_the_sources_comes_back(client, people, dune, says, picture, monkeypatch, media):
    red, blue = picture((200, 0, 0)), picture((0, 0, 200))
    monkeypatch.setattr(covers, "download", lambda url: red if "first" in url else blue)
    says(_found(cover_url="https://x.example/first.jpg"))
    refresh(dune)
    dune.refresh_from_db()
    assert dune.cover_color.startswith("#c")

    client.force_login(people["robin"])
    mine = covers.add(dune, covers.read(picture((0, 200, 0))), by=people["robin"])
    covers.choose(dune, mine)
    dune.save()
    says(_found(cover_url="https://x.example/second.jpg"))
    refresh(dune)
    dune.refresh_from_db()
    assert dune.cover == mine.name and dune.edited == ["cover"]
    assert dune.pictures.exclude(source_url="").count() == 1  # the first is gone

    details.go_back(dune, ["cover"], by=people["robin"])
    dune.refresh_from_db()
    assert dune.cover_color.startswith("#0000") and dune.edited == []
    assert dune.pictures.filter(pk=mine.pk).exists()


def test_a_removed_cover_stays_removed(dune, says, picture, monkeypatch, media):
    monkeypatch.setattr(covers, "download", lambda url: picture())
    says(_found(cover_url="https://x.example/first.jpg"))
    refresh(dune)
    dune.refresh_from_db()
    covers.drop(dune, dune.pictures.get())
    dune.save()
    says(_found(cover_url="https://x.example/second.jpg"))
    refresh(dune)
    dune.refresh_from_db()
    assert dune.cover == ""


def test_pictures_go_with_their_thing_and_say_nothing_about_where(dune, media, django_capture_on_commit_callbacks):
    out, photo = io.BytesIO(), Image.new("RGB", (3000, 2000), (9, 9, 9))
    exif = Image.Exif()
    exif.get_ifd(0x8825)[1] = "N"
    exif[0x010F] = "Camera"
    photo.save(out, "JPEG", exif=exif)
    kept = covers.add(dune, covers.read(out.getvalue()))
    assert (kept.width, kept.height) == (2000, 1333)
    with Image.open(default_storage.open(covers.path(kept.name))) as saved:
        assert not saved.getexif()
    with django_capture_on_commit_callbacks(execute=True):
        dune.delete()
    assert not any(default_storage.exists(covers.path(kept.name, size)) for size in covers.SIZES)


def test_other_pictures_are_not_on_the_public_page(client, people, dune, picture, media):
    other = covers.add(dune, covers.read(picture()))
    shelf = dune.collection
    shelf.public_token = "t"
    shelf.save()
    assert client.get(reverse("public_cover", args=["t", dune.pk, other.name])).status_code == 404
    client.force_login(people["robin"])
    for name in (other.name, other.name.replace(".jpg", "-m.jpg")):
        assert client.get(reverse("item_cover", args=[dune.pk, name])).status_code == 200
    assert client.get(reverse("item_cover", args=[dune.pk, "nothing.png"])).status_code == 404


# ---- the copy


def test_purchase_and_signature(client, people, dune):
    _edit(client, people["robin"], dune, store="Powell's", price="12.50", signed_by="Frank Herbert")
    assert (dune.store, str(dune.price), dune.signed) == ("Powell's", "12.50", True)
    assert dune.edited == []  # about the copy, not the book
    assert set(dune.changes.get().values) == {"store", "price", "signed", "signed_by"}
    assert client.get(reverse("search"), {"q": "powell"}).context["page"].paginator.count == 1


# ---- the pages


def test_changes_are_shown_beside_the_source_and_can_be_dropped(client, people, dune):
    _edit(client, people["robin"], dune, title="My Dune", data_pages="9")
    page = client.get(reverse("item", args=[dune.pk]))
    assert "Changed here" in page.text and len(page.context["own_values"]) == 2
    assert "Open Library says: Dune" in client.get(reverse("item_edit", args=[dune.pk])).text
    client.post(reverse("item_go_back", args=[dune.pk]), {"path": ["title", "data.pages", "nonsense"]})
    dune.refresh_from_db()
    assert (dune.title, dune.data["pages"], dune.edited) == ("Dune", 412, [])
    assert "Changed here" not in client.get(reverse("item", args=[dune.pk])).text


def test_an_earlier_value_can_be_put_back(client, people, dune, says):
    says(_found(data={"pages": 500, "language": "English"}))
    refresh(dune)
    client.force_login(people["robin"])
    page = client.get(reverse("item_history", args=[dune.pk]))
    assert "412" in page.text and "New from Open Library" in page.text
    change = dune.changes.get()
    restore = reverse("item_restore", args=[dune.pk])
    client.post(restore, {"change": change.pk, "path": "data.pages"})
    client.post(restore, {"change": change.pk, "path": "data.language"})
    dune.refresh_from_db()
    assert dune.data["pages"] == 412 and "language" not in dune.data
    assert dune.edited == ["data.language", "data.pages"]  # so the next refresh leaves them
    for wrong in ({"change": change.pk, "path": "title"}, {"change": "x", "path": "data.pages"}, {}):
        assert client.post(restore, wrong).status_code == 404


def test_someones_own_fields_stay_out_of_anothers_history(client, people, dune):
    dune.changes.create(by=people["robin"], values={"data.my-secret": ["a", "b"]})
    client.force_login(people["robin"])
    assert "Nothing has changed" in client.get(reverse("item_history", args=[dune.pk])).text


def test_checking_now(client, people, dune, says):
    client.force_login(people["robin"])
    url = reverse("item_refresh", args=[dune.pk])
    for answer, told in (
        (_found(data={"pages": 1}), "Updated from Open Library"),
        (None, "has nothing new"),
        (lookup.SourceError("Open Library is asleep."), "is asleep"),
    ):
        says(answer)
        assert told in client.post(url, follow=True).text
    Item.objects.update(source="upcitemdb")
    assert client.post(url).status_code == 404


def test_adding_choosing_and_removing_pictures(client, people, dune, picture, media):
    client.force_login(people["robin"])
    add = reverse("picture_add", args=[dune.pk])

    def send(color):
        file = io.BytesIO(picture(color))
        file.name = "x.png"
        return client.post(add, {"picture": file, "caption": "Signature"}, follow=True)

    assert "Signature" in send((200, 0, 0)).text
    send((0, 0, 200))
    first, second = dune.pictures.all()
    dune.refresh_from_db()
    assert dune.cover == first.name
    client.post(reverse("picture_change", args=[dune.pk, second.pk]))
    dune.refresh_from_db()
    assert dune.cover == second.name and dune.changes.first().values["cover"] == [first.name, second.name]
    assert client.get(reverse("item_history", args=[dune.pk])).status_code == 200
    client.post(reverse("item_restore", args=[dune.pk]), {"change": dune.changes.first().pk, "path": "cover"})
    client.post(reverse("picture_change", args=[dune.pk, first.pk]), {"remove": "1"})
    dune.refresh_from_db()
    assert dune.cover == "" and "cover" not in dune.edited and dune.pictures.count() == 1

    other = Item.objects.create(collection=dune.collection, title="Other")
    assert client.post(reverse("picture_change", args=[other.pk, second.pk])).status_code == 404
    assert "Choose a picture" in client.post(add, follow=True).text or "required" in client.post(add, follow=True).text
    for _ in range(covers.MOST):
        send((1, 1, 1))
    assert dune.pictures.count() == covers.MOST


def test_series_are_together_in_order(client, people, shelf):
    for title, series, number in (
        ("Mort", "The Discworld", "4"), ("Sourcery", "discworld", "5"), ("Eric", "Discworld", "10"), ("Dune", "", ""),
    ):  # fmt: skip
        Item.objects.create(collection=shelf, title=title, maker="T. P.", series=series, series_number=number)
    client.force_login(people["robin"])
    url = reverse("collection", args=[shelf.pk])
    assert [i.title for i in client.get(url, {"view": "series"}).context["page"]] == ["Mort", "Sourcery", "Eric"]
    assert len(client.get(url, {"series": "discworld", "view": "list"}).context["page"].object_list) == 3
    page = client.get(reverse("item", args=[shelf.items.get(title="Eric").pk]))
    assert [i.title for i in page.context["series"]] == ["3 missing", "Mort", "Sourcery", "4 missing", "Eric"]
    assert [i.title for i in page.context["others"]] == ["Dune"]


def test_other_editions_only_from_collections_one_can_see(client, people, shelf, book):
    second = Item.objects.create(collection=shelf, title="Hobbit", maker=book.maker, data={"format": "Paperback"})
    client.force_login(people["robin"])
    page = client.get(reverse("item", args=[book.pk]))
    assert page.context["editions"] == [second]
    mine = shelf.__class__.objects.create(owner=people["sam"], name="Sam's", type=shelf.type)
    third = Item.objects.create(collection=mine, title="The Hobbit", maker=book.maker)
    client.force_login(people["sam"])
    assert client.get(reverse("item", args=[third.pk])).context["editions"] == []


@pytest.mark.parametrize("name", ["a-b.jpg", "-s.jpg", ".jpg", "a.png", "..jpg"])
def test_names_no_picture_can_have(client, people, dune, name):
    shelf = dune.collection
    shelf.public_token = "open"
    shelf.save()
    assert client.get(f"/shared/open/{dune.pk}/cover/{name}").status_code == 404
    client.force_login(people["robin"])
    assert client.get(reverse("item_cover", args=[dune.pk, name])).status_code == 404


def test_a_damaged_picture_is_only_a_bad_picture(monkeypatch, picture):
    def broken(_):
        raise EOFError

    monkeypatch.setattr(covers.ImageOps, "exif_transpose", broken)
    with pytest.raises(covers.BadPicture):
        covers.read(picture())
