import io
import math
import re
from datetime import timedelta

import numpy as np
import pytest
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from hoardstuff_service_musicbrainz import MusicBrainz
from PIL import Image, ImageDraw

from hoardstuff.inventory import copies, covers, cropping, details, looks, spines
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.lookup import Candidate
from hoardstuff.lookup.spine import Spine

ARCHIVE = "https://archive.org/download/mbid-abc/index.json"


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def album(people):
    shelf = Collection.objects.create(
        owner=people["robin"], name="Music", type=CollectionType.objects.get(slug="music")
    )
    return Item.objects.create(
        collection=shelf, title="Homogenic", maker="Björk", data={"format": "CD"}, source="musicbrainz",
        source_id="abc",
    )  # fmt: skip


def scan(size, *areas) -> bytes:
    """A black picture with areas of other colours: (box, colour)."""
    whole = Image.new("RGB", size)
    for box, color in areas:
        whole.paste(color, box)
    out = io.BytesIO()
    whole.save(out, "PNG")
    return out.getvalue()


def box(left, top, right, bottom) -> dict:
    return corners((left, top), (right, top), (right, bottom), (left, bottom))


def corners(*places) -> dict:
    names = ("one", "two", "three", "four")
    return {
        f"{name}_{axis}": n
        for name, place in zip(names, places, strict=True)
        for axis, n in zip("xy", place, strict=True)
    }


def stored(item) -> Image.Image:
    with default_storage.open(covers.path(item.spine)) as kept:
        return Image.open(io.BytesIO(kept.read())).convert("RGB")


def archive(web, *types, picture=b""):
    web.answers[ARCHIVE] = {
        "images": [
            {"types": ["Front"], "image": "http://coverartarchive.org/release/abc/1.jpg"},
            {"types": list(types), "image": "http://coverartarchive.org/release/abc/2.jpg",
             "thumbnails": {"1200": "http://coverartarchive.org/release/abc/2-1200.jpg"}},
        ]
    }  # fmt: skip
    web.answers["https://coverartarchive.org/release/abc/2-1200.jpg"] = picture


def test_a_photo_becomes_the_spine(client, people, book, django_capture_on_commit_callbacks):
    client.force_login(people["robin"])
    photo = SimpleUploadedFile(
        "spine.png", scan((400, 300), ((40, 120, 360, 180), "red"), ((40, 120, 60, 180), "lime"))
    )
    answer = client.post(reverse("item_spine", args=[book.pk]), {"picture": photo})
    picture = book.pictures.get()
    assert answer.url == reverse("spine_cut", args=[book.pk, picture.pk])
    assert client.get(answer.url).status_code == 200
    edges = box(10, 40, 90, 60)
    client.post(answer.url, edges)
    book.refresh_from_db()
    assert book.spine_own and book.spine_ratio == pytest.approx(60 / 320) and not book.cover
    # It lay on its side, and what was left is on top now.
    kept = stored(book)
    assert kept.height > kept.width
    assert kept.getpixel((kept.width // 2, 5))[1] > 200 and kept.getpixel((kept.width // 2, kept.height // 2))[0] > 200
    first = book.spine
    page = client.get(reverse("collection", args=[book.collection_id])).content.decode()
    assert book.spine_href in page and "The Hobbit</span>" in page
    assert client.get(book.spine_href).status_code == 200

    with django_capture_on_commit_callbacks(execute=True):
        client.post(answer.url, edges | {"over": "on"})
    book.refresh_from_db()
    assert stored(book).getpixel((5, 5))[0] > 200  # the other end
    assert default_storage.exists(covers.path(first))  # for a while, so that it can come back

    last = book.spine
    with django_capture_on_commit_callbacks(execute=True):
        client.post(reverse("item_spine", args=[book.pk]), {"remove": "1"})
    book.refresh_from_db()
    assert not book.spine and not book.spine_own and default_storage.exists(covers.path(last))
    assert book.pictures.count() == 1


@pytest.mark.parametrize(
    "edges",
    [
        box(60, 0, 60, 100),
        box(0, 0, 100, 100),  # a square
        box(0, 0, 1, 1),
        corners((0, 0), (20, 0), (5, 10), (0, 90)),  # one corner is inside the others
        box(-5, 0, 50, 100),
        box("nan", 0, 50, 100),
        {},
    ],
)
def test_what_is_no_spine(client, people, book, picture, edges):
    client.force_login(people["robin"])
    kept = covers.add(book, covers.read(picture(size=(400, 400))))
    answer = client.post(reverse("spine_cut", args=[book.pk, kept.pk]), edges)
    assert answer.status_code == 200 and b'class="err"' in answer.content
    book.refresh_from_db()
    assert not book.spine


def photo_of(place, size=(900, 1200)) -> Image.Image:
    """A spine with bands and a title, on a table, with its corners at these places in the photo."""
    grain = Image.effect_noise(size, 22).convert("RGB")
    photo = Image.blend(Image.new("RGB", size, "#b08a5a"), grain, 0.2)
    ImageDraw.Draw(photo).rectangle((0, 0, size[0], size[1] // 9), fill="#e8e2d0")  # the wall behind it
    spine = Image.new("RGB", (120, 800), "#1f3f74")
    pen = ImageDraw.Draw(spine)
    pen.rectangle((0, 0, 120, 60), fill="#d02020")
    pen.rectangle((0, 640, 120, 660), fill="#e0c040")
    for y in range(140, 560, 40):
        pen.rectangle((35, y, 85, y + 22), fill="white")
    inverse = Image.new("L", spine.size, 255)
    # Pillow wants to know where each place of the photo is on the spine.
    flat = [(0, 0), (120, 0), (120, 800), (0, 800)]
    rows, sums = [], []
    for (x, y), (u, v) in zip(place, flat, strict=True):
        rows += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
        sums += [u, v]
    how = tuple(np.linalg.solve(np.array(rows, float), np.array(sums, float)))
    there = [some.transform(size, Image.Transform.PERSPECTIVE, how) for some in (spine, inverse)]
    photo.paste(there[0], mask=there[1])
    return photo


@pytest.mark.parametrize(
    "place",
    [
        [(390, 180), (510, 180), (510, 1000), (390, 1000)],
        [(300, 200), (425, 175), (590, 960), (470, 990)],  # held askew
        [(400, 220), (520, 230), (490, 1010), (420, 1000)],  # from above, so it gets narrower
        [(120, 640), (110, 520), (810, 500), (800, 610)],  # lying, its top on the left
    ],
)
def test_the_spine_in_a_photo_is_found_and_straightened(place):
    photo = photo_of(place)
    found = spines.guesses(photo)[0]
    right = cropping.around([(x / 9, y / 12) for x, y in place])
    assert all(math.dist(one, other) < 1.5 for one, other in zip(found, right, strict=True)), found
    straight = spines.straighten(photo, found)
    wide, high = straight.size
    assert wide < high
    red, blue, gold = (straight.getpixel((wide // 8, round(high * part))) for part in (0.03, 0.5, 0.8125))
    assert red[0] > 150 > red[2] and blue[2] > blue[0] and gold[0] > 150 > gold[2]
    assert straight.getpixel((wide * 7 // 8, high - 12))[2] > 80
    turned = spines.straighten(photo, found, over=True)
    assert turned.getpixel((wide // 2, round(high * 0.97)))[0] > 150


def test_the_corners_may_come_in_any_order():
    photo = photo_of([(300, 200), (425, 175), (590, 960), (470, 990)])
    places = [(33.3, 16.7), (47.2, 14.6), (65.6, 80), (52.2, 82.5)]
    same = spines.straighten(photo, places)
    for order in ([1, 2, 3, 0], [3, 2, 1, 0], [0, 2, 1, 3]):
        assert spines.straighten(photo, [places[i] for i in order]).tobytes() == same.tobytes()


def test_nothing_to_find(client, people, book):
    assert spines.guesses(Image.new("RGB", (900, 1200), "white")) == []
    assert len(spines.guesses(Image.new("RGB", (100, 1200), "white"))) == 1  # cut out before
    kept = covers.add(book, Image.new("RGB", (900, 1200), "white"))
    client.force_login(people["robin"])
    page = client.get(reverse("spine_cut", args=[book.pk, kept.pk])).content.decode()
    assert "be found" in page and "data-guesses" not in page and 'value="35' in page


def test_another_place_to_try(client, people, book):
    kept = covers.add(book, photo_of([(390, 180), (510, 180), (510, 1000), (390, 1000)]))
    client.force_login(people["robin"])
    address = reverse("spine_cut", args=[book.pk, kept.pk])
    first, second = (client.get(address, {"guess": n}).content.decode() for n in ("0", "1"))
    outline = re.compile(r'points="([^"]+)"')
    assert 'href="?guess=1"' in first and outline.search(first)[1] != outline.search(second)[1]
    assert client.get(address, {"guess": "999"}).status_code == client.get(address, {"guess": "x"}).status_code == 200


def test_only_who_can_change_it(client, people, book, picture):
    kept = covers.add(book, covers.read(picture()))
    book.collection.memberships.create(user=people["sam"], role="viewer")
    client.force_login(people["sam"])
    assert client.get(reverse("item_spine", args=[book.pk])).status_code == 403
    assert client.post(reverse("spine_cut", args=[book.pk, kept.pk])).status_code == 403


def test_a_public_link_shows_the_spine_and_not_the_photo(client, book, picture):
    kept = covers.add(book, covers.read(picture()))
    spines.keep(book, Image.new("RGB", (30, 200)), own=True)
    book.collection.public_token = "a-token"
    book.collection.save()
    page = client.get(reverse("public", args=["a-token"]) + "?view=shelf").content.decode()
    address = reverse("public_cover", args=["a-token", book.pk, book.spine])
    assert address in page and client.get(address).status_code == 200
    assert client.get(reverse("public_cover", args=["a-token", book.pk, kept.name])).status_code == 404


@pytest.mark.parametrize("ratio, width", [(0.005, looks.THINNEST), (0.2, 0), (0.9, looks.WIDEST)])
def test_real_and_drawn_ones_fit_one_shelf(book, ratio, width):
    drawn = looks.of(book)
    book.spine, book.spine_ratio = "x.jpg", ratio
    real = looks.of(book)
    assert real.real and not drawn.real
    assert real.width == (width or round(drawn.height * ratio)) and real.height <= drawn.height


@pytest.mark.parametrize(
    "types, size, comes",
    [
        (["Spine"], (1200, 66), True),
        (["Spine"], (900, 600), False),  # more than a spine
        (["Back", "Spine"], (1200, 938), True),
        (["Back", "Spine"], (1200, 1200), False),  # not a CD's
        (["Back"], (1200, 938), False),
    ],
)
def test_the_source_has_one(web, album, types, size, comes):
    edge = ((size[0] - 40, 0, *size), "red")
    archive(web, *types, picture=scan(size, edge))
    spines.fetch_spines()
    album.refresh_from_db()
    assert bool(album.spine) is comes and not album.spine_own and album.spine_asked_at
    if types == ["Back", "Spine"] and comes:
        assert album.spine_ratio == pytest.approx(6.5 / 118, abs=0.005)
        assert stored(album).getpixel((25, 300))[0] > 200
    asked = len(web.asked)
    spines.fetch_spines()
    assert len(web.asked) == asked


def test_which_are_asked_for(web, album, book):
    """Not a digital one, one that someone decided about, or one from a source without spines."""
    archive(web, "Spine", picture=scan((1200, 66)))
    Item.objects.filter(pk=album.pk).update(spine_own=True)
    spines.fetch_spines()
    Item.objects.filter(pk=album.pk).update(spine_own=False, data={"format": "Digital"})
    spines.fetch_spines()
    assert not web.asked
    Item.objects.filter(pk=album.pk).update(data={"format": "CD"})
    spines.fetch_spines()
    assert not web.asked
    Item.objects.filter(pk=album.pk).update(spine_asked_at=timezone.now() - timedelta(days=100))
    spines.fetch_spines()
    album.refresh_from_db()
    assert album.spine


def test_a_source_that_is_down_is_asked_later(album):
    spines.fetch_spines()  # no network
    album.refresh_from_db()
    assert album.spine_asked_at is None


def test_the_sources_stays_away_once_removed(album):
    spines.keep(album, Image.new("RGB", (30, 400)), own=False)
    spines.drop(album)
    album.refresh_from_db()
    assert not album.spine and album.spine_own


def test_another_edition_loses_the_sources_spine(album):
    spines.keep(album, Image.new("RGB", (30, 400)), own=False)
    with details.changing(album):
        details.take(album, Candidate("Homogenic", "musicbrainz", "another"))
    album.refresh_from_db()
    assert not album.spine and not album.spine_own
    spines.keep(album, Image.new("RGB", (30, 400)), own=True)
    with details.changing(album):
        details.take(album, Candidate("Homogenic", "musicbrainz", "a third"))
    album.refresh_from_db()
    assert album.spine


def test_a_copy_has_a_file_of_its_own(people, book, django_capture_on_commit_callbacks):
    book.copies = 2
    book.save()
    spines.keep(book, Image.new("RGB", (30, 200)), own=True)
    apart = copies.set_apart(book, by=people["robin"])
    apart.refresh_from_db()
    assert apart.spine and apart.spine != book.spine and apart.spine_ratio == book.spine_ratio
    with django_capture_on_commit_callbacks(execute=True):
        book.delete()
    assert default_storage.exists(covers.path(apart.spine)) and not default_storage.exists(covers.path(book.spine))


def test_out_and_back_in(people, book):
    from hoardstuff.exporting.gather import Export
    from hoardstuff.plugins.our_export import record_of

    spines.keep(book, Image.new("RGB", (30, 200)), own=True)
    made = Export(people["robin"], [book.collection], pictures=True)
    thing = made.document["collections"][0]["items"][0]
    assert made.files[thing["spine"]["file"]] == covers.path(book.spine)

    class File:
        inside = staticmethod(lambda name: default_storage.open(made.files[name]).read())

    from hoardstuff.importing import saving

    empty = Collection.objects.create(owner=people["robin"], name="New", type=book.collection.type)
    saving.bring_in(empty, [("hoardstuff", record_of(thing, "x", 1, "", File))], by=people["robin"])
    assert empty.items.get().spine


def test_what_the_archive_says(web, db):
    web.answers[ARCHIVE] = {"images": [{"types": ["Spine"], "image": "http://coverartarchive.org/release/abc/2.jpg"}]}
    assert MusicBrainz.spine("abc") == Spine("https://coverartarchive.org/release/abc/2.jpg")
    assert MusicBrainz.spine("unknown") is None


def test_a_spine_that_was_kept_can_be_read_again(book):
    """That of an LP is narrower than any cover may be."""
    spines.keep(book, Image.new("RGB", (30, 3000)), own=True)
    with default_storage.open(covers.path(book.spine)) as kept:
        raw = kept.read()
    assert spines.read(raw).size == (8, 800)
    with pytest.raises(covers.BadPicture):
        covers.read(raw)
