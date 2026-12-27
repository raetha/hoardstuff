"""Cards by what they look like. The list is made of drawn cards, and the sources' answers are cut down."""

import gzip
import importlib
import importlib.util
import io
import json
import shutil
import subprocess
import zlib
from dataclasses import replace
from pathlib import Path

import pytest
import requests
from django.conf import settings as conf
from django.urls import reverse
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from hoardstuff import card_games
from hoardstuff.backups import making
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.lookup import SourceError, by_picture
from hoardstuff.packages import INCLUDED
from hoardstuff.plugins import fetched, recognizing, running
from hoardstuff.plugins.recognizing import Printed
from hoardstuff.wishes.models import WishList

from .conftest import Answer
from .test_lego_and_cards import BOLT, BOLT_2010

pytestmark = pytest.mark.django_db
PLUGIN = INCLUDED / "features/card-scanning"
CARDS_JS = PLUGIN / "files/cards.js"
CAMERA = running.loaded()["card-scanning"]
FILE = fetched.files_of(CAMERA)[0]
cards = importlib.import_module("hoardstuff_plugin_card_scanning.known")
prints = importlib.import_module("hoardstuff_plugin_card_scanning.prints")
Known = cards.Known
SEEN = "/scan/seen/card-scanning/"


def put(known: Known) -> None:
    """Makes it the list of this server."""
    FILE.path.parent.mkdir(exist_ok=True)
    FILE.path.write_bytes(known.pack())


def packed(known: Known) -> bytes:
    return gzip.compress(known.pack(), mtime=0)


def fingerprint(picture: Image.Image) -> bytes:
    small = picture.convert("RGB").resize((prints.SIDE, prints.SIDE), Image.Resampling.BOX)
    return prints.fingerprint(list(small.get_flattened_data()))


def drawn(seed: int) -> Image.Image:
    """A card with a border and a picture of its own."""
    card = Image.new("RGB", (252, 352), (20, 20, 20))
    draw = ImageDraw.Draw(card)
    draw.rectangle((12, 12, 239, 339), fill=(seed * 67 % 200 + 30, seed * 131 % 200 + 30, seed * 29 % 200 + 30))
    for turn in range(1, 8):
        x, y, size = seed * 37 * turn % 190 + 20, seed * 53 * turn % 130 + 40, seed * 17 * turn % 40 + 20
        draw.ellipse((x, y, x + size, y + size), fill=tuple(seed * turn * step % 256 for step in (71, 113, 197)))
    draw.rectangle((24, 210, 227, 325), fill=(225, 220, 205))
    return card


def whole(one: Image.Image) -> int:
    return int.from_bytes(fingerprint(one))


def off(one: Image.Image, other: Image.Image) -> int:
    return (whole(one) ^ whole(other)).bit_count()


@pytest.fixture
def listed(settings, tmp_path):
    """Two Magic cards, one of them with two sides, and a Yu-Gi-Oh! card."""
    settings.DATA_DIR = tmp_path
    known = Known(
        [whole(drawn(seed)) for seed in (1, 2, 3, 4)],
        ["aaaa-1", "aaaa-2", "aaaa-2", "46986414"],
        [("scryfall", 3), ("ygoprodeck", 1)],
    )
    put(known)
    return known


@pytest.fixture
def binder(people):
    kind = CollectionType.objects.get(slug="card-games")
    return Collection.objects.create(owner=people["robin"], name="Binder", type=kind)


def test_a_card_looks_like_itself_in_another_light_and_like_no_other():
    card = drawn(1)
    worse = ImageEnhance.Brightness(card.filter(ImageFilter.GaussianBlur(3))).enhance(0.6).resize((146, 204))
    assert off(card, worse) < 25
    assert min(off(card, drawn(seed)) for seed in range(2, 30)) > cards.SURE


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_the_phone_finds_the_card_and_makes_the_same_fingerprint(tmp_path):
    card, table = drawn(5), Image.new("RGB", (330, 430), (150, 120, 90))
    turned = card.resize((190, 265)).convert("RGBA").rotate(3, Image.Resampling.BICUBIC, expand=True)
    table.paste(turned, (62, 80), turned)
    (tmp_path / "table").write_bytes(table.convert("RGBA").tobytes())
    (tmp_path / "card").write_bytes(card.resize((32, 32), Image.Resampling.BOX).convert("RGBA").tobytes())
    script = """
      const cards = require(process.argv[1]);
      const read = (name) => require("fs").readFileSync(process.argv[2] + name);
      const picture = { data: read("/table"), width: 330, height: 430 };
      const found = cards.cornersIn(picture, { left: 65, top: 75, wide: 200, high: 279 }).slice(0, 4);
      const small = read("/card");
      const grids = [0, 1, 2].map(() => new Float64Array(1024));
      for (let i = 0; i < 1024; i++) {
        const [r, g, b] = small.subarray(4 * i);
        const light = 0.299 * r + 0.587 * g + 0.114 * b;
        [light, b - light, r - light].forEach((value, which) => (grids[which][i] = value));
      }
      const seen = found.map(({ corners }) => cards.fingerprint(cards.gridsOf(picture, corners)));
      console.log(JSON.stringify([cards.fingerprint(grids), seen.join(".")]));
    """
    ran = subprocess.run(["node", "-e", script, CARDS_JS, tmp_path], capture_output=True, text=True, check=True)
    same, seen = json.loads(ran.stdout)
    (same,), seen = recognizing.parse(same), recognizing.parse(seen)
    # Only what is all but zero may fall on the other side in another language.
    assert (int.from_bytes(same) ^ whole(card)).bit_count() <= 2
    assert len(seen) == 4 and min((int.from_bytes(one) ^ whole(card)).bit_count() for one in seen) < cards.SURE


def test_only_whole_fingerprints_are_read():
    one = "0f" * 32
    assert recognizing.parse(one) == [bytes.fromhex(one)]
    assert len(recognizing.parse(".".join([one] * 40))) == 40
    for wrong in ("", "0f", one + ".", one.upper(), ".".join([one] * 41), one[:-1] + "x"):
        assert recognizing.parse(wrong) == []


def test_the_nearest_come_first_and_each_card_once(listed):
    known = FILE.load()
    assert known.sources == [("scryfall", 3), ("ygoprodeck", 1)]
    near = known.nearest([fingerprint(drawn(9)), fingerprint(drawn(3))], 10)
    assert (near[0].source, near[0].source_id, near[0].off) == ("scryfall", "aaaa-2", 0)
    assert len({one.source_id for one in near}) == len(near)
    assert known.nearest([fingerprint(drawn(4))], 1)[0].source == "ygoprodeck"


@pytest.mark.parametrize("body", [b"", b"[]\n", b"{}\n", b'{"form": 1, "sources": [["scryfall", 9]]}\nshort', b"\xff"])
def test_a_list_that_is_broken_counts_as_none(settings, tmp_path, body):
    settings.DATA_DIR = tmp_path
    FILE.path.parent.mkdir()
    FILE.path.write_bytes(body)
    assert FILE.load() is None


def test_what_is_printed_on_a_card_is_listed_too():
    texts = [Printed("Venom", "4ed", "281", "1995").pack(), Printed("A\tB\n C").pack()]
    known = Known.unpack(Known([1, 2], ["a", "b"], [("scryfall", 2)], texts).pack())
    assert Printed.unpack(known.texts[0]) == Printed("Venom", "4ed", "281", "1995")
    assert known.numbers == ["a", "b"] and Printed.unpack(known.texts[1]) == Printed("A B C")


def test_a_list_from_another_address_is_not_read_and_goes_away(listed, monkeypatch):
    """The plugin has another address when it makes lists in another way."""
    assert not FILE.is_due
    later = replace(FILE, spec=FILE.spec | {"address": "https://example.com/cards-3.gz"})
    assert later.is_due and later.load() is None
    monkeypatch.setattr(requests, "get", lambda *args, **more: Answer(packed(listed)))
    later.fetch()
    assert later.is_here and not FILE.is_here and later.load().numbers == listed.numbers


def test_fetching_replaces_the_list_only_with_a_whole_one(listed, monkeypatch):
    new = Known([7], ["new"], [("tcgdex", 1)])
    answer = packed(new)
    for wrong in (answer[:-12], b"<html>", packed(listed)[:200]):
        monkeypatch.setattr(requests, "get", lambda *args, body=wrong, **more: Answer(body))
        with pytest.raises(SourceError):
            FILE.fetch()
        assert FILE.load().numbers == listed.numbers
    monkeypatch.setattr(requests, "get", lambda *args, **more: Answer(b"", status=404))
    with pytest.raises(SourceError):
        FILE.fetch()
    monkeypatch.setattr(requests, "get", lambda *args, **more: Answer(answer))
    FILE.fetch()
    assert FILE.load().numbers == ["new"]
    assert [*FILE.path.parent.iterdir()] == [FILE.path]


def test_a_list_that_unpacks_to_too_much_is_refused(listed, monkeypatch):
    bomb = zlib.compress(b"0" * 1_100_000, wbits=31)
    monkeypatch.setattr(requests, "get", lambda *args, **more: Answer(bomb))
    with pytest.raises(SourceError):
        replace(FILE, spec=FILE.spec | {"unpacked": 1}).fetch()


def test_only_a_server_with_cards_gets_the_list(settings, tmp_path, monkeypatch, shelf, people):
    settings.DATA_DIR = tmp_path
    asked = []
    monkeypatch.setattr(fetched.File, "fetch", lambda file: asked.append(1))
    fetched.fetch_what_is_due()
    assert not asked
    Collection.objects.create(
        owner=people["sam"], name="Cards", type=CollectionType.objects.get(slug="card-games")
    )  # fmt: skip
    fetched.fetch_what_is_due()
    assert asked == [1]
    put(Known())  # it is new
    fetched.fetch_what_is_due()
    assert asked == [1]


def test_the_list_stays_out_of_backups(listed):
    assert not making.in_the_backup(FILE.path.parent.name)


def test_the_camera_asks_whether_a_card_is_known(client, listed, people):
    page = SEEN
    assert client.get(page).status_code == 302
    client.force_login(people["robin"])
    print_of = fingerprint(drawn(1)).hex()
    assert client.get(page, {"picture": print_of}).json() == {"ready": True, "sure": True}
    assert client.get(page, {"picture": fingerprint(drawn(9)).hex()}).json()["sure"] is False
    assert client.get(page, {"picture": "nonsense"}).json()["sure"] is False


def test_without_a_list_it_is_fetched_once(client, settings, tmp_path, monkeypatch, people):
    settings.DATA_DIR = tmp_path
    asked = []
    monkeypatch.setattr(fetched.File, "fetch", lambda file: asked.append(1))
    client.force_login(people["robin"])
    for _again in range(3):
        assert client.get(SEEN).json() == {"ready": False, "sure": False}
    assert asked == [1]


@pytest.fixture
def sources(monkeypatch):
    """What Scryfall and YGOPRODeck say about the cards on the list."""
    sent = []

    def post(url, **more):
        sent.append(json.loads(more["data"]))
        return Answer({"data": [BOLT, BOLT_2010]})  # in an order of its own

    magician = {"id": 46986414, "name": "Dark Magician", "type": "Normal Monster", "desc": "", "card_sets": []}
    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda url, **more: Answer({"data": [magician]}))
    return sent


def test_the_cards_that_look_alike_are_listed_and_can_be_added(client, listed, binder, people, sources):
    client.force_login(people["robin"])
    page = reverse("item_find", args=[binder.pk])
    shown = client.get(page, {"picture": fingerprint(drawn(2)).hex()})
    found = shown.context["result"].candidates
    assert found[0].source_id == "aaaa-2" and found[0].series == "Magic 2010"
    assert {"id": "aaaa-2"} in sources[0]["identifiers"] and len(sources) == 1
    assert 'data-larger aria-label="Larger picture of Lightning Bolt"' in shown.text
    assert "This looks like" in shown.text and "data-certain" not in shown.text
    client.post(reverse("item_quick_add", args=[binder.pk]), {"candidate": found[0].signed})
    assert Item.objects.get().series_number == "146"


def test_a_card_that_nobody_knows(client, listed, binder, people):
    client.force_login(people["robin"])
    blank = bytes(32).hex()
    shown = client.get(reverse("item_find", args=[binder.pk]), {"picture": blank})
    assert "That card isn&#x27;t recognized" in shown.text or "That card isn't recognized" in shown.text


def test_only_collections_of_cards_look_at_pictures(client, listed, binder, shelf, people):
    client.force_login(people["robin"])
    of_cards = client.get(reverse("item_find", args=[binder.pk])).text
    of_books = client.get(reverse("item_find", args=[shelf.pk]), {"picture": bytes(32).hex()})
    assert "cards.js" in of_cards and f'data-seen="{SEEN}"' in of_cards
    assert "cards.js" not in of_books.text and of_books.context["result"] is None


def test_a_wish_can_be_found_by_its_picture(client, listed, people, sources):
    client.force_login(people["robin"])
    wishes = WishList.objects.create(owner=people["robin"], name="Birthday")
    asked = {"type": "card-games", "picture": fingerprint(drawn(1)).hex()}
    shown = client.get(reverse("wish_add", args=[wishes.pk]), asked)
    assert shown.context["result"].candidates[0].title == "Lightning Bolt" and "cards.js" in shown.text


def test_a_source_that_cannot_answer_is_named(listed, monkeypatch):
    def refuse(*args, **more):
        raise requests.ConnectionError

    monkeypatch.setattr(requests, "post", refuse)
    result = by_picture.pictured(FILE.load(), [fingerprint(drawn(1))])
    assert not result.candidates and "Scryfall" in result.problems[0]


# ---- early Magic cards, which don't say which set they are from


def early(code: str, number: str, **more) -> dict:
    return BOLT | {
        "id": f"early-{number}", "set": code, "set_name": f"Set {code}", "illustration_id": "art-1",
        "scryfall_uri": f"https://scryfall.com/card/{code}/{number}/lightning-bolt?utm_source=api",
    } | more  # fmt: skip


@pytest.fixture
def printings(settings, tmp_path, web, monkeypatch):
    """One card in four early sets, of which only Unlimited's is near enough to be found by its picture."""
    black, white = drawn(1), drawn(1)
    ImageDraw.Draw(white).rectangle((0, 0, 251, 351), outline=(240, 240, 240), width=12)
    settings.DATA_DIR = tmp_path
    looks = [whole(black), whole(black), whole(white), whole(white), whole(drawn(2))]
    numbers = [f"early-{number}" for number in (1, 2, 3, 4)]
    known = Known(looks, [*numbers, "aaaa-2"], [("scryfall", 5)])
    put(known)
    every = [early("3ed", "4"), early("lea", "1"), early("leb", "2"), early("2ed", "3"),
             early("4ed", "5", illustration_id="art-2")]  # fmt: skip
    web.answers["/cards/search"] = {"data": every}
    monkeypatch.setattr(cards, "ALIKE", 0)
    by_id = {card["id"]: card for card in every}

    def collection(url, data=None, **more):
        return Answer({"data": [by_id[one["id"]] for one in json.loads(data)["identifiers"]]})

    monkeypatch.setattr(requests, "post", collection)
    return black, white


def test_printings_that_a_photo_cannot_tell_apart_are_offered_together(client, printings, binder, people):
    client.force_login(people["robin"])
    page = reverse("item_find", args=[binder.pk])
    black, white = (fingerprint(one).hex() for one in printings)
    shown = client.get(page, {"picture": white})
    # Those with a border like it first, the oldest first, and none with another picture on it.
    assert [one.series for one in shown.context["result"].candidates] == ["Set 2ed", "Set 3ed", "Set lea", "Set leb"]
    assert "very round corners" in shown.text and "flat frame" in shown.text and "data-certain" not in shown.text
    assert "look the same in a photo" in shown.text
    shown = client.get(page, {"picture": black})
    assert [one.series for one in shown.context["result"].candidates] == ["Set lea", "Set leb", "Set 2ed", "Set 3ed"]


def test_without_the_other_printings_the_nearest_are_still_shown(client, printings, binder, people, web):
    client.force_login(people["robin"])
    web.answers["/cards/search"] = requests.ConnectionError()
    shown = client.get(reverse("item_find", args=[binder.pk]), {"picture": fingerprint(printings[1]).hex()})
    result = shown.context["result"]
    assert [one.series for one in result.candidates] == ["Set 2ed", "Set 3ed"] and "Scryfall" in result.problems[0]


def test_the_printing_someone_has_comes_first(client, printings, binder, people):
    client.force_login(people["robin"])
    Item.objects.create(collection=binder, title="Lightning Bolt", source="scryfall", source_id="early-2")
    shown = client.get(reverse("item_find", args=[binder.pk]), {"picture": fingerprint(printings[1]).hex()})
    first = shown.context["result"].candidates[0]
    assert first.series == "Set leb" and first.one_more and "Add to the count" in shown.text


# ---- several of one card


def test_several_of_a_card_are_added_at_once_and_counted_on(client, listed, binder, people, sources):
    client.force_login(people["robin"])
    page, add = (reverse(name, args=[binder.pk]) for name in ("item_find", "item_quick_add"))
    found = client.get(page, {"picture": fingerprint(drawn(2)).hex()})
    assert 'name="copies"' in found.text
    signed = found.context["result"].candidates[0].signed
    said = client.post(add, {"candidate": signed, "copies": "4"}, headers={"X-Popup": "1"})
    item = Item.objects.get()
    assert item.copies == 4 and "4 copies of" in said.text
    client.post(reverse("item_one_more", args=[item.pk]), {"adding": "1", "copies": "3"})
    client.post(reverse("item_one_more", args=[item.pk]), {"adding": "1"})
    item.refresh_from_db()
    assert item.copies == 8


@pytest.mark.parametrize("wrong", ["", "0", "-2", "x", "9" * 30])
def test_a_count_that_is_no_number_is_one(client, listed, binder, people, sources, wrong):
    client.force_login(people["robin"])
    found = client.get(reverse("item_find", args=[binder.pk]), {"picture": fingerprint(drawn(2)).hex()})
    signed = found.context["result"].candidates[0].signed
    client.post(reverse("item_quick_add", args=[binder.pk]), {"candidate": signed, "copies": wrong})
    assert Item.objects.get().copies == 1


BOTH = {"finishes": ["nonfoil", "foil"]}


def test_foil_and_regular_copies_are_counted_apart(client, binder, people, monkeypatch):
    monkeypatch.setattr(requests, "get", lambda url, **more: Answer({"data": [BOLT_2010 | BOTH]}))
    client.force_login(people["robin"])
    page, add = reverse("item_find", args=[binder.pk]), reverse("item_quick_add", args=[binder.pk])

    def look():
        shown = client.get(page, {"title": "Lightning Bolt", "number": "146"})
        return shown, shown.context["result"].candidates[0]

    shown, found = look()
    assert found.finishes == ["Regular", "Foil"] and "Which finish?" in shown.text and "LTC ★ EN" in shown.text
    for finish, copies in (("Foil", "1"), ("Regular", "2"), ("Foil", "3"), ("", "1"), ("Golden", "1")):
        client.post(add, {"candidate": found.signed, "finish": finish, "copies": copies})
    assert {item.data.get("finish"): item.copies for item in Item.objects.all()} == {"Foil": 4, "Regular": 2, None: 2}
    client.post(add, {"candidate": found.signed, "finish": "Foil", "apart": "1"})
    assert Item.objects.filter(data__finish="Foil").count() == 2
    assert "data.finish" in Item.objects.first().edited
    shown, found = look()
    assert found.one_more and "Add it separately" in shown.text and "Add to the count" not in shown.text


def test_a_card_that_came_in_one_finish_needs_no_answer(client, binder, people, monkeypatch):
    monkeypatch.setattr(requests, "get", lambda url, **more: Answer({"data": [BOLT_2010 | {"finishes": ["foil"]}]}))
    client.force_login(people["robin"])
    shown = client.get(reverse("item_find", args=[binder.pk]), {"title": "Lightning Bolt", "number": "146"})
    found = shown.context["result"].candidates[0]
    assert (found.data["finish"], found.finishes) == ("Foil", []) and "Which finish?" not in shown.text


# ---- making the list: scripts/card_pictures.py


@pytest.fixture
def maker(monkeypatch):
    """The script, and what it asked for. The sources have two Magic cards, one Pokémon card and one Yu-Gi-Oh! card."""
    monkeypatch.setenv("HOARDSTUFF_DATA_DIR", "")  # put back afterwards
    spec = importlib.util.spec_from_file_location("card_pictures", Path(conf.BASE_DIR) / "scripts/card_pictures.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    magic = [
        {"id": "one", "name": "One", "flavor_name": "Uno", "set": "abc", "collector_number": "7a",
         "released_at": "1994-04-11", "games": ["paper"], "image_uris": {"small": "https://p.example/1"}},
        {"id": "two", "name": "Two // Back", "set": "abc", "games": ["paper"], "card_faces": [
            {"name": "Two", "image_uris": {"small": "https://p.example/2"}}, {"name": "Back", "image_uris": {"small": "https://p.example/3"}}]},
        {"id": "screen", "games": ["arena"], "image_uris": {"small": "https://p.example/4"}},
        {"id": "none", "games": ["paper"], "image_status": "missing", "image_uris": {"small": "https://p.example/5"}},
    ]  # fmt: skip
    pages = {
        "https://api.scryfall.com/bulk-data": {"data": [{"type": "default_cards", "jsonl_download_uri": "https://p.example/all"}]},
        "https://p.example/all": gzip.compress(b"\n".join(json.dumps(card).encode() for card in magic)),
        "https://api.tcgdex.net/v2/en/series/tcgp": {"sets": [{"id": "A1"}]},
        "https://api.tcgdex.net/v2/en/cards": [
            {"id": "base1-4", "name": "Charizard", "localId": "4", "image": "https://p.example/6"},
            {"id": "A1-1", "name": "Bulbasaur", "localId": "1", "image": "https://p.example/7"},
            {"id": "base1-5", "name": "Clefairy", "localId": "5"}],
        "https://api.tcgdex.net/v2/en/sets/base1": {"releaseDate": "1999-01-09", "cardCount": {"official": 102}},
        "https://db.ygoprodeck.com/api/v7/cardinfo.php": {
            "data": [{"id": 46986414, "name": "Dark Magician", "card_images": [{"image_url_small": "https://p.example/8"}]}]},
    }  # fmt: skip
    asked = []

    def ask(url, **more):
        asked.append(url)
        if url in pages:
            return Page(pages[url])
        out = io.BytesIO()
        drawn(int(url.removesuffix("/low.webp")[-1])).save(out, "PNG")
        return Page(out.getvalue())

    monkeypatch.setattr(script.requests, "get", ask)
    monkeypatch.setattr(script.time, "sleep", lambda seconds: None)
    return script, asked


class Page(io.BytesIO):
    def __init__(self, body):
        super().__init__(body if isinstance(body, bytes) else json.dumps(body).encode())
        self.content, self.status_code, self.raw = self.getvalue(), 200, self

    def json(self):
        return json.loads(self.content)

    def raise_for_status(self):
        pass


def test_the_list_has_every_card_on_paper_and_only_new_pictures_are_fetched(maker, tmp_path):
    script, asked = maker
    script.main(str(tmp_path / "new.gz"))
    made = Known.unpack(gzip.decompress((tmp_path / "new.gz").read_bytes()))
    assert made.numbers == ["one", "two", "two", "base1-4", "46986414"]
    assert made.sources == [("scryfall", 3), ("tcgdex", 1), ("ygoprodeck", 1)]
    assert made.prints[2] == whole(drawn(3))
    assert [Printed.unpack(text) for text in made.texts] == [
        Printed("Uno|One", "abc", "7a", "1994"), *[Printed("Two|Back", "abc")] * 2,
        Printed("Charizard", "base1", "4/102", "1999", "https://p.example/6"),
        Printed("Dark Magician"),
    ]  # fmt: skip
    asked.clear()
    script.main(str(tmp_path / "again.gz"), str(tmp_path / "new.gz"))
    assert (tmp_path / "again.gz").read_bytes() == (tmp_path / "new.gz").read_bytes()
    assert not [url for url in asked if url.startswith("https://p.example/") and url != "https://p.example/all"]


def test_the_back_that_many_cards_share_is_left_out(maker, tmp_path, monkeypatch):
    script, asked = maker
    script.main(str(tmp_path / "old.gz"))
    magic = replace(card_games.of("Magic: The Gathering"), backs=(whole(drawn(3)) ^ 0b111,))
    monkeypatch.setitem(card_games.GAMES, magic.name, magic)
    asked.clear()
    script.main(str(tmp_path / "new.gz"), str(tmp_path / "old.gz"))
    made = Known.unpack(gzip.decompress((tmp_path / "new.gz").read_bytes()))
    assert made.numbers == ["one", "two", "base1-4", "46986414"]
    assert "https://p.example/3" not in asked


def test_a_source_with_too_little_stops_the_list(maker, tmp_path, monkeypatch):
    script, _asked = maker
    monkeypatch.setattr(script, "look", lambda cards, a_second: [])
    with pytest.raises(SystemExit):
        script.main(str(tmp_path / "new.gz"))
    assert not (tmp_path / "new.gz").exists()


def test_the_workflow_publishes_the_file_that_servers_fetch():
    work = (Path(conf.BASE_DIR) / ".github/workflows/cards.yml").read_text()
    release, name = FILE.spec["address"].split("/")[-2:]
    assert f"LIST: {name}\n" in work and f"gh release upload {release} " in work


# ---- which printing it is, by a closer look at the whole card


def test_the_page_gets_the_printings_to_compare(client, printings, binder, people):
    client.force_login(people["robin"])
    shown = client.get(SEEN, {"picture": fingerprint(printings[1]).hex(), "printings": "1"})
    answer = shown.json()
    assert answer["guess"] == 0 and {one["set"] for one in answer["printings"]} == {"lea", "leb", "2ed", "3ed"}
    assert all(one["picture"].startswith("https://") for one in answer["printings"])
    # And how to read cards of this game.
    assert answer["smallPrint"]["since"] == 1993 and answer["smallPrint"]["early"].endswith("early-sets.bin")
    assert client.get(SEEN, {"picture": "nonsense", "printings": "1"}).json()["sure"] is False


def test_the_phone_gets_the_cards_that_it_could_be(client, listed, people):
    client.force_login(people["robin"])
    guesses = ".".join(fingerprint(drawn(seed)).hex() for seed in (30, 2))
    near = client.get(SEEN, {"picture": guesses, "near": "1"}).json()["near"]
    best = min(near, key=lambda one: one["off"])
    assert (best["off"], best["guess"]) == (0, 1) and int(best["print"], 16) == whole(drawn(2))
    assert best["picture"] == "https://cards.scryfall.io/small/front/a/a/aaaa-2.jpg"
    # YGOPRODeck lets no page read its pictures.
    assert all("ygoprodeck" not in one["picture"] for one in near)


def test_the_star_picks_the_finish_beforehand(client, printings, binder, people, monkeypatch, web):
    for card in web.answers["/cards/search"]["data"]:
        card.update(BOTH)
    client.force_login(people["robin"])
    page = reverse("item_find", args=[binder.pk])
    asked = {"picture": fingerprint(printings[1]).hex()}

    def picked(star):
        shown = client.get(page, asked | {"closer": f"1:number:early-1,early-2,early-3,early-4:{star}"})
        return shown.text.count("<option selected>Foil"), shown.text.count("<option selected>Regular")

    assert picked("1") == (0, 0)  # no early card says so
    magic = card_games.of("Magic: The Gathering")
    magic = replace(magic, small_print=replace(magic.small_print, foil_since=1990))
    monkeypatch.setitem(card_games.GAMES, magic.name, magic)
    assert (picked("1"), picked("0"), picked("")) == ((4, 0), (0, 4), (0, 0))


@pytest.mark.parametrize(
    ("closer", "first", "says"),
    [
        ("1:corners:early-1,early-2,early-3,early-4", "Set lea", "this very printing"),
        ("2:frame:early-4,early-3,early-2,early-1", "Set 3ed", "one of these 2"),
        ("0::early-2,early-1,early-3,early-4", "Set leb", "look the same in a photo"),
        ("1:<b>:early-2,early-1,early-3,early-4", "Set leb", "look the same in a photo"),
        ("4:sign:early-2,early-1,early-3,early-4", "Set leb", "look the same in a photo"),
        ("1:sign:aaaa-2,early-1", "Set 2ed", "look the same in a photo"),
        ("nonsense", "Set 2ed", "look the same in a photo"),
    ],
)
def test_a_closer_look_sorts_the_printings(client, printings, binder, people, closer, first, says):
    client.force_login(people["robin"])
    asked = {"picture": fingerprint(printings[1]).hex(), "closer": closer}
    shown = client.get(reverse("item_find", args=[binder.pk]), asked)
    result = shown.context["result"]
    assert result.candidates[0].series == first and len(result.candidates) == 4 and says in shown.text
    assert ("Other printings" in shown.text) == bool(result.likeliest)


def test_what_the_card_says_counts_for_more_than_what_someone_has(client, printings, binder, people):
    client.force_login(people["robin"])
    Item.objects.create(collection=binder, title="Lightning Bolt", source="scryfall", source_id="early-2")
    page, picture = reverse("item_find", args=[binder.pk]), fingerprint(printings[1]).hex()
    for closer, first in (("1:corners:early-1,early-2,early-3", "Set lea"), ("2:frame:early-1,early-2", "Set leb")):
        shown = client.get(page, {"picture": picture, "closer": closer})
        assert shown.context["result"].candidates[0].series == first


def test_every_printing_with_the_same_picture_is_found(listed, monkeypatch):
    many = [BOLT | {"id": f"same-{number}", "oracle_id": "same"} for number in range(30)]
    known = Known([whole(drawn(1))] * 30, [card["id"] for card in many], [("scryfall", 30)])
    put(known)
    monkeypatch.setattr(requests, "post", lambda url, data=None, **more: Answer({"data": many}))
    assert len(by_picture.printings(by_picture.pictured(FILE.load(), [fingerprint(drawn(1))]))) == 30


EDITION = """
const E = require(process.argv[1]), fs = require("fs");
const { sizes, sets } = JSON.parse(process.argv[3]);
const body = fs.readFileSync(0), pictures = [];
let at = 0;
for (const [width, height] of sizes) {
  pictures.push({ data: body.subarray(at, at + 4 * width * height), width, height });
  at += 4 * width * height;
}
const file = fs.readFileSync(process.argv[2]);
const net = E.unpack(file.buffer.slice(file.byteOffset, file.byteOffset + file.length));
const all = ({ width, height }) => [[0, 0], [width, 0], [width, height], [0, height]];
const [seen, ...scans] = pictures;
const { corners } = E.sharpen(seen, [[52, 47], [556, 51], [553, 757], [47, 752]]);
const own = E.drawing(seen, corners);
const looked = scans.map((one, i) => ({ id: "p" + i, set: sets[i], alike: E.alike(own, E.drawing(one, all(one))) }));
const numbers = E.features(seen, corners).numbers;
const missing = [...looked, { id: "p9", set: "", alike: null }];
const [chosen, less] = [looked, missing].map((printings) => E.choose(printings, numbers, net));
console.log(JSON.stringify({ corners, chosen, missing: less }));
"""


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
@pytest.mark.parametrize("which", [0, 1, 2])
def test_the_phone_tells_printings_by_what_is_printed_on_them(which):
    def version(number: int) -> Image.Image:
        card = drawn(7).resize((504, 704), Image.Resampling.BICUBIC)
        draw = ImageDraw.Draw(card)
        for place in range(24):  # small print and a sign, other ones on each
            left = 40 + 16 * place
            draw.rectangle((left, 662 + number * place % 3 * 4, left + 3 + (number * 5 + place) % 9, 682), fill="white")
        draw.regular_polygon((440, 396, 16), 3 + number, fill=("black", "red", "gold")[number])
        return card

    table = Image.new("RGB", (604, 804), (150, 110, 80))
    table.paste(ImageEnhance.Brightness(version(which)).enhance(0.8).filter(ImageFilter.GaussianBlur(0.8)), (50, 50))
    given = [table, *(version(number) for number in range(3))]
    about = json.dumps({"sizes": [one.size for one in given], "sets": ["aaa", "bbb", "ccc"]})
    static = CARDS_JS.parent
    ran = subprocess.run(
        ["node", "-e", EDITION, str(static / "edition.js"), str(static / "early-sets.bin"), about],
        input=b"".join(one.convert("RGBA").tobytes() for one in given), capture_output=True, check=True,
    )  # fmt: skip
    told = json.loads(ran.stdout)
    # The corners were guessed a few pixels off.
    for (x, y), (right, down) in zip(told["corners"], [(50, 50), (554, 50), (554, 754), (50, 754)], strict=True):
        assert abs(x - right) < 2 and abs(y - down) < 2
    assert told["chosen"]["order"][0] == f"p{which}"
    assert told["chosen"]["likeliest"] in (1, 2) and told["chosen"]["by"] in by_picture.TOLD_BY
    # One whose picture didn't come could be the one, so nothing is claimed then.
    assert told["missing"]["likeliest"] == 0 and told["missing"]["order"][-1] == "p9"


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_where_a_photo_ends_is_not_the_edge_of_a_card():
    """A phone's photo has about the shape of a card, so its own edge would always seem to be the clearest one."""
    script = """
const E = require(process.argv[1]), data = require("fs").readFileSync(0);
const at = (edge) => [[edge, edge], [630 - edge, edge], [630 - edge, 880 - edge], [edge, 880 - edge]];
console.log(JSON.stringify([50, 125].map((edge) => E.sharpen({ data, width: 630, height: 880 }, at(edge)).strength)));
"""
    # As the phone's canvas has it: nothing at all around the photo, and a card in the photo.
    seen = Image.new("RGBA", (630, 880), (0, 0, 0, 0))
    seen.paste((150, 110, 80, 255), (50, 50, 580, 830))
    seen.paste((20, 20, 24, 255), (125, 125, 505, 755))
    given = {"input": seen.tobytes(), "capture_output": True, "check": True}
    ran = subprocess.run(["node", "-e", script, str(CARDS_JS.parent / "edition.js")], **given)
    photo, card = json.loads(ran.stdout)
    assert photo == 0 and card > 30
