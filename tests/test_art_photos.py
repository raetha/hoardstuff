"""Photos of art: finding the image and its frame, cutting both out, and taking keywords from the image alone."""

import io
import re

import numpy as np
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image, ImageDraw

from hoardstuff.inventory import artwork, covers
from hoardstuff.inventory.models import Action, Collection, CollectionType, Item, Picture
from hoardstuff.seeing import keeping

pytestmark = pytest.mark.django_db
IMAGE, FRAME = [(300, 260), (905, 275), (890, 720), (290, 730)], [(220, 180), (990, 190), (970, 805), (210, 815)]
AROUND = Picture.Cut.AROUND


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def art(people):
    kind = CollectionType.objects.get(slug="art", builtin=True)
    shelf = Collection.objects.create(name="Walls", type=kind, owner=people["alex"])
    return Item.objects.create(collection=shelf, title="Dunes", owner=people["alex"], added_by=people["alex"])


def photo(framed: bool = True) -> Image.Image:
    """A painting on a wall, a little from the side."""
    grain = np.random.default_rng(3).integers(-6, 6, (900, 1200, 1))
    wall = Image.new("RGB", (1200, 900), "#d8cdbd")
    draw = ImageDraw.Draw(wall)
    if framed:
        draw.polygon(FRAME, "#4a2412")
    draw.polygon(IMAGE, "#8fa0c8" if framed else "#3b4f86")
    draw.ellipse((420, 380, 600, 520), "#e9e4c0")
    draw.polygon([(380, 680), (560, 560), (760, 690)], "#5d8a4c")
    return Image.fromarray((np.asarray(wall).astype(int) + grain).clip(0, 255).astype("uint8"))


def sent(picture) -> SimpleUploadedFile:
    out = io.BytesIO()
    picture.save(out, "JPEG", quality=92)
    return SimpleUploadedFile("photo.jpg", out.getvalue(), "image/jpeg")


def near(corners, places, size=(1200, 900)) -> bool:
    return all(
        abs(x * size[0] / 100 - at_x) < 9 and abs(y * size[1] / 100 - at_y) < 9
        for (x, y), (at_x, at_y) in zip(corners, places, strict=True)
    )


def corners(name, places, size=(1200, 900)) -> dict:
    return {
        f"{name}-{corner}_{axis}": 100 * place["xy".index(axis)] / size["xy".index(axis)]
        for corner, place in zip(("one", "two", "three", "four"), places, strict=True)
        for axis in "xy"
    }


def cut_page(thing, picture=None) -> str:
    return reverse("art_cut", args=[thing.pk, (picture or thing.pictures.first()).pk])


def test_the_image_and_its_frame_are_found():
    image, frame = artwork.look(photo())
    assert near(image, IMAGE) and near(frame, FRAME)


def test_without_a_frame():
    image, frame = artwork.look(photo(framed=False).crop((200, 150, 1000, 850)))
    assert near(image, [(x - 200, y - 150) for x, y in IMAGE], (800, 700)) and frame is None


def test_a_photo_of_nothing_but_the_image():
    small = np.random.default_rng(1).integers(0, 255, (6, 8, 3)).astype("uint8")
    assert artwork.look(Image.fromarray(small).resize((800, 600))) == (None, None)
    assert artwork.look(Image.new("RGB", (400, 300), "#888")) == (None, None)


def test_two_pictures_take_the_place_of_the_photo(client, people, art):
    client.force_login(people["alex"])
    there = client.post(reverse("picture_add", args=[art.pk]), {"picture": sent(photo()), "caption": "In the hall"})
    given = art.pictures.get()
    assert there.url == cut_page(art)
    page = client.get(there.url).content.decode()
    assert 'name="framed" value="1" checked' in page
    data = dict(re.findall(r'name="((?:image|frame)-\w+_[xy])"[^>]*?value="([\d.]+)"', page))
    data |= dict(
        (name, value) for value, name in re.findall(r'value="([\d.]+)"[^>]*?name="((?:image|frame)-\w+)"', page)
    )
    assert len(data) == 16
    assert client.post(there.url, {**data, "framed": "1"}).url == reverse("item", args=[art.pk])
    art.refresh_from_db()
    image, frame = art.pictures.all()
    assert (image.cut, image.caption, frame.cut, frame.caption) == ("image", "In the hall", "around", "With its frame")
    assert art.cover == image.name
    assert abs(image.width - 607) < 15 and abs(frame.width - 765) < 15
    assert Picture.everything.get(pk=given.pk).dropped_at
    # All of it is one change, which can be undone.
    client.post(reverse("undo", args=[Action.objects.latest("pk").pk]))
    art.refresh_from_db()
    assert art.cover == given.name and [one.pk for one in art.pictures.all()] == [given.pk]


def test_the_photo_can_stay_and_more_photos_are_left_alone(client, people, art):
    client.force_login(people["alex"])
    given = covers.add(art, photo(), by=people["alex"])
    client.post(cut_page(art), {**corners("image", IMAGE), "whole": "1"})
    assert [(one.pk == given.pk, one.cut) for one in art.pictures.all()] == [(True, "around"), (False, "image")]
    there = client.post(reverse("picture_add", args=[art.pk]), {"picture": sent(photo()), "caption": "The signature"})
    assert there.url == reverse("item", args=[art.pk])


def test_a_photo_that_is_the_image_is_kept_as_it_is(client, people, art):
    client.force_login(people["alex"])
    given = covers.add(art, photo(), by=people["alex"])
    client.post(cut_page(art), corners("image", [(0, 0), (1200, 0), (1200, 900), (0, 900)]))
    assert [(one.pk, one.cut) for one in art.pictures.all()] == [(given.pk, "image")]


def test_what_cannot_be_cut(client, people, art, book):
    client.force_login(people["alex"])
    covers.add(art, photo(), by=people["alex"])
    crossed = client.post(cut_page(art), {**corners("image", [IMAGE[0]] * 4)})
    assert "can&#x27;t be used" in crossed.content.decode() and art.pictures.count() == 1
    for _more in range(covers.MOST - 1):
        covers.add(art, Image.new("RGB", (60, 60)))
    full = client.post(cut_page(art), {**corners("image", IMAGE), "whole": "1"})
    assert "up to 12 pictures" in full.content.decode() and art.pictures.count() == covers.MOST
    other = covers.add(book, photo(), by=people["alex"])
    assert client.get(cut_page(book, other)).status_code == 404
    client.force_login(people["sam"])
    assert client.get(cut_page(art)).status_code == 404


def test_adding_art_with_a_photo_goes_on_to_cut_it(client, people, art):
    client.force_login(people["alex"])
    add = reverse("item_new", args=[art.collection_id])
    there = client.post(add, {"save": "1", "title": "Waves", "copies": "1", "cover_file": sent(photo())})
    waves = Item.objects.get(title="Waves")
    assert there.url == cut_page(waves)
    edited = client.post(
        reverse("item_edit", args=[art.pk]), {"title": "Dunes", "copies": "1", "cover_file": sent(photo())}
    )
    assert edited.url == cut_page(art)


def test_keywords_come_from_the_image_while_it_is_there(art):
    around = covers.add(art, photo(), cut=AROUND)
    detail = covers.add(art, photo())
    assert set(keeping.telling()) == {around, detail}
    image = covers.add(art, photo(), cut="image")
    assert set(keeping.telling()) == {detail, image}
    covers.drop(art, image)
    assert set(keeping.telling()) == {around, detail}
