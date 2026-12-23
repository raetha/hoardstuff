"""Scanning from any page, installing HoardStuff on a phone, and the copy that a phone keeps."""

import io

import pytest
from django.contrib.staticfiles import finders
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from hoardstuff import siteconfig
from hoardstuff.accounts.models import Device
from hoardstuff.inventory.models import Collection, CollectionType, Item, PersonalType, Place

# ---- do we have this?


def _scan(client, code):
    return client.get(reverse("scan"), {"q": code})


def test_every_page_leads_to_the_scanner(client, people):
    client.force_login(people["robin"])
    assert f'href="{reverse("scan")}"' in client.get("/").text
    page = client.get(reverse("scan"))
    assert "data-start" in page.text and "'wasm-unsafe-eval'" in page["Content-Security-Policy"]


@pytest.mark.parametrize("written", ["9780261102217", "0-261-10221-4"])
def test_a_barcode_that_is_here(client, people, shelf, book, written):
    client.force_login(people["robin"])
    page = _scan(client, written).text
    assert "Yes, here it is" in page and "The Hobbit" in page and "Robin&#x27;s books" in page
    assert "data-start" not in page  # the answer comes first


def test_nobody_hears_of_things_they_cannot_see(client, people, shelf, book):
    client.force_login(people["sam"])
    page = _scan(client, "9780261102217").text
    assert "Hobbit" not in page and "Nothing with the barcode 9780261102217" in page


def test_someone_shared_with_does_not_see_where_it_is(client, people, shelf, book):
    book.place = Place.objects.create(name="Under the bed", user=people["robin"])
    book.save()
    shelf.memberships.create(user=people["sam"], role="viewer")
    client.force_login(people["robin"])
    assert "Under the bed" in _scan(client, "9780261102217").text
    client.force_login(people["sam"])
    page = _scan(client, "9780261102217").text
    assert "Hobbit" in page and "Robin&#x27;s" in page and "Under the bed" not in page


def test_a_barcode_that_is_not_here_can_be_added(client, people, shelf):
    robin = people["robin"]
    music = CollectionType.objects.get(slug="music")
    Collection.objects.create(owner=robin, name="A records", type=music)
    by_hand = CollectionType.objects.create(slug="mugs", name="Mugs", noun="mug", lookup="none")
    Collection.objects.create(owner=robin, name="Mugs", type=by_hand)
    shown = Collection.objects.create(owner=people["alex"], name="Only shown", type=music)
    shown.memberships.create(user=robin, role="viewer")
    client.force_login(robin)

    page = _scan(client, "9780441013593")
    assert [one.name for one in page.context["adding"]] == ["Robin's books", "A records", "Mugs"]
    assert f"{reverse('item_find', args=[shelf.pk])}?q=9780441013593" in page.text
    page = _scan(client, "036000291452")
    assert [one.name for one in page.context["adding"]] == ["A records", "Mugs", "Robin's books"]
    mugs = client.get(page.context["adding"][1].adding_href)
    assert "036000291452" in mugs.text


def test_a_title_is_searched_for(client, people, book):
    client.force_login(people["robin"])
    answer = _scan(client, "the hobbit")
    assert answer.status_code == 302 and answer["Location"] == f"{reverse('search')}?q=the+hobbit"


def test_a_number_that_is_no_barcode_is_found_too(client, people, shelf):
    Item.objects.create(collection=shelf, title="Galaxy Explorer", identifier="10497-1")
    client.force_login(people["robin"])
    assert "Galaxy Explorer" in _scan(client, "10497-1").text


# ---- installing it


def test_a_phone_can_install_it(client, people, settings, tmp_path):
    about = client.get(reverse("manifest"))
    assert about["Content-Type"] == "application/manifest+json"
    assert about.json()["name"] == "HoardStuff" and about.json()["theme_color"] == "#1f1428"
    assert {icon["purpose"] for icon in about.json()["icons"]} == {"any", "maskable"}

    settings.MEDIA_ROOT = tmp_path
    out = io.BytesIO()
    Image.new("RGBA", (300, 100), (255, 0, 0, 255)).save(out, "PNG")
    client.force_login(people["alex"])
    logo = SimpleUploadedFile("logo.png", out.getvalue())
    client.post(reverse("look"), {"site_colors": "on", "dark_bar": "#003366", "light_logo": logo})
    client.logout()
    about = client.get(reverse("manifest")).json()
    assert about["theme_color"] == "#003366"
    icon = Image.open(io.BytesIO(client.get(about["icons"][0]["src"]).getvalue()))
    assert (
        icon.size == (512, 512) and icon.getpixel((256, 256)) == (255, 0, 0) and icon.getpixel((40, 256)) != (255, 0, 0)
    )


# ---- the offline copy


def _copy(client):
    return client.get(reverse("offline_copy"))


def test_the_copy_has_what_someone_can_see(client, people, shelf, book):
    Item.objects.create(collection=shelf, title="Dune", owner=people["sam"], copies=2, series="Dune", series_number="1")
    shelf.memberships.create(user=people["sam"], role="member")
    client.force_login(people["robin"])
    answer = _copy(client)
    found = answer.json()
    assert "no-store" in answer["Cache-Control"]
    assert found["person"] == people["robin"].pk and found["shelves"] == ["Robin's books"]
    dune, hobbit = found["things"]
    assert (dune["whose"], dune["copies"], dune["series"]) == ("Sam's", 2, "Dune 1")
    assert (hobbit["title"], hobbit["maker"], hobbit["year"]) == ("The Hobbit", "J. R. R. Tolkien", 1937)
    assert (hobbit["code"], hobbit["kind"], hobbit["in"]) == ("9780261102217", "Hardcover", 0)


def test_the_copy_leaves_out_what_a_stolen_phone_should_not_tell(client, people, shelf, book):
    """Also for the owner, who may see all of it."""
    book.place = Place.objects.create(name="Behind the safe", user=people["robin"], note="1 High Street")
    book.price, book.value, book.store, book.notes = 12345, 54321, "Sotheby's", "a secret note"
    book.data |= {"my-code": "a private field"}
    book.save()
    PersonalType.objects.create(
        user=people["robin"], type=shelf.type,
        fields=[{"key": "my-code", "label": "Code", "kind": "text", "private": True}],
    )  # fmt: skip
    client.force_login(people["robin"])
    text = _copy(client).text
    assert "The Hobbit" in text
    for hidden in ("safe", "High Street", "12345", "54321", "Sotheby", "secret", "private"):
        assert hidden not in text


def test_the_copy_leaves_out_other_peoples_collections(client, people, book):
    client.force_login(people["sam"])
    assert _copy(client).json()["things"] == []


def test_its_page_works_by_itself(client, people):
    """Everything the page loads has to be among the files that are kept with it."""
    client.force_login(people["robin"])
    page = client.get(reverse("offline"))
    files = _copy(client).json()["files"]
    asked = {
        part.split('"')[0]
        for name in ("src", "href", "data-reader", "data-wasm")
        for part in page.text.split(f' {name}="')[1:]
    }
    assert {one for one in asked if one.startswith("/static/")} - {"/static/apple-touch-icon.png"} <= set(files)
    assert "'wasm-unsafe-eval'" in page["Content-Security-Policy"]
    for file in files:
        assert finders.find(file.removeprefix("/static/")), file


# ---- and forgetting it


def test_who_is_not_signed_in_gets_a_401(client, people):
    """Not the sign-in page: this is what makes a browser throw its copy away."""
    answer = _copy(client)
    assert answer.status_code == 401 and answer.json() == {"signed_in": False}
    assert "data-nobody" in client.get(reverse("login")).text
    client.force_login(people["robin"])
    assert f'data-person="{people["robin"].pk}"' in client.get("/").text


def test_signing_out_makes_the_browser_forget(client, people):
    client.force_login(people["robin"])
    assert "Clear-Site-Data" not in client.get("/")
    assert client.post(reverse("logout"))["Clear-Site-Data"] == '"storage"'
    assert "Clear-Site-Data" not in client.get(reverse("login"))


def test_a_device_that_was_signed_out_elsewhere_forgets(client, people):
    client.force_login(people["robin"])
    Device.objects.all().delete()
    answer = _copy(client)
    assert answer.status_code == 401 and answer["Clear-Site-Data"] == '"storage"'


def test_deleting_the_account_makes_the_browser_forget(client, people):
    client.post(reverse("login"), {"username": "robin", "password": "a-long-secret"})
    answer = client.post(reverse("account_delete"), {"confirm": "robin"})
    assert not type(people["robin"]).objects.filter(username="robin").exists()
    assert answer["Clear-Site-Data"] == '"storage"'


def test_the_worker_looks_after_every_page(client, db):
    """From /static/ it would only be allowed to look after that folder."""
    from hoardstuff.accounts.models import User

    User.objects.create_user("someone")
    answer = client.get("/worker.js")
    assert answer["Content-Type"].startswith("text/javascript") and answer["Cache-Control"] == "no-cache"


# ---- comics, box sets and people who still have to add a second step


@pytest.fixture
def comics(people):
    kind = CollectionType.objects.get(slug="comics")
    shelf = Collection.objects.create(owner=people["robin"], name="Long box", type=kind)
    for number in ("1", "2"):
        code = f"7619412001250{number}111"
        Item.objects.create(collection=shelf, title=f"Saga {number}", identifier=code)
    return shelf


def test_the_small_barcode_says_which_issue_it_is(client, people, comics):
    client.force_login(people["robin"])
    page = _scan(client, "76194120012501111")
    assert "Yes, here it is" in page.text and [item.title for item in page.context["found"]] == ["Saga 1"]
    page = _scan(client, "761941200125")
    assert "2 issues with this barcode" in page.text and "Yes" not in page.text
    page = _scan(client, "76194120012503111")
    assert "Nothing with the barcode" in page.text
    assert page.context["adding"][0].name == "Long box"


def test_the_camera_waits_for_the_small_barcode_only_where_there_are_comics(client, people, shelf, request):
    client.force_login(people["robin"])
    for name in ("scan", "offline"):
        assert "data-small" not in client.get(reverse(name)).text
    request.getfixturevalue("comics")
    for name in ("scan", "offline"):
        assert "data-small" in client.get(reverse(name)).text


def test_what_is_in_a_box_set_says_so(client, people, shelf, book):
    box = Item.objects.create(collection=shelf, title="Tolkien in a box")
    book.box = box
    book.save()
    client.force_login(people["robin"])
    assert "In Tolkien in a box" in _scan(client, "9780261102217").text
    hobbit, whole = _copy(client).json()["things"]
    assert (hobbit["box"], whole["box"]) == ("Tolkien in a box", "")


def test_the_copy_asks_the_database_little_however_much_there_is(client, people, shelf, django_assert_max_num_queries):
    box = Item.objects.create(collection=shelf, title="Box")
    for number in range(20):
        Item.objects.create(collection=shelf, title=f"Book {number}", box=box)
    client.force_login(people["robin"])
    with django_assert_max_num_queries(15):
        assert len(_copy(client).json()["things"]) == 21


def test_no_copy_for_someone_who_still_has_to_add_a_second_step(client, people, book):
    """And no 401 either, which would delete the one they have."""
    siteconfig.save("require_two_step", "everyone")
    client.force_login(people["robin"])
    answer = _copy(client)
    assert answer.status_code == 403 and "Hobbit" not in answer.text
    assert client.get(reverse("manifest")).status_code == client.get(reverse("worker")).status_code == 200
