import pytest
from django.urls import reverse

from hoardstuff.inventory import covers, identifiers, looks
from hoardstuff.inventory.models import Collection, CollectionType, Item


def _pages(shelf, book):
    """Every address about one collection: name, whether it changes something, who may use it."""
    c, i = [shelf.pk], [book.pk]
    return [
        (reverse("collection", args=c), "get", "viewer"),
        (reverse("item", args=i), "get", "viewer"),
        (reverse("item_find", args=c), "get", "editor"),
        (reverse("item_new", args=c), "get", "editor"),
        (reverse("item_edit", args=i), "get", "editor"),
        (reverse("item_quick_add", args=c), "post", "editor"),
        (reverse("item_delete", args=i), "post", "editor"),
        (reverse("collection_settings", args=c), "get", "owner"),
        (reverse("collection_sharing", args=c), "post", "owner"),
        (reverse("collection_delete", args=c), "post", "owner"),
    ]


@pytest.mark.parametrize("role", [None, "viewer", "editor"])
def test_each_role_reaches_only_its_pages(client, people, shelf, book, role):
    if role:
        shelf.memberships.create(user=people["sam"], role=role)
    client.force_login(people["sam"])
    rank = ["viewer", "editor", "owner"]
    for url, method, needs in _pages(shelf, book):
        allowed = role is not None and rank.index(role) >= rank.index(needs)
        if allowed and method == "post":
            continue  # these are tried for real elsewhere
        status = getattr(client, method)(url).status_code
        assert status == (200 if allowed else 403 if role else 404), url
    assert Item.objects.filter(pk=book.pk).exists()


def test_running_the_server_does_not_open_other_peoples_collections(client, people, shelf, book):
    client.force_login(people["alex"])
    assert client.get(reverse("collection", args=[shelf.pk])).status_code == 404
    assert "Hobbit" not in client.get("/").text
    assert "Hobbit" not in client.get(reverse("search"), {"q": "hobbit"}).content.decode().replace("“hobbit”", "")


def test_sharing_and_taking_it_back(client, people, shelf):
    client.force_login(people["robin"])
    url = reverse("collection_sharing", args=[shelf.pk])
    client.post(url, {"user": people["sam"].pk, "role": "editor"})
    member = shelf.memberships.get()
    assert (member.user, member.role) == (people["sam"], "editor")
    client.post(url, {"member": member.pk, "role": "viewer"})
    assert shelf.memberships.get().role == "viewer"
    client.post(url, {"member": member.pk, "remove": "1"})
    assert not shelf.memberships.exists()


def test_a_collection_is_made_and_deleted_by_its_owner(client, people):
    client.force_login(people["sam"])
    kind = CollectionType.objects.get(slug="music")
    client.post(reverse("collection_new"), {"name": "Records", "type": kind.pk, "wall": "moss"})
    made = Collection.objects.get(name="Records")
    assert made.owner == people["sam"]
    client.post(reverse("collection_delete", args=[made.pk]), {"confirm": "wrong"})
    assert Collection.objects.filter(pk=made.pk).exists()
    client.post(reverse("collection_delete", args=[made.pk]), {"confirm": "Records"})
    assert not Collection.objects.filter(pk=made.pk).exists()


def _form(**more):
    return {"save": "1", "title": "Dune", "copies": "1", **more}


def test_adding_and_editing_by_hand(client, people, shelf):
    client.force_login(people["robin"])
    client.post(reverse("item_new", args=[shelf.pk]), _form(data_pages="412", data_format="Paperback", price="4.50"))
    item = shelf.items.get()
    assert item.data == {"pages": 412, "format": "Paperback"}
    assert item.added_by == people["robin"]
    client.post(reverse("item_edit", args=[item.pk]), _form(title="Dune Messiah", data_pages=""))
    item.refresh_from_db()
    assert (item.title, item.data) == ("Dune Messiah", {})


def test_filter_search_and_sort(client, people, shelf, book):
    Item.objects.create(collection=shelf, title="A Wizard of Earthsea", maker="Le Guin", data={"format": "Paperback"})
    client.force_login(people["robin"])
    url = reverse("collection", args=[shelf.pk])

    def titles(**query):
        return [i.title for i in client.get(url, query).context["page"]]

    assert titles() == ["The Hobbit", "A Wizard of Earthsea"]  # articles don't count
    assert titles(only="Paperback") == ["A Wizard of Earthsea"]
    assert titles(q="TOLKIEN hobbit") == ["The Hobbit"]
    assert titles(sort="new")[0] == "A Wizard of Earthsea"
    for view in ("shelf", "covers", "list"):
        assert "The Hobbit" in client.get(url, {"view": view}).text


def test_search_finds_a_barcode_however_it_is_written(client, people, book):
    client.force_login(people["robin"])
    for written in ("0261102214", "978-0-261-10221-7"):
        assert "The Hobbit" in client.get(reverse("search"), {"q": written}).text


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("0-441-01359-7", "9780441013593"),
        ("9780441013593", "9780441013593"),
        ("9780441013594", None),
        ("080442957X", "9780804429573"),
        ("036000291452", "036000291452"),
        ("0036000291452", "036000291452"),
        ("96385074", "96385074"),
        ("1984", None),
        ("Dune", None),
    ],
)
def test_identifiers(typed, expected):
    assert identifiers.parse(typed) == expected


def test_cover_upload_is_reencoded_and_private(client, people, shelf, book, picture, tmp_path):
    client.force_login(people["robin"])
    upload = tmp_path / "cover.png"
    upload.write_bytes(picture())
    with upload.open("rb") as file:
        client.post(reverse("item_edit", args=[book.pk]), _form(cover_file=file))
    book.refresh_from_db()
    url = reverse("item_cover", args=[book.pk, book.cover])
    answer = client.get(url)
    assert b"".join(answer.streaming_content)[:3] == b"\xff\xd8\xff"
    assert book.cover_color.startswith("#c8")
    client.force_login(people["sam"])
    assert client.get(url).status_code == 404


def test_a_bad_picture_leaves_the_old_cover(client, people, book, picture, tmp_path):
    covers.attach(book, covers.read(picture()))
    book.save()
    client.force_login(people["robin"])
    upload = tmp_path / "cover.png"
    upload.write_bytes(b"<svg onload=alert(1)>")
    with upload.open("rb") as file:
        answer = client.post(reverse("item_edit", args=[book.pk]), _form(cover_file=file))
    assert "not a picture" in answer.text
    assert client.get(reverse("item_cover", args=[book.pk, book.cover])).status_code == 200


def test_custom_type_from_start_to_item(client, people):
    client.force_login(people["sam"])
    fields = {
        "field_key": ["", ""],
        "field_label": ["Set number", "State"],
        "field_kind": ["text", "choice"],
        "field_options": ["", "Sealed, Built"],
    }
    basics = {"name": "Lego kits", "noun": "kit", "maker_label": "", "shape": "box", "lookup": "barcode"}
    client.post(reverse("type_new"), basics | fields)
    kind = CollectionType.objects.get(slug="lego-kits")
    assert [f["key"] for f in kind.fields] == ["set_number", "state"]

    shelf = Collection.objects.create(owner=people["sam"], name="Kits", type=kind)
    client.post(reverse("item_new", args=[shelf.pk]), _form(title="Tree House", data_state="Built"))
    assert shelf.items.get().data == {"state": "Built"}

    # Renaming a field keeps its key, and with it the values.
    fields |= {"field_key": ["set_number", "state"], "field_label": ["Set number", "Condition of build"]}
    client.post(reverse("type_edit", args=[kind.pk]), basics | fields)
    assert "Condition of build" in client.get(reverse("item", args=[shelf.items.get().pk])).text


def test_types_can_only_be_changed_by_their_maker(client, people):
    client.force_login(people["alex"])
    builtin = CollectionType.objects.get(slug="books")
    assert client.get(reverse("type_edit", args=[builtin.pk])).status_code == 403
    mine = CollectionType.objects.create(slug="x", name="X", noun="x", created_by=people["sam"])
    client.force_login(people["robin"])
    assert client.post(reverse("type_delete", args=[mine.pk])).status_code == 403


@pytest.mark.parametrize("color", [*looks.SPINES, *(w[1] for w in looks.WALLS.values())])
def test_text_reads_on_every_colour(color):
    text = looks.text_on(color)
    light, dark = sorted((looks._luminance(color), looks._luminance(text)), reverse=True)
    assert (light + 0.05) / (dark + 0.05) >= 4.5


def test_titles_are_escaped(client, people, shelf):
    Item.objects.create(collection=shelf, title="<script>alert(1)</script>")
    client.force_login(people["robin"])
    for url in ("/", reverse("collection", args=[shelf.pk])):
        assert "<script>alert" not in client.get(url).text
