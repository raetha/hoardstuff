"""Cards by what they look like. The list is made of drawn cards, and the sources' answers are cut down."""

import gzip
import importlib.util
import io
import json
import shutil
import subprocess
import zlib
from pathlib import Path

import pytest
import requests
from django.conf import settings as conf
from django.urls import reverse
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from hoardstuff import lookup
from hoardstuff.backups import making
from hoardstuff.inventory import cards
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.lookup import SourceError, pictures
from hoardstuff.wishes.models import WishList

from .conftest import Answer
from .test_lego_and_cards import BOLT, BOLT_2010

pytestmark = pytest.mark.django_db
CARDS_JS = Path(conf.BASE_DIR) / "hoardstuff/static/cards.js"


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
    return int.from_bytes(pictures.fingerprint(one))


def off(one: Image.Image, other: Image.Image) -> int:
    return (whole(one) ^ whole(other)).bit_count()


@pytest.fixture
def listed(settings, tmp_path):
    """Two Magic cards, one of them with two sides, and a Yu-Gi-Oh! card."""
    settings.DATA_DIR = tmp_path
    known = pictures.Known(
        [whole(drawn(seed)) for seed in (1, 2, 3, 4)],
        ["aaaa-1", "aaaa-2", "aaaa-2", "46986414"],
        [("scryfall", 3), ("ygoprodeck", 1)],
    )
    pictures.path().write_bytes(known.pack())
    return known


@pytest.fixture
def binder(people):
    kind = CollectionType.objects.get(slug="card-games")
    return Collection.objects.create(owner=people["robin"], name="Binder", type=kind)


def test_a_card_looks_like_itself_in_another_light_and_like_no_other():
    card = drawn(1)
    worse = ImageEnhance.Brightness(card.filter(ImageFilter.GaussianBlur(3))).enhance(0.6).resize((146, 204))
    assert off(card, worse) < 25
    assert min(off(card, drawn(seed)) for seed in range(2, 30)) > pictures.SURE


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
    (same,), seen = pictures.parse(same), pictures.parse(seen)
    # Only what is all but zero may fall on the other side in another language.
    assert (int.from_bytes(same) ^ whole(card)).bit_count() <= 2
    assert len(seen) == 4 and min((int.from_bytes(one) ^ whole(card)).bit_count() for one in seen) < pictures.SURE


def test_only_whole_fingerprints_are_read():
    one = "0f" * 32
    assert pictures.parse(one) == [bytes.fromhex(one)]
    assert len(pictures.parse(".".join([one] * 8))) == 8
    for wrong in ("", "0f", one + ".", one.upper(), ".".join([one] * 9), one[:-1] + "x"):
        assert pictures.parse(wrong) == []


def test_the_nearest_come_first_and_each_card_once(listed):
    known = pictures.known()
    assert known.sources == [("scryfall", 3), ("ygoprodeck", 1)]
    near = known.nearest([pictures.fingerprint(drawn(9)), pictures.fingerprint(drawn(3))], 10)
    assert (near[0].source, near[0].source_id, near[0].off) == ("scryfall", "aaaa-2", 0)
    assert len({one.source_id for one in near}) == len(near)
    assert known.nearest([pictures.fingerprint(drawn(4))], 1)[0].source == "ygoprodeck"


@pytest.mark.parametrize("body", [b"", b"[]\n", b"{}\n", b'{"form": 1, "sources": [["scryfall", 9]]}\nshort', b"\xff"])
def test_a_list_that_is_broken_counts_as_none(settings, tmp_path, body):
    settings.DATA_DIR = tmp_path
    pictures.path().write_bytes(body)
    assert pictures.known() is None


def test_fetching_replaces_the_list_only_with_a_whole_one(listed, monkeypatch):
    new = pictures.Known([7], ["new"], [("tcgdex", 1)])
    answer = pictures.packed(new)
    for wrong in (answer[:-12], b"<html>", pictures.packed(listed)[:200]):
        monkeypatch.setattr(requests, "get", lambda *args, body=wrong, **more: Answer(body))
        with pytest.raises(SourceError):
            pictures.fetch()
        assert pictures.known().numbers == listed.numbers
    monkeypatch.setattr(requests, "get", lambda *args, **more: Answer(b"", status=404))
    with pytest.raises(SourceError):
        pictures.fetch()
    monkeypatch.setattr(requests, "get", lambda *args, **more: Answer(answer))
    pictures.fetch()
    assert pictures.known().numbers == ["new"]
    assert [path.name for path in conf.DATA_DIR.glob("card*")] == ["card-pictures"]


def test_a_list_that_unpacks_to_too_much_is_refused(listed, monkeypatch):
    monkeypatch.setattr(pictures, "UNPACKED", 1000)
    bomb = zlib.compress(b"0" * 5000, wbits=31)
    monkeypatch.setattr(requests, "get", lambda *args, **more: Answer(bomb))
    with pytest.raises(SourceError):
        pictures.fetch()


def test_only_a_server_with_cards_gets_the_list(settings, tmp_path, monkeypatch, shelf, people):
    settings.DATA_DIR = tmp_path
    asked = []
    monkeypatch.setattr(pictures, "fetch", lambda: asked.append(1))
    cards.fetch_card_pictures()
    assert not asked
    Collection.objects.create(
        owner=people["sam"], name="Cards", type=CollectionType.objects.get(slug="card-games")
    )  # fmt: skip
    cards.fetch_card_pictures()
    assert asked == [1]
    pictures.path().write_bytes(b"")  # it is new
    cards.fetch_card_pictures()
    assert asked == [1]


def test_the_list_stays_out_of_backups(listed):
    assert not making.in_the_backup("card-pictures")


def test_the_camera_asks_whether_a_card_is_known(client, listed, people):
    page = reverse("card_seen")
    assert client.get(page).status_code == 302
    client.force_login(people["robin"])
    print_of = pictures.fingerprint(drawn(1)).hex()
    assert client.get(page, {"picture": print_of}).json() == {"ready": True, "sure": True}
    assert client.get(page, {"picture": pictures.fingerprint(drawn(9)).hex()}).json()["sure"] is False
    assert client.get(page, {"picture": "nonsense"}).json()["sure"] is False


def test_without_a_list_it_is_fetched_once(client, settings, tmp_path, monkeypatch, people):
    settings.DATA_DIR = tmp_path
    asked = []
    monkeypatch.setattr(pictures, "fetch", lambda: asked.append(1))
    client.force_login(people["robin"])
    for _again in range(3):
        assert client.get(reverse("card_seen")).json() == {"ready": False, "sure": False}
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
    shown = client.get(page, {"picture": pictures.fingerprint(drawn(2)).hex()})
    found = shown.context["result"].candidates
    assert found[0].source_id == "aaaa-2" and found[0].series == "Magic 2010"
    assert {"id": "aaaa-2"} in sources[0]["identifiers"] and len(sources) == 1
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
    assert "cards.js" in of_cards and f'data-cards="{reverse("card_seen")}"' in of_cards
    assert "cards.js" not in of_books.text and of_books.context["result"] is None


def test_a_wish_can_be_found_by_its_picture(client, listed, people, sources):
    client.force_login(people["robin"])
    wishes = WishList.objects.create(owner=people["robin"], name="Birthday")
    asked = {"type": "card-games", "picture": pictures.fingerprint(drawn(1)).hex()}
    shown = client.get(reverse("wish_add", args=[wishes.pk]), asked)
    assert shown.context["result"].candidates[0].title == "Lightning Bolt" and "cards.js" in shown.text


def test_a_source_that_cannot_answer_is_named(listed, monkeypatch):
    def refuse(*args, **more):
        raise requests.ConnectionError

    monkeypatch.setattr(requests, "post", refuse)
    result = lookup.pictured([pictures.fingerprint(drawn(1))])
    assert not result.candidates and "Scryfall" in result.problems[0]


# ---- making the list: scripts/card_pictures.py


@pytest.fixture
def maker(monkeypatch):
    """The script, and what it asked for. The sources have two Magic cards, one Pokémon card and one Yu-Gi-Oh! card."""
    monkeypatch.setenv("HOARDSTUFF_DATA_DIR", "")  # put back afterwards
    spec = importlib.util.spec_from_file_location("card_pictures", Path(conf.BASE_DIR) / "scripts/card_pictures.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    magic = [
        {"id": "one", "games": ["paper"], "image_uris": {"small": "https://p.example/1"}},
        {"id": "two", "games": ["paper"], "card_faces": [
            {"image_uris": {"small": "https://p.example/2"}}, {"image_uris": {"small": "https://p.example/3"}}]},
        {"id": "screen", "games": ["arena"], "image_uris": {"small": "https://p.example/4"}},
        {"id": "none", "games": ["paper"], "image_status": "missing", "image_uris": {"small": "https://p.example/5"}},
    ]  # fmt: skip
    pages = {
        "https://api.scryfall.com/bulk-data": {"data": [{"type": "default_cards", "jsonl_download_uri": "https://p.example/all"}]},
        "https://p.example/all": gzip.compress(b"\n".join(json.dumps(card).encode() for card in magic)),
        "https://api.tcgdex.net/v2/en/series/tcgp": {"sets": [{"id": "A1"}]},
        "https://api.tcgdex.net/v2/en/cards": [
            {"id": "base1-4", "localId": "4", "image": "https://p.example/6"},
            {"id": "A1-1", "localId": "1", "image": "https://p.example/7"}, {"id": "base1-5", "localId": "5"}],
        "https://db.ygoprodeck.com/api/v7/cardinfo.php": {
            "data": [{"id": 46986414, "card_images": [{"image_url_small": "https://p.example/8"}]}]},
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
    made = pictures.Known.unpack(gzip.decompress((tmp_path / "new.gz").read_bytes()))
    assert made.numbers == ["one", "two", "two", "base1-4", "46986414"]
    assert made.sources == [("scryfall", 3), ("tcgdex", 1), ("ygoprodeck", 1)]
    assert made.prints[2] == whole(drawn(3))
    asked.clear()
    script.main(str(tmp_path / "again.gz"), str(tmp_path / "new.gz"))
    assert (tmp_path / "again.gz").read_bytes() == (tmp_path / "new.gz").read_bytes()
    assert not [url for url in asked if url[-1].isdigit() or url.endswith("low.webp")]


def test_the_back_that_many_cards_share_is_left_out(maker, tmp_path, monkeypatch):
    script, asked = maker
    script.main(str(tmp_path / "old.gz"))
    monkeypatch.setattr(script, "BACK", whole(drawn(3)) ^ 0b111)
    asked.clear()
    script.main(str(tmp_path / "new.gz"), str(tmp_path / "old.gz"))
    made = pictures.Known.unpack(gzip.decompress((tmp_path / "new.gz").read_bytes()))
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
    release, name = pictures.ADDRESS.split("/")[-2:]
    assert f"LIST: {name}\n" in work and f"gh release upload {release} " in work
