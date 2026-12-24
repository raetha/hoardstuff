import io
import json
import zipfile
from datetime import timedelta

import pytest
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from hoardstuff import siteconfig
from hoardstuff.files import keeping, reading
from hoardstuff.files.models import Attachment, StoredFile
from hoardstuff.importing.reading import MARK, Export
from hoardstuff.inventory import copies, removing
from hoardstuff.inventory.models import Collection, Item
from hoardstuff.plugins.files import BadFile, File

PDF = b"%PDF-1.7\nA receipt\n%%EOF"


def upload(name="receipt.pdf", content=PDF):
    return SimpleUploadedFile(name, content)


def zipped(**members) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as made:
        for name, content in members.items():
            made.writestr(name.replace("__", "/").replace("_", "."), content)
    return out.getvalue()


@pytest.fixture
def robin(client, people):
    client.force_login(people["robin"])
    return client


@pytest.fixture
def add(robin, book):
    def send(item=book, **more):
        given = {"what": "receipt", "file": upload(), **more}
        given = {key: value for key, value in given.items() if value is not None}
        return robin.post(reverse("file_add", args=[item.pk]), given, follow=True)

    return send


def stored() -> list[str]:
    return [keeping.path(name) for name in StoredFile.objects.values_list("name", flat=True)]


def test_a_receipt_is_kept_and_opened(robin, add, book):
    page = add().text
    assert "File added." in page and "receipt.pdf" in page
    [one] = book.attachments.all()
    assert not one.shared and one.href in page
    answer = robin.get(one.href)
    assert answer.getvalue() == PDF and answer["Content-Type"] == "application/pdf"
    assert answer["Content-Disposition"] == 'inline; filename="receipt.pdf"'
    assert "no-store" in answer["Cache-Control"] and answer["X-Content-Type-Options"] == "nosniff"
    assert "default-src 'none'" in answer["Content-Security-Policy"]
    assert robin.get(one.href.replace(".pdf", ".txt")).status_code == 404


def test_a_private_file_is_for_whoever_may_know_the_price(client, robin, add, book, shelf, people):
    add(), add(what="rules", file=upload("rules.pdf", PDF + b"2"), shared="1")
    receipt, rules = book.attachments.all()
    shelf.memberships.create(user=people["sam"], role="member")
    client.force_login(people["sam"])
    page = client.get(reverse("item", args=[book.pk])).text
    assert rules.href in page and receipt.href not in page and "receipt.pdf" not in page
    assert client.get(rules.href).status_code == 200
    assert client.get(receipt.href).status_code == 404
    assert client.post(reverse("file_add", args=[book.pk]), {"file": upload()}).status_code == 403
    for said in ({"remove": "1"}, {"shared": "1"}):
        assert client.post(reverse("file_change", args=[book.pk, rules.pk]), said).status_code == 403
    shelf.memberships.update(role="manager")
    assert client.get(receipt.href).status_code == 200
    client.force_login(people["alex"])  # runs the server, and doesn't see the collection
    assert client.get(rules.href).status_code == 404


def test_a_file_only_opens_through_its_own_thing(robin, add, book, shelf):
    add()
    other = Item.objects.create(collection=shelf, title="Dune")
    one = book.attachments.get()
    assert robin.get(reverse("file", args=[other.pk, one.pk, "pdf"])).status_code == 404
    assert robin.post(reverse("file_change", args=[other.pk, one.pk]), {"remove": "1"}).status_code == 404


def test_the_public_page_has_none(client, add, book, shelf):
    add(shared="1")
    shelf.public_token = "t" * 32
    shelf.save()
    client.logout()
    page = client.get(reverse("public_item", args=[shelf.public_token, book.pk]))
    assert page.status_code == 200 and "receipt.pdf" not in page.text and "/files/" not in page.text
    assert client.get(book.attachments.get().href).status_code == 302


def test_who_sees_it_can_change(robin, add, book, shelf, people):
    add()
    shelf.memberships.create(user=people["sam"], role="viewer")
    one = book.attachments.get()
    assert "Change who sees it" in robin.get(reverse("item", args=[book.pk])).text
    robin.post(reverse("file_change", args=[book.pk, one.pk]), {"shared": "1"})
    assert book.attachments.get().shared
    robin.post(reverse("file_change", args=[book.pk, one.pk]), {"shared": "0"})
    assert not book.attachments.get().shared


def test_one_receipt_for_two_things_is_kept_once(robin, add, book, shelf, django_capture_on_commit_callbacks):
    dune = Item.objects.create(collection=shelf, title="Dune")
    third = Item.objects.create(collection=shelf, title="Emma")
    add(), add(dune)
    one = book.attachments.get()
    assert "receipt.pdf, with" in robin.get(reverse("item", args=[third.pk])).text
    add(third, file=None, earlier=str(dune.attachments.get().pk))
    [path] = stored()
    assert Attachment.objects.count() == 3
    assert "here already" in add().text
    with django_capture_on_commit_callbacks(execute=True):
        robin.post(reverse("file_change", args=[book.pk, one.pk]), {"remove": "1"})
        dune.delete()
    assert default_storage.exists(path) and third.attachments.exists()
    with django_capture_on_commit_callbacks(execute=True):
        shelf.delete()
    assert not default_storage.exists(path) and not StoredFile.objects.exists()


def test_someone_elses_file_cannot_be_picked(client, add, book, people):
    add()
    sams = Collection.objects.create(owner=people["sam"], name="Mine", type=book.collection.type)
    item = Item.objects.create(collection=sams, title="Dune")
    client.force_login(people["sam"])
    said = {"what": "receipt", "earlier": str(book.attachments.get().pk)}
    assert "Choose a file." in client.post(reverse("file_add", args=[item.pk]), said, follow=True).text
    # The same content from someone else is a file of their own, so neither can tell that the other has it.
    keeping.add(item, upload(), by=people["sam"], what="receipt")
    assert StoredFile.objects.count() == 2


def test_a_copy_set_apart_keeps_the_receipt(add, book, people):
    add()
    Item.objects.filter(pk=book.pk).update(copies=2)
    apart = copies.set_apart(book, by=people["robin"])
    assert apart.attachments.get().file == book.attachments.get().file


@pytest.mark.parametrize("how", ["bin", "sold"])
def test_files_of_a_removed_thing(robin, add, book, shelf, people, how, django_capture_on_commit_callbacks):
    other = Item.objects.create(collection=shelf, title="Dune")
    add(shared="1")
    [one], [path] = book.attachments.all(), stored()
    if how == "bin":
        removing.put_in_bin(book, by=people["robin"])
    else:
        removing.let_go(book, "sold")
    assert robin.get(one.href).status_code == 404
    assert "receipt.pdf" not in robin.get(reverse("item", args=[other.pk])).text  # nor to pick for another thing
    removing.put_back(book)
    assert robin.get(one.href).getvalue() == PDF

    removing.put_in_bin(book, by=people["robin"])
    Item.everything.filter(pk=book.pk).update(binned_at=book.binned_at - removing.KEPT - timedelta(days=1))
    with django_capture_on_commit_callbacks(execute=True):
        removing.empty_bin()
    assert not StoredFile.objects.exists() and not default_storage.exists(path)


def test_a_box_set_apart_keeps_the_files_in_it(add, book, shelf, people):
    book.copies = 2
    book.save()
    inside = Item.objects.create(collection=shelf, title="Dune", box=book)
    add(), add(inside, what="rules", file=upload("rules.pdf", PDF + b"2"))
    apart = copies.set_apart(book, by=people["robin"])
    assert [one.title for one in apart.attachments.all()] == ["receipt.pdf"]
    assert [one.title for one in apart.contents.get().attachments.all()] == ["rules.pdf"]


@pytest.mark.parametrize("name", ["page.html", "picture.svg", "receipt.pdf", "run.exe", "notes.txt"])
def test_what_could_run_is_refused(add, book, name):
    page = add(file=upload(name, b"<script>alert(1)</script>\0")).text
    assert "can&#x27;t be kept here" in page and not book.attachments.exists() and not stored()


@pytest.mark.parametrize(
    ("members", "kind"),
    [
        ({"word__document_xml": "x"}, "docx"),
        ({"xl__workbook_xml": "x"}, "xlsx"),
        ({"mimetype": reading.KINDS["ods"].mime}, "ods"),
    ],
)
def test_office_files_are_downloaded(robin, add, book, members, kind):
    add(file=upload("list.bin", zipped(**members)))
    one = book.attachments.get()
    assert one.file.kind == kind and one.title == f"list.{kind}"
    assert robin.get(one.href)["Content-Disposition"].startswith("attachment")


@pytest.mark.parametrize(
    ("content", "says"),
    [
        (zipped(anything="x"), "kind of file"),
        (zipped(word__document_xml="x", word__vbaProject_bin="x"), "macros"),
        (b"PK\x03\x04" + b"x" * 2000, "damaged"),
        (zipped(word__document_xml="x")[:-10] + b"\xff" * 10, "damaged"),
        (b"\x00\x00\x00\x18ftypheic", "JPEG first"),
        (b"\x89PNG broken", "damaged"),
        (b"", "empty"),
    ],
)
def test_other_files_are_refused(content, says):
    with pytest.raises(BadFile, match=says):
        reading.read(upload("a.docx", content))


def test_a_photo_loses_the_place_it_was_taken():
    out, exif = io.BytesIO(), Image.Exif()
    exif[0x0112] = 6  # on its side
    exif.get_ifd(0x8825)[2] = (52.0, 5.0, 0.0)
    Image.new("RGB", (40, 80), "red").save(out, "JPEG", exif=exif)
    kind, content = reading.read(upload("a.jpg", out.getvalue()))
    with Image.open(content) as kept:
        assert kind == "jpg" and kept.size == (80, 40) and not kept.getexif()


def test_text_is_shown_as_text(robin, add, book):
    add(file=upload("note.txt", "Café <b>".encode("cp1252")))
    answer = robin.get(book.attachments.get().href)
    assert answer["Content-Type"] == "text/plain; charset=utf-8" and answer.getvalue().decode() == "Café <b>"


@pytest.mark.parametrize(
    ("name", "title"),
    [
        ("receipt\u202efdp.exe", "receiptfdp.pdf"), ('a"b\n/c.PDF', "a b c.pdf"), ("..", "file.pdf"),
        ("x" * 300, "x" * 110 + ".pdf"),
    ],
)  # fmt: skip
def test_names(name, title):
    assert reading.title(name, "pdf") == title


def test_there_is_only_so_much_room(robin, add, book, monkeypatch):
    monkeypatch.setattr(keeping, "MB", 40)
    siteconfig.save("files_mb", "1")
    add()
    assert "take more than" in add(file=upload("b.pdf", PDF + b"2")).text
    assert len(stored()) == book.attachments.count() == 1
    siteconfig.save("files_mb", "0")
    assert "Add a receipt" not in robin.get(reverse("item", args=[book.pk])).text
    assert "doesn&#x27;t keep files" in add(file=upload("b.pdf", PDF + b"2")).text


def test_nothing_is_left_when_saving_fails(book, people, monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError

    monkeypatch.setattr(keeping, "put", fail)
    kept = []
    save = default_storage.save
    monkeypatch.setattr(default_storage, "save", lambda name, content: kept.append(name) or save(name, content))
    with pytest.raises(RuntimeError):
        keeping.add(book, upload(), by=people["robin"], what="receipt")
    assert kept and not default_storage.exists(kept[0]) and not StoredFile.objects.exists()


def test_a_file_that_is_gone(robin, add, book):
    add()
    keeping.remove(StoredFile.objects.get().name)
    assert keeping.missing() == 1
    assert robin.get(book.attachments.get().href).status_code == 404


def test_an_export_has_the_files_someone_may_see(client, add, book, shelf, people):
    add(), add(what="rules", file=upload("rules.pdf", PDF + b"2"), shared="1")
    shelf.memberships.create(user=people["sam"], role="viewer")

    def export(person, **more):
        client.force_login(person)
        return client.get(reverse("export_file"), {"collection": shelf.pk, "format": "json", **more})

    def things(content):
        return json.loads(content)["collections"][0]["items"][0]["files"]

    assert [one["name"] for one in things(export(people["robin"]).content)] == ["receipt.pdf", "rules.pdf"]
    assert [one["name"] for one in things(export(people["sam"]).content)] == ["rules.pdf"]
    for person, count in ((people["robin"], 2), (people["sam"], 1)):
        whole = zipfile.ZipFile(io.BytesIO(export(person, papers="1").getvalue()))
        assert whole.testzip() is None
        [document] = [name for name in whole.namelist() if name.endswith(".json")]
        named = [one["file"] for one in things(whole.read(document))]
        assert len(named) == count and set(named) == set(whole.namelist()) - {document}
        assert whole.read(named[-1]) == PDF + b"2"


def test_a_zip_file_with_an_endless_list_of_contents(tmp_path, monkeypatch):
    """Python would need gigabytes of memory for a long one, before anything could be said about it."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as made:
        made.writestr("word/document.xml", "x")
        made.writestr("export.json", json.dumps({"format": MARK, "format_version": 1}))
        for number in range(3000):
            made.writestr(f"{number:0>800}", "")
    content = out.getvalue()
    with pytest.raises(BadFile, match="damaged"):
        reading.read(upload("a.docx", content))
    with pytest.raises(BadFile, match="damaged"):
        File(content).names  # noqa: B018 - it opens the file
    (tmp_path / "export.zip").write_bytes(content)
    Export(tmp_path / "export.zip").close()  # these can be longer, for all the pictures in them
    monkeypatch.setattr("hoardstuff.importing.reading.MOST_LISTED", 1024 * 1024)
    with pytest.raises(BadFile, match="damaged"):
        Export(tmp_path / "export.zip")
