from uuid import uuid4

import pytest
from django.urls import resolve, reverse

from hoardstuff.accounts import two_step
from hoardstuff.inventory import covers, identifiers
from hoardstuff.inventory.models import Collection, CollectionType, Item, PersonalType
from hoardstuff.lookup import Candidate
from hoardstuff.urls import urlpatterns

THING_ACTIONS = (
    "item_restore", "item_go_back", "item_refresh", "item_same", "item_one_more", "item_apart", "picture_add",
    "item_spread", "item_price", "item_out", "item_waiting", "item_join", "item_place",
)  # fmt: skip


def _pages(shelf, book):
    """Every address about one collection: name, whether it changes something, who may use it. A file or upload
    that isn't there answers 404 to everyone who may ask for it."""
    c, i = [shelf.pk], [book.pk]
    return [
        (reverse("collection", args=c), "get", "viewer"),
        (reverse("collection_leave", args=c), "get", "viewer"),
        (reverse("item", args=i), "get", "viewer"),
        (reverse("item_lists", args=i), "post", "viewer"),
        (reverse("item_ask", args=i), "post", "viewer"),
        (reverse("item_lend", args=i), "get", "manager"),
        (reverse("item_find", args=c), "get", "member"),
        (reverse("item_new", args=c), "get", "member"),
        (reverse("collection_export", args=c), "get", "viewer"),
        (reverse("import", args=c), "get", "member"),
        (reverse("import_check", args=[shelf.pk, uuid4()]), "missing", "member"),
        (reverse("item_cover", args=[book.pk, "none.jpg"]), "missing", "viewer"),
        (reverse("personal", args=i), "post", "viewer"),
        (reverse("item_move", args=i), "post", "owner"),
        (reverse("item_edit", args=i), "get", "manager"),
        (reverse("item_price_coming", args=i), "missing", "manager"),
        (reverse("item_quick_add", args=c), "post", "member"),
        (reverse("item_remove", args=i), "post", "manager"),
        (reverse("item_history", args=i), "get", "manager"),
        (reverse("item_contents", args=i), "get", "manager"),
        *((reverse(name, args=i), "missing", "manager") for name in ("item_additions", "item_goes_with")),
        (reverse("additions_change", args=i), "post", "manager"),
        *((reverse(name, args=i), "post", "manager") for name in THING_ACTIONS),
        (reverse("picture_change", args=[book.pk, 1]), "post", "manager"),
        (reverse("item_spine", args=i), "get", "manager"),
        (reverse("copy_photo", args=i), "missing", "manager"),  # for cards: test_card_copies.py tries it
        (reverse("item_tags", args=i), "get", "manager"),
        (reverse("item_keywords", args=i), "post", "manager"),
        (reverse("spine_cut", args=[book.pk, 1]), "missing", "manager"),
        (reverse("art_cut", args=[book.pk, 1]), "missing", "manager"),  # for art: test_art_photos.py tries it
        (reverse("series", args=c), "missing", "viewer"),
        (reverse("missing", args=c), "missing", "viewer"),  # not for books: test_missing.py tries it
        (reverse("series_change", args=c), "post", "member"),
        (
            reverse("plugin_page", args=[*c, "decks", "new/"]),
            "missing",
            "viewer",
        ),  # test_decks.py tries these
        (reverse("bundle_put", args=[shelf.pk, 1]), "post", "member"),
        (reverse("item_into", args=i), "post", "manager"),
        (reverse("file_add", args=i), "post", "manager"),
        (reverse("file", args=[book.pk, 1, "pdf"]), "missing", "viewer"),
        (reverse("file_change", args=[book.pk, 1]), "post", "manager"),
        (reverse("sync", args=c), "get", "member"),
        (reverse("sync_change", args=[shelf.pk, "hardcover"]), "post", "member"),
        (reverse("collection_settings", args=c), "get", "owner"),
        (reverse("collection_sharing", args=c), "post", "owner"),
        (reverse("collection_public", args=c), "post", "owner"),
        (reverse("collection_delete", args=c), "post", "owner"),
    ]


@pytest.mark.parametrize("role", [None, "viewer", "member", "manager"])
def test_each_role_reaches_only_its_pages(client, people, shelf, book, role):
    if role:
        shelf.memberships.create(user=people["sam"], role=role)
    client.force_login(people["sam"])
    rank = ["viewer", "member", "manager", "owner"]
    for url, method, needs in _pages(shelf, book):
        allowed = role is not None and rank.index(role) >= rank.index(needs)
        if allowed and method == "post":
            continue  # these are tried for real elsewhere
        status = (client.post if method == "post" else client.get)(url).status_code
        expected = (404 if method == "missing" else 200) if allowed else 403 if role else 404
        assert status == expected, url
    assert Item.objects.filter(pk=book.pk).exists()


def test_no_address_is_left_out_of_these_checks(shelf, book):
    checked = {resolve(url).url_name for url, *_ in _pages(shelf, book)}
    about_one = {path.name for path in urlpatterns if str(path.pattern).startswith(("collections/<", "items/<"))}
    # These are about what was removed: test_removing.py tries them for each kind of person.
    removed = {"item_put_back", "item_delete", "collection_put_back", "collection_erase"}
    assert about_one == checked | removed


def test_running_the_server_does_not_open_other_peoples_collections(client, people, shelf, book):
    client.force_login(people["alex"])
    assert client.get(reverse("collection", args=[shelf.pk])).status_code == 404
    assert "Hobbit" not in client.get("/").text
    assert "Hobbit" not in client.get(reverse("search"), {"q": "hobbit"}).content.decode().replace("“hobbit”", "")


def test_sharing_and_taking_it_back(client, people, shelf):
    client.force_login(people["robin"])
    url = reverse("collection_sharing", args=[shelf.pk])
    client.post(url, {"who": f"u{people['sam'].pk}", "role": "manager"})
    member = shelf.memberships.get()
    assert (member.user, member.role) == (people["sam"], "manager")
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


def test_a_search_of_a_thousand_words_is_answered(client, people, shelf, book):
    """The database refuses that many conditions, and anyone may search a public collection."""
    shelf.public_token = "open"
    shelf.save()
    words = "hobbit " * 1000
    assert "The Hobbit" in client.get(reverse("public", args=["open"]), {"q": words}).text
    client.force_login(people["robin"])
    assert "The Hobbit" in client.get(reverse("collection", args=[shelf.pk]), {"q": words}).text
    assert "The Hobbit" in client.get(reverse("search"), {"q": words}).text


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
    covers.show(book, covers.add(book, covers.read(picture())))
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
    basics = {"name": "Lego kits", "noun": "kit", "maker_label": "", "shape": "box", "lookup": "none"}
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


def test_titles_are_escaped(client, people, shelf):
    Item.objects.create(collection=shelf, title="<script>alert(1)</script>")
    client.force_login(people["robin"])
    for url in ("/", reverse("collection", args=[shelf.pk])):
        assert "<script>alert" not in client.get(url).text


# ---- which types there are


def _kind(slug):
    return CollectionType.objects.get(slug=slug)


@pytest.fixture
def sure(monkeypatch):
    """Who it is was shown just now."""
    monkeypatch.setattr(two_step, "confirmed", lambda request: True)


def _offer(client, *slugs):
    """Leaves only these types ticked in the marketplace."""
    keys = {kind.slug: kind.slug if kind.builtin else f"own:{kind.pk}" for kind in CollectionType.objects.all()}
    was = [keys[kind.slug] for kind in CollectionType.objects.filter(offered=True)]
    return client.post(reverse("packages_several"), {"was": was, "ticked": [keys[slug] for slug in slugs]})


def _offered(client):
    form = client.get(reverse("collection_new")).context["form"]
    return [label for _, label in form.fields["type"].choices]


def _mine(client):
    return [kind.name for kind in client.get(reverse("types")).context["types"]]


def test_everyone_is_offered_every_type(client, people, shelf):
    pens = CollectionType.objects.create(slug="pens", name="Pens", noun="pen", created_by=people["sam"])
    client.force_login(people["robin"])  # who has books already
    assert _offered(client) == [str(kind) for kind in CollectionType.objects.all()]
    assert pens.name in _offered(client)
    asked = client.get(reverse("collection_new"), {"type": "dvds"})
    assert asked.context["form"].initial["type"] == _kind("dvds")


def test_the_types_page_has_only_what_someone_has_to_do_with(client, people, shelf):
    client.force_login(people["sam"])
    assert _mine(client) == []
    shelf.memberships.create(user=people["sam"], role="viewer")
    CollectionType.objects.create(slug="pens", name="Pens", noun="pen", created_by=people["sam"])
    PersonalType.objects.create(user=people["sam"], type=_kind("music"), fields=[{"key": "my-a", "label": "A"}])
    PersonalType.objects.create(user=people["sam"], type=_kind("dvds"))
    assert _mine(client) == ["Books", "Music", "Pens"]
    client.force_login(people["robin"])
    assert _mine(client) == ["Books"]


def test_an_administrator_picks_the_types_of_the_server(client, people, shelf, book, sure):
    CollectionType.objects.create(slug="pens", name="Pens", noun="pen", created_by=people["sam"])
    client.force_login(people["alex"])
    page = client.get(reverse("packages_several"))
    assert {one.key for one, _ in page.context["types"]} == {
        kind.slug for kind in CollectionType.objects.filter(builtin=True)
    }
    assert [one.key for one, total in page.context["types"] if total] == ["books"]
    assert [kind.name for kind in page.context["made"]] == ["Pens"] and "Made by Sam" in page.text
    _offer(client, "music")
    assert _offered(client) == ["Music"]
    assert [kind.name for kind in CollectionType.objects.filter(offered=True)] == ["Music"]
    new = {"name": "More", "type": _kind("books").pk, "wall": "moss"}
    assert client.post(reverse("collection_new"), new).status_code == 200  # nor by sending it anyway
    assert Collection.objects.count() == 1

    client.force_login(people["sam"])  # who made one
    assert _offered(client) == ["Music", "Pens"]

    # What is there already is as it was.
    client.force_login(people["robin"])
    assert [part.shelf for part in client.get("/").context["parts"] if part.shelf] == [shelf]
    assert client.get(reverse("search"), {"q": "hobbit"}).context["page"].paginator.count == 1
    assert client.post(reverse("item_new", args=[shelf.pk]), _form(title="Dune")).status_code == 302
    assert shelf.items.count() == 2
    assert _mine(client) == ["Books"] and "Books" not in _offered(client)


def test_a_server_can_offer_nothing(client, people, sure):
    client.force_login(people["alex"])
    _offer(client)
    page = client.get(reverse("collection_new"))
    assert "Make a type of your own" in page.text and "Types in the marketplace" in page.text
    assert client.get("/").status_code == 200
    client.force_login(people["sam"])
    page = client.get(reverse("collection_new")).text
    assert "offers no types" in page and "Types in the marketplace" not in page


def test_only_what_someone_changed_is_saved(client, people, sure):
    """A type can come while the page is open, and someone else can turn one off."""
    client.force_login(people["alex"])
    CollectionType.objects.filter(slug="stamps").update(offered=False)
    client.post(reverse("packages_several"), {"was": ["books", "stamps"], "ticked": ["stamps"]})
    assert not _kind("books").offered and _kind("music").offered and not _kind("stamps").offered


def test_a_home_made_type_is_in_the_marketplace(client, people, sure):
    pens = CollectionType.objects.create(slug="pens", name="Pens", noun="pen", created_by=people["sam"])
    client.force_login(people["alex"])
    address = reverse("packages_type", args=[pens.pk])
    for do, on in (("off", False), ("on", True)):
        client.post(address, {"do": do})
        assert _kind("pens").offered == on
        found = client.get(reverse("packages"), {"q": "pens", "state": "on" if on else "off"})
        assert address in found.text and "Made by Sam" in found.text
        assert address not in client.get(reverse("packages"), {"q": "pens", "state": "off" if on else "on"}).text
    assert address not in client.get(reverse("packages"), {"section": "themes"}).text
    assert client.post(reverse("packages_type", args=[_kind("books").pk]), {"do": "off"}).status_code == 404


def test_only_an_administrator_picks_them(client, people):
    client.force_login(people["robin"])
    assert client.get(reverse("packages_several")).status_code == 403
    assert _offer(client).status_code == 403
    assert _kind("books").offered


def test_a_home_made_type_goes_straight_to_the_form(client, people):
    kind = CollectionType.objects.create(slug="mugs", name="Mugs", noun="mug", created_by=people["sam"])
    shelf = Collection.objects.create(owner=people["sam"], name="Mugs", type=kind)
    client.force_login(people["sam"])
    form = reverse("item_new", args=[shelf.pk])
    assert client.get(reverse("item_find", args=[shelf.pk])).url == form
    assert client.post(form, _form(title="")).status_code == 200
    added = client.post(form, _form(title="Blue one", another="1"), follow=True)
    assert added.redirect_chain[-1][0] == form


def _own_fields(client, slug="books", label="Bookplate", key="", kind="text", options=""):
    row = {"field_key": key, "field_label": label, "field_kind": kind, "field_options": options}
    return client.post(reverse("type_fields", args=[_kind(slug).pk]), row)


def test_own_fields_on_a_built_in_type(client, people, shelf, book):
    client.force_login(people["robin"])
    _own_fields(client)
    edit = reverse("item_edit", args=[book.pk])
    client.post(edit, _form(title="The Hobbit") | {"data_my-bookplate": "Tolkien himself"})
    book.refresh_from_db()
    assert book.data["my-bookplate"] == "Tolkien himself"

    # Whoever the collection is shared with sees them. Their own collections are unchanged.
    shelf.memberships.create(user=people["sam"], role="viewer")
    client.force_login(people["sam"])
    assert "Tolkien himself" in client.get(reverse("item", args=[book.pk])).text
    other = Collection.objects.create(owner=people["sam"], name="Sam's", type=shelf.type)
    assert "Bookplate" not in client.get(reverse("item_new", args=[other.pk])).text

    # A new name keeps the values.
    client.force_login(people["robin"])
    _own_fields(client, label="Ex libris", key="my-bookplate")
    page = client.get(reverse("item", args=[book.pk])).text
    assert "Ex libris" in page and "Tolkien himself" in page


def test_a_lookup_never_fills_someones_own_field(client, people, shelf):
    client.force_login(people["robin"])
    _own_fields(client, label="Pages")
    data = {"pages": 412, "my-pages": 1}
    found = Candidate(title="Dune", maker="Frank Herbert", source="", source_id="", data=data)
    client.post(reverse("item_quick_add", args=[shelf.pk]), {"candidate": found.signed})
    assert shelf.items.get().data == {"pages": 412}


def test_own_fields_need_choices_to_pick_from(client, people):
    client.force_login(people["robin"])
    assert "some choices" in _own_fields(client, kind="choice").text
    assert not PersonalType.objects.exists()


# ---- whose things are in a shared collection


def test_a_collection_of_ones_own_does_not_ask_whose(client, people, shelf, book):
    client.force_login(people["robin"])
    for url in (
        reverse("item_edit", args=[book.pk]),
        reverse("item", args=[book.pk]),
        reverse("item_find", args=[shelf.pk]),
    ):
        assert "Whose" not in client.get(url).text


def test_things_in_a_shared_collection_have_an_owner(client, people, shelf, book):
    shelf.memberships.create(user=people["sam"], role="manager")
    Collection.objects.update(joint=True)
    client.force_login(people["sam"])
    edit = reverse("item_edit", args=[book.pk])
    client.post(edit, _form(title="The Hobbit", owner=people["sam"].pk))
    book.refresh_from_db()
    assert book.owner == people["sam"]
    # Alex isn't part of this collection.
    assert "owner" in client.post(edit, _form(owner=people["alex"].pk)).context["form"].errors

    Item.objects.create(collection=shelf, title="Dune")
    page = reverse("collection", args=[shelf.pk])
    for whose, expected in ((people["sam"].pk, ["The Hobbit"]), ("everyone", ["Dune"]), (people["alex"].pk, None)):
        found = [item.title for item in client.get(page, {"whose": whose}).context["page"]]
        assert found == (expected or ["Dune", "The Hobbit"])

    # Leaving doesn't change whose it is.
    shelf.memberships.all().delete()
    client.force_login(people["robin"])
    client.post(edit, _form(title="The Hobbit", owner=people["sam"].pk))
    book.refresh_from_db()
    assert book.owner == people["sam"]


def test_a_pile_is_added_for_the_person_picked(client, people, shelf):
    shelf.memberships.create(user=people["sam"], role="manager")
    client.force_login(people["robin"])
    client.get(reverse("item_find", args=[shelf.pk]), {"whose": people["sam"].pk})
    found = Candidate(title="Dune", source="", source_id="")
    client.post(reverse("item_quick_add", args=[shelf.pk]), {"candidate": found.signed})
    assert shelf.items.get().owner == people["sam"]
    form = client.get(reverse("item_new", args=[shelf.pk])).context["form"]
    assert form["owner"].value() == people["sam"].pk
