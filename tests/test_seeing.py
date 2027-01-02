"""Keywords from pictures: the model with weights that mean nothing, and what is done with what it says."""

import hashlib
import io
import time
from dataclasses import replace
from importlib import import_module

import numpy as np
import pytest
import requests
from django.urls import reverse

from hoardstuff import needs, packages, siteconfig
from hoardstuff.inventory import covers, history, undoing
from hoardstuff.inventory.models import Action, Collection, CollectionType, Item
from hoardstuff.lists.keeping import favorites_of, put
from hoardstuff.plugins import running
from hoardstuff.seeing import fetching, found_by, keeping, looking, words_for
from hoardstuff.seeing.models import Keywords, Look

SIGHT = running.sight().feature
judging, model, words = (
    import_module(f"hoardstuff_plugin_picture_keywords.{name}") for name in ("judging", "model", "words")
)

WIDE, DEEP, HEADS = 24, 2, 2
SMALL = fetching.models()["small"].name


def weights() -> bytes:
    """A file such as Google's, but tiny: the half that looks, and then the start of the half that reads."""
    chance, each = np.random.default_rng(1), WIDE // HEADS
    found = {"b": (1,), "img/embedding/kernel": (8, 8, 3, WIDE), "img/embedding/bias": (WIDE,)}
    found |= {"img/pos_embedding": (1, 4, WIDE), "img/MAPHead_0/probe": (1, 1, WIDE)}
    found |= {f"img/Transformer/encoder_norm/{part}": (WIDE,) for part in ("scale", "bias")}
    for name, layers, norms in (("Transformer/encoderblock", (DEEP,), 2), ("MAPHead_0", (), 1)):
        for number in range(norms):
            found |= {f"img/{name}/LayerNorm_{number}/{part}": (*layers, WIDE) for part in ("scale", "bias")}
        for number, (come, go) in enumerate(((WIDE, 32), (32, WIDE))):
            found[f"img/{name}/MlpBlock_0/Dense_{number}/kernel"] = (*layers, come, go)
            found[f"img/{name}/MlpBlock_0/Dense_{number}/bias"] = (*layers, go)
        for part in ("query", "key", "value"):
            found[f"img/{name}/MultiHeadDotProductAttention_0/{part}/kernel"] = (*layers, WIDE, HEADS, each)
            found[f"img/{name}/MultiHeadDotProductAttention_0/{part}/bias"] = (*layers, HEADS, each)
        found[f"img/{name}/MultiHeadDotProductAttention_0/out/kernel"] = (*layers, HEADS, each, WIDE)
        found[f"img/{name}/MultiHeadDotProductAttention_0/out/bias"] = (*layers, WIDE)
    out = io.BytesIO()
    np.savez(out, **{f"params/{name}": chance.normal(0, 0.3, shape).astype("f4") for name, shape in found.items()})
    return out.getvalue()[: out.getvalue().index(b"PK\1\2")]  # without the list of contents


def test_the_model_sees_pictures_apart(tmp_path):
    with (tmp_path / "out").open("wb") as out:
        SIGHT.convert(np.frombuffer(weights(), np.uint8), out, False, None)
    see = model.See(fetching.opened(tmp_path / "out"))
    red, blue = np.full((see.side, see.side, 3), (255, 0, 0), np.uint8), np.full((see.side, see.side, 3), 7, np.uint8)
    both = see.look(np.stack([red, blue]))
    assert both.shape == (2, WIDE) and np.allclose(np.linalg.norm(both, axis=1), 1, atol=1e-5)
    assert not np.allclose(both[0], both[1], atol=1e-3)
    assert np.allclose(see.look(np.stack([blue] * 9 + [red]))[[9, 0]], both, atol=1e-4)  # whatever is beside it


@pytest.mark.parametrize("body", [b"<html>" * 100, weights()[:3000], b"PK\3\4" + bytes(26)])
def test_something_else_is_not_the_model(body):
    with pytest.raises(ValueError):  # noqa: PT011  BadModel, or numpy that has too little
        SIGHT.convert(np.frombuffer(body, np.uint8), io.BytesIO(), False, None)


# ---- the download


class Answer:
    def __init__(self, body: bytes, status: int):
        self.raw, self.status_code, self.is_redirect = io.BytesIO(body), status, False
        self.raw.read1 = lambda size, decode_content: self.raw.read(size)

    def __enter__(self):
        return self

    def __exit__(self, *gone):
        pass


@pytest.fixture
def google(settings, tmp_path, monkeypatch, db):
    """Google's file, in pieces. Whatever is put in `answers` comes first."""
    settings.DATA_DIR = tmp_path
    whole, asked, answers = weights(), [], []
    tiny = replace(fetching.models()["small"], size=len(whole), sha256=hashlib.sha256(whole).hexdigest())
    monkeypatch.setitem(fetching.models(), "small", tiny)
    monkeypatch.setattr(fetching, "PIECE", 10_000)
    monkeypatch.setattr(needs, "SPARE", 0)

    def get(url, headers, **more):
        first, last = map(int, headers["Range"].removeprefix("bytes=").split("-"))
        asked.append(first)
        return answers.pop(0) if answers else Answer(whole[first : last + 1], 206)

    monkeypatch.setattr(requests, "get", get)
    get.asked, get.answers = asked, answers
    return get


def test_the_download_goes_on_where_it_was(google):
    fetching.folder().mkdir()
    (fetching.folder() / "older.bin").write_bytes(b"from before an update")
    assert fetching.fetch(until=0) is None and not google.asked  # there was no time
    (fetching.folder() / f"{SMALL}.part").write_bytes(weights()[:10_000])
    assert 0 < fetching.percent() < 100
    file = fetching.fetch(time.monotonic() + 60)
    assert google.asked[0] == 10_000 and file == fetching.ready()
    assert [one.name for one in fetching.folder().iterdir()] == [file.name]


@pytest.mark.parametrize("answer", [Answer(b"busy", 503), Answer(b"all of it", 200), Answer(b"too short", 206)])
def test_a_download_that_fails_waits(google, answer):
    google.answers.append(answer)
    for _again in range(2):
        assert fetching.fetch(time.monotonic() + 60) is None
    assert len(google.asked) == 1 and fetching.problem()
    fetching.retry()
    assert not fetching.problem() and fetching.fetch(time.monotonic() + 60)


def test_another_file_is_refused(google, monkeypatch):
    monkeypatch.setitem(fetching.models(), "small", replace(fetching.models()["small"], sha256="0" * 64))
    assert fetching.fetch(time.monotonic() + 60) is None
    assert "isn't the model" in fetching.problem() and not fetching.percent()
    asked = len(google.asked)
    monkeypatch.setattr(fetching, "AGAIN", 0)
    assert fetching.fetch(time.monotonic() + 60) is None and len(google.asked) == asked  # not every hour again


def test_a_full_disk_is_told(google, monkeypatch):
    monkeypatch.setattr(needs, "SPARE", 1 << 60)
    assert fetching.fetch(time.monotonic() + 60) is None and not google.asked
    assert "room" in fetching.problem()


# ---- the words


@pytest.mark.parametrize("name", [one.name for one in fetching.models().values()])
def test_every_word_has_its_numbers(name):
    known = SIGHT.judge_of(name)
    assert known.keys == list(words.ALL), "run scripts/make_words.py"
    assert np.allclose(np.linalg.norm(known.said, axis=0), 1, atol=1e-3)


def test_no_word_is_there_twice():
    groups = (words.SUBJECTS, words.MORE, words.MEDIA, words.STYLES, words.KINDS, words.STONES)
    assert len(words.ALL) == sum(map(len, groups))
    assert set(words.BROADER) | set(words.BROADER.values()) <= set(words.ALL)
    assert not any("|" in key for key in words.ALL)


def like(*keys, name=SMALL):
    """The numbers of a picture with these things on it, and nothing else."""
    known = SIGHT.judge_of(name)
    wanted = known.usual + known.spread * np.isin(known.keys, keys) * 10
    said = known.said.astype("f8")
    # The nearest there is: with this many words, no picture fits all of them exactly.
    return (said @ np.linalg.solve(said.T @ said + 0.003 * np.eye(len(wanted)), wanted)).astype("f4")


def words_of(lookup: str):
    return words_for(CollectionType(builtin=True, lookup=lookup))


def judge(numbers, allowed):
    return SIGHT.judge(SMALL, numbers, allowed)


def test_only_words_that_fit_the_type():
    art, jewelry = words_of("art"), words_of("jewelry")
    assert "Flowers" in judge(like("Flowers"), art) and "Flowers" in judge(like("Flowers"), jewelry)
    assert "Earrings" in judge(like("Earrings"), jewelry)
    assert "Earrings" not in judge(like("Earrings"), art)
    assert not words_of("books") and judge(like("Horses"), words_of("books")) == []
    both = judge(like("Earrings", "Bracelet"), jewelry)
    assert len({"Earrings", "Bracelet"} & set(both)) == 1  # it is one or the other


def test_a_kind_comes_with_its_broader_word():
    art = words_of("art")
    assert {"Robin", "Birds"} <= set(judge(like("Robin"), art))
    torn = judge(like("Robin", "Sparrow"), art)  # it can be only one of them
    assert "Birds" in torn and not {"Robin", "Sparrow"} <= set(torn)


def test_words_are_found_by_what_people_call_them():
    assert "Ships" in SIGHT.found_by("sail") and "Flowers" in SIGHT.found_by("flower")
    assert "Earrings" in SIGHT.found_by("EARRING") and "Coat of arms" in SIGHT.found_by("arms")
    assert "Writing" in SIGHT.found_by("handwriting") and "Dunes" in SIGHT.found_by("dunes")
    assert "Cherries" in SIGHT.found_by("cherry") and "Coffee cup" in SIGHT.found_by("cup")
    assert not {"Cardinal", "Carrot"} & set(SIGHT.found_by("car")) and "Turtle" in SIGHT.found_by("turtles")
    assert SIGHT.found_by("se") == SIGHT.found_by("tolkien") == []


# ---- the things


@pytest.fixture
def wall(people, monkeypatch, settings, tmp_path):
    """Robin's paintings, a type Robin made, on a server that recognizes pictures. `wall.sees` has what the model
    says about the next pictures."""
    siteconfig.save("keywords", "true")
    kind = CollectionType.objects.create(
        slug="paintings", name="Paintings", noun="painting", created_by=people["robin"]
    )
    shelf = Collection.objects.create(owner=people["robin"], name="Our walls", type=kind)
    sees, looked = [], []

    def look(file, pictures):
        assert pictures.shape[1:] == (32, 32, 3)
        looked.extend(pictures)
        return np.stack([like(sees.pop(0), name=fetching.chosen().name) for _one in pictures])

    monkeypatch.setattr(SIGHT, "side", lambda file: 32)
    monkeypatch.setattr(SIGHT, "look", look)
    (tmp_path / "model.bin").write_bytes(b"model")
    monkeypatch.setattr(fetching, "fetch", lambda until: tmp_path / "model.bin")
    shelf.sees, shelf.looked = sees, looked
    return shelf


@pytest.fixture
def hang(wall, picture, people):
    def one(title="By the pond", *shows, item=None):
        item = item or Item.objects.create(collection=wall, title=title, added_by=people["robin"])
        for word in shows:
            covers.add(item, covers.read(picture()))
            wall.sees.append(word)
            looking.recognize_pictures()
        return Item.objects.get(pk=item.pk)

    return one


def listed(item) -> tuple:
    return Keywords.objects.get(item=item).listed


def test_pictures_get_keywords_that_search_and_statistics_use(client, people, wall, hang):
    pond, ship = hang("By the pond", "Flowers", "Lake"), hang("Leaving", "Ships")
    assert {"Flowers", "Lake"} <= set(listed(pond)) and "Ships" in listed(ship)
    client.force_login(people["robin"])
    page = client.get(reverse("item", args=[pond.pk])).content.decode()
    assert "Seen in its pictures" in page and "matching/?name=Flowers" in page
    for asked in ({"q": "flower"}, {"q": "flower pond"}, {"seen": "flowers"}):
        assert [thing.pk for thing in client.get(reverse("search"), asked).context["page"]] == [pond.pk]
    assert "Seen in pictures" in client.get(reverse("search")).content.decode()
    assert not wall.sees and len(wall.looked) == 3


def test_what_someone_took_away_stays_away(client, people, wall, hang, monkeypatch):
    pond = hang("By the pond", "Flowers", "Lake")
    client.force_login(people["robin"])
    where = reverse("item_keywords", args=[pond.pk])
    client.post(where, {"drop": "Flowers"})
    client.post(where, {"drop": "<b>nonsense"})
    assert "Flowers" not in listed(pond) and "Lake" in listed(pond)
    assert Keywords.objects.get(item=pond).dropped == ["Flowers"]
    siteconfig.save("keywords_model", "medium")
    wall.sees += ["Flowers", "Flowers"]
    looking.recognize_pictures()
    assert set(Look.objects.values_list("model", flat=True)) == {fetching.models()["medium"].name}
    assert "Flowers" not in listed(pond) and "Lake" not in listed(pond)
    assert "Bring back Flowers" in client.get(reverse("item", args=[pond.pk])).content.decode()
    client.post(where, {"back": "Flowers"})
    assert "Flowers" in listed(pond)


def test_other_words_need_no_new_look(wall, hang, monkeypatch):
    pond = hang("By the pond", "Flowers")
    monkeypatch.setattr(SIGHT, "version", lambda name: "newer")
    monkeypatch.setattr(SIGHT, "judge", lambda name, numbers, allowed: ["Lake"])
    looking.recognize_pictures()
    assert listed(pond) == ("Lake",) and len(wall.looked) == 1


def test_nothing_people_filled_in_changes(people, wall, hang):
    pond = hang("By the pond")
    put(favorites_of(people["robin"]), [pond.pk])
    before = Item.objects.filter(pk=pond.pk).values().get()
    hang("", "Flowers", item=pond)
    keeping.drop(pond, "Flowers")
    assert Item.objects.filter(pk=pond.pk).values().get() == before
    assert favorites_of(people["robin"]).entries.count() == 1


def test_a_picture_that_goes_takes_its_words_along(people, wall, hang, django_capture_on_commit_callbacks):
    pond = hang("By the pond", "Flowers", "Lake")
    with history.doing(people["robin"], Action.Kind.PICTURE, pond) as done:
        covers.drop(pond, pond.pictures.first())
    assert "Lake" in listed(pond) and "Flowers" not in listed(pond)
    undoing.undo(people["robin"], list(done.action.changes.all()), action=done.action)
    assert {"Flowers", "Lake"} <= set(listed(pond))
    with django_capture_on_commit_callbacks(execute=True):
        pond.pictures.first().delete()
    assert "Flowers" not in listed(pond)
    with django_capture_on_commit_callbacks(execute=True):
        pond.delete()
    assert not Keywords.objects.exists() and not Look.objects.exists()


def test_a_picture_that_cannot_be_read_is_passed_over(wall, hang, monkeypatch):
    monkeypatch.setattr(looking, "_open", lambda picture: None)
    pond = hang("By the pond", "Flowers")
    assert not wall.looked and not looking.waiting().exists() and not Keywords.objects.filter(item=pond).exists()


def test_books_are_left_alone(wall, book, picture):
    covers.add(book, covers.read(picture()))
    looking.recognize_pictures()
    assert not wall.looked and not Look.objects.exists()


def test_who_sees_and_changes_them(client, people, wall, hang):
    pond = hang("By the pond", "Flowers")
    wall.memberships.create(user=people["sam"], role="viewer")
    client.force_login(people["sam"])
    page = client.get(reverse("item", args=[pond.pk])).content.decode()
    assert "Seen in its pictures" in page and "Take away" not in page
    assert client.post(reverse("item_keywords", args=[pond.pk]), {"drop": "Flowers"}).status_code in (403, 404)
    assert "Flowers" in listed(pond)
    wall.public_token = "a-token"
    wall.save()
    client.logout()
    public = client.get(reverse("public_item", args=["a-token", pond.pk]))
    assert public.status_code == 200 and "Seen in its pictures" not in public.content.decode()


def test_turned_off_hides_them_and_stops(client, people, wall, hang):
    pond = hang("By the pond", "Flowers")
    siteconfig.save("keywords", "")
    client.force_login(people["robin"])
    assert "Seen in its pictures" not in client.get(reverse("item", args=[pond.pk])).content.decode()
    assert not client.get(reverse("search"), {"q": "flower"}).context["page"].paginator.count
    hang("Leaving")
    looking.recognize_pictures()
    assert len(wall.looked) == 1 and "Flowers" in listed(pond)


def test_the_page_for_administrators(client, people, wall, hang, settings, tmp_path):
    settings.DATA_DIR = tmp_path
    hang("By the pond", "Flowers")
    client.force_login(people["robin"])
    assert client.get(reverse("keywords")).status_code == 403
    client.force_login(people["alex"])
    assert "is being downloaded: 0%" in client.get(reverse("keywords")).content.decode()
    fetching.folder().mkdir()
    fetching._failed(fetching.FULL)
    assert "enough room" in client.get(reverse("keywords")).content.decode()
    client.post(reverse("keywords"), {"action": "again"})
    (fetching.folder() / f"{SMALL}.bin").touch()
    assert "looked at 1 of 1 picture." in client.get(reverse("keywords")).content.decode()
    client.post(reverse("keywords"), {})
    assert not siteconfig.enabled("keywords")


def test_the_page_says_which_types_it_is_for(client, people, monkeypatch):
    """By what their packages say, so that a new type needs no word here."""
    client.force_login(people["alex"])
    assert "These types have it: Art, Furniture, Jewelry, Stamps." in client.get(reverse("keywords")).text
    books = next(one for one in packages.COLLECTIONS if one.key == "books")
    monkeypatch.setitem(books.spec, "plugins", {"picture-keywords": {"words": ["subjects"]}})
    assert "These types have it: Art, Books, Furniture, Jewelry, Stamps." in client.get(reverse("keywords")).text


def test_a_model_there_is_no_room_for_is_not_turned_on(client, people, settings, tmp_path, monkeypatch):
    settings.DATA_DIR = tmp_path
    monkeypatch.setattr(needs, "room", lambda: 700_000_000)
    siteconfig.save("keywords", "")
    client.force_login(people["alex"])
    page = client.get(reverse("keywords")).content.decode()
    assert page.count("Not enough room") == 4 and "700 MB of the disk" in page
    asked = {"keywords": "on", "keywords_model": "large"}
    said = client.post(reverse("keywords"), asked, follow=True).content.decode()
    assert "needs 2.4 GB of free space to set up, and there is 700 MB" in said
    both = asked | {"keywords_model": "small", "picture_search": "on"}  # which has room for one of them
    assert "Nothing was saved" in client.post(reverse("keywords"), both, follow=True).content.decode()
    assert not siteconfig.enabled("picture_search")
    assert not siteconfig.enabled("keywords") and siteconfig.get("keywords_model") == "small"
    client.post(reverse("keywords"), asked | {"keywords_model": "small"})
    assert siteconfig.enabled("keywords")
    # One that is here already needs nothing, and what was downloaded of it counts.
    fetching.folder().mkdir()
    monkeypatch.setattr(needs, "room", lambda: 0)
    assert not fetching.models()["large"].fits()
    fetching.models()["large"].file_here.touch()
    assert fetching.models()["large"].fits()


def test_without_the_plugin_there_is_nothing_of_it(client, people, wall, hang, monkeypatch):
    pond = hang("By the pond", "Flowers")
    client.force_login(people["alex"])
    assert reverse("keywords") in client.get(reverse("settings")).text
    monkeypatch.setattr(running, "sight", lambda: None)
    assert reverse("keywords") not in client.get(reverse("settings")).text
    assert client.get(reverse("keywords")).status_code == 404 and found_by("flower") == []
    client.force_login(people["robin"])
    assert "Seen in its pictures" not in client.get(reverse("item", args=[pond.pk])).text
    assert client.get(reverse("search"), {"seen": "flowers"}).status_code == 200
    looking.recognize_pictures()
    assert "Flowers" in listed(pond)  # for when it comes back
    keeping.drop(pond, "Flowers")  # as an export says that comes back meanwhile
    keeping.drop(pond, "a\nb")
    assert Keywords.objects.get(item=pond).dropped == ["Flowers"]


def test_a_fault_of_the_plugin_stops_no_page(client, people, wall, hang, monkeypatch, caplog):
    pond = hang("By the pond", "Flowers")

    def broken(*given):
        raise ValueError("broken")

    for name in ("shown", "found_by"):
        monkeypatch.setattr(SIGHT, name, broken)
    client.force_login(people["robin"])
    assert "Flowers" in client.get(reverse("item", args=[pond.pk])).text
    assert client.get(reverse("search"), {"q": "flower"}).status_code == 200 and "broken" in caplog.text
