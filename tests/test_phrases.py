"""Searching pictures for any phrase: the half that reads with weights that mean nothing, and who finds what."""

import io
import struct
from importlib import import_module

import numpy as np
import pytest
from django.core.cache import cache
from django.urls import reverse

from hoardstuff import siteconfig
from hoardstuff.inventory import covers
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.plugins import running
from hoardstuff.seeing import fetching, looking, phrases
from hoardstuff.seeing.models import Look

SIGHT = running.sight().feature
model, reading = (import_module(f"hoardstuff_plugin_picture_keywords.{name}") for name in ("model", "reading"))

WIDE, DEEP, HEADS = 24, 2, 2
SMALL = fetching.models()["small"].name
SPELLED = [f"<0x{byte:02X}>" for byte in range(256)]
KNOWN = ["<pad>", "<eos>", *SPELLED, *"▁abcdefgh", "ca", "ab", "cab", "▁cab", "▁c", "bad"]


def part(field: int, found: bytes) -> bytes:
    return bytes([field << 3 | 2, len(found)]) + found


def pieces() -> bytes:
    """A file of SentencePiece. The longer a piece, the better, but "ab" is better than all."""
    scores = [-1.0 if piece == "ab" else -10.0 + len(piece) for piece in KNOWN]
    return b"".join(
        part(1, part(1, piece.encode()) + b"\x15" + struct.pack("<f", score))
        for piece, score in zip(KNOWN, scores, strict=True)
    )


def weights() -> bytes:
    chance, each, block = np.random.default_rng(1), WIDE // HEADS, "Encoder_0/encoderblock"
    found = {"t": (1,), "Embed_0/embedding": (len(KNOWN), WIDE), "pos_embedding": (1, reading.LONGEST, WIDE)}
    found |= {"head/kernel": (WIDE, WIDE), "head/bias": (WIDE,)}
    found |= {f"Encoder_0/encoder_norm/{part}": (WIDE,) for part in ("scale", "bias")}
    for number in range(2):
        found |= {f"{block}/LayerNorm_{number}/{part}": (DEEP, WIDE) for part in ("scale", "bias")}
    for number, (come, go) in enumerate(((WIDE, 32), (32, WIDE))):
        found[f"{block}/MlpBlock_0/Dense_{number}/kernel"] = (DEEP, come, go)
        found[f"{block}/MlpBlock_0/Dense_{number}/bias"] = (DEEP, go)
    attend = f"{block}/MultiHeadDotProductAttention_0"
    for part in ("query", "key", "value"):
        found |= {f"{attend}/{part}/kernel": (DEEP, WIDE, HEADS, each), f"{attend}/{part}/bias": (DEEP, HEADS, each)}
    found |= {f"{attend}/out/kernel": (DEEP, HEADS, each, WIDE), f"{attend}/out/bias": (DEEP, WIDE)}
    out = io.BytesIO()
    np.savez(out, **{f"params/txt/{name}": chance.normal(0, 0.3, shape).astype("f4") for name, shape in found.items()})
    return out.getvalue()[: out.getvalue().index(b"PK\1\2")]  # without the list of contents


def converted(file):
    with file.open("wb") as out:
        SIGHT.convert(np.frombuffer(weights(), np.uint8), out, True, pieces())
    return fetching.opened(file)


@pytest.fixture
def reads(tmp_path):
    return reading.Read(converted(tmp_path / "out"))


def test_a_phrase_is_split_into_pieces_it_knows(reads):
    def split(phrase):
        return [KNOWN[number] for number in reads.split(phrase)]

    assert split("a cab") == ["a", "▁cab"]  # by way of "ab" and "cab"
    assert split("bad") == ["b", "a", "d"]  # there is a piece for it, but none for a part of it
    assert split("aé") == ["a", "<0xC3>", "<0xA9>"]


def test_a_phrase_gets_numbers(reads):
    one, other = reads.read("a cab"), reads.read("bad")
    assert one.shape == (WIDE,) and np.isclose(np.linalg.norm(one), 1, atol=1e-5)
    assert not np.allclose(one, other, atol=1e-3) and np.array_equal(one, reads.read("a cab"))
    assert np.isfinite(reads.read("abcdefgh " * 25)).all()  # more pieces than it reads


def test_all_rows_of_the_pieces_keep_their_numbers(tmp_path, monkeypatch, reads):
    monkeypatch.setattr(model, "ROWS", 7)
    assert np.allclose(reading.Read(converted(tmp_path / "again")).read("a cab"), reads.read("a cab"), atol=1e-6)


@pytest.mark.parametrize("asked", ["", "ab", "9780261103573", "a" * 201])
def test_not_everything_is_a_phrase(asked):
    assert not phrases.tidy(asked)


@pytest.mark.parametrize("size", fetching.models())
def test_what_is_usual_is_there_for_each_size(size):
    name = fetching.models()[size].name
    middle, apart, all_words, _usually = SIGHT.judge_of(name)._phrases
    assert np.allclose(apart, apart.T) and np.linalg.eigvalsh(apart.astype("f8")).min() > -1e-4
    rows = np.random.default_rng(2).normal(size=(3, len(middle))).astype("f4")
    assert all_words.shape == middle.shape and np.isfinite(SIGHT.fit(name, rows[0], rows)).all()


# ---- the search


@pytest.fixture
def wall(people, settings, tmp_path, monkeypatch, picture):
    """Two paintings of Robin's and one of Sam's, on a server that can search for phrases. The first fits any phrase
    best, the second well, and `wall.fits` has how well."""
    settings.DATA_DIR = tmp_path
    cache.clear()
    for key in ("keywords", "picture_search"):
        siteconfig.save(key, "true")
    fetching.folder().mkdir()
    fetching.reader().file_here.write_bytes(b"model")
    kind = CollectionType.objects.create(slug="art-here", name="Paintings", noun="painting", created_by=people["robin"])
    walls = [Collection.objects.create(owner=people[who], name=f"{who}'s", type=kind) for who in ("robin", "sam")]
    made = []
    for shelf, title in ((walls[0], "Pond"), (walls[0], "Leaving"), (walls[1], "Secret")):
        item = Item.objects.create(collection=shelf, title=title, added_by=shelf.owner)
        covers.add(item, covers.read(picture()))
        numbers = np.zeros(768, "<i2")
        numbers[len(made)] = 1
        Look.objects.create(picture=item.pictures.get(), model=SMALL, numbers=numbers.tobytes())
        made.append(item)
    walls[0].things, walls[0].fits, walls[0].read = made, [5.0, 4.0, 9.0], []

    def fit(_name, _phrase, pictures):
        return np.array([walls[0].fits[at] for at in np.argmax(pictures, axis=1)])

    class Read:
        def __init__(self, file):
            assert bytes(file) == b"model"

        def read(self, phrase):
            walls[0].read.append(phrase)
            return np.ones(768, "f4")

    monkeypatch.setattr(running.sight().feature, "fit", fit)  # not SIGHT: another test may have loaded it again
    monkeypatch.setattr(reading, "Read", Read)
    return walls[0]


def found(client, phrase="A  Boat", part="sure"):
    return [item.title for item in client.get(reverse("search_pictures"), {"q": phrase}).context[part]]


def test_a_phrase_finds_what_someone_may_see(client, people, wall):
    client.force_login(people["robin"])
    assert found(client) == ["Pond", "Leaving"]
    assert wall.read == ["a boat", "a painting of a boat", "a photo of a boat", "a drawing of a boat"]
    wall.fits[:2] = 3.0, 6.0
    assert found(client, "a boat") == ["Leaving"] and len(wall.read) == 4  # its numbers are kept
    assert found(client, "a boat", "perhaps") == ["Pond"]
    wall.fits[:2] = 1.0, 1.0
    page = client.get(reverse("search_pictures"), {"q": "a boat"}, headers={"X-Part": "1"}).content.decode()
    assert "No picture clearly looks like “a boat”" in page and "<html" not in page
    client.logout()
    assert client.get(reverse("search_pictures"), {"q": "a boat"}).status_code == 302


def test_the_search_page_asks_for_it(client, people, wall):
    client.force_login(people["robin"])
    where = f'data-part="{reverse("search_pictures")}?q=a%20boat"'
    assert where in client.get(reverse("search"), {"q": "a boat"}).content.decode()
    assert not wall.read  # the page itself doesn't wait for it
    assert "data-part" not in client.get(reverse("search"), {"q": "9780261103573"}).content.decode()
    siteconfig.save("picture_search", "")
    assert "data-part" not in client.get(reverse("search"), {"q": "a boat"}).content.decode()
    assert client.get(reverse("search_pictures"), {"q": "a boat"}).status_code == 404


def test_what_the_search_found_itself_isnt_repeated(client, people, wall):
    client.force_login(people["robin"])
    assert found(client, "pond") == ["Leaving"]
    wall.fits[1] = 1.0
    where = reverse("search_pictures")
    assert "No other picture clearly looks like “pond”" in client.get(where, {"q": "pond"}).content.decode()
    asked = {"q": "pond", "type": "art-here"}  # narrowed down, which pictures alone can't be
    assert "data-part" not in client.get(reverse("search"), asked).content.decode()


def test_its_download_follows_the_switch(people, wall, monkeypatch):
    asked = []
    monkeypatch.setattr(fetching, "fetch", lambda until, wanted=None: asked.append(wanted) or fetching.folder())
    looking.recognize_pictures()
    assert asked == [None, fetching.reader()]
    siteconfig.save("picture_search", "")
    looking.recognize_pictures()
    assert len(asked) == 3 and not fetching.reader().file_here.exists()


def test_the_settings_say_how_far_it_is(client, people, wall):
    client.force_login(people["alex"])
    fetching.chosen().file_here.touch()
    assert "can search the pictures for any phrase" in client.get(reverse("keywords")).content.decode()
    fetching.reader().file_here.unlink()
    assert "read phrases is being downloaded: 0%" in client.get(reverse("keywords")).content.decode()
    fetching._failed(fetching.AWAY, fetching.reader())
    page = client.get(reverse("keywords")).content.decode()
    assert "The download was interrupted." in page and "Try again" in page
