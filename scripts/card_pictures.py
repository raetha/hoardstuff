#!/usr/bin/env python3
"""Makes the list that every server recognizes cards by: python3 scripts/card_pictures.py <file> [<the last one>]

It looks at a small picture of every card at Scryfall, TCGdex and YGOPRODeck, and keeps only a fingerprint and the
card's number there. With the last list, it only gets the pictures of cards that aren't on it. What each source
allows is in docs/integrations.md, "Card games"."""

import gzip
import io
import json
import os
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hoardstuff.settings")
os.environ["HOARDSTUFF_DATA_DIR"] = tempfile.mkdtemp(prefix="hoardstuff-cards-")

import requests  # noqa: E402
from PIL import Image  # noqa: E402

from hoardstuff.lookup import pictures  # noqa: E402

AGENT = {"User-Agent": "HoardStuff card pictures (+https://github.com/raetha/hoardstuff)", "Accept": "*/*"}
PACE = {"scryfall": 20, "tcgdex": 10, "ygoprodeck": 8}  # pictures a second. YGOPRODeck blocks who asks for over 20
TRIES = 3
MISSING = 0.03  # a list that lacks more of a source's cards than this isn't published
# About 1,500 Magic cards with two sides have this same picture as their second, so it doesn't tell which card it is.
BACK = 0xD234827FFFD661B26A52485491CFAD732D4B7D88002D9E6F2DEB7CA000089E6F


def ask(address: str) -> requests.Response:
    for attempt in range(TRIES):
        try:
            answer = requests.get(address, headers=AGENT, timeout=60)
            if answer.status_code < 500 and answer.status_code != 429:
                answer.raise_for_status()
                return answer
        except requests.ConnectionError, requests.Timeout:
            pass
        time.sleep(5 * (attempt + 1))
    raise requests.ConnectionError(f"no answer from {address}")


def scryfall() -> Iterator[tuple[str, str]]:
    """The number and the picture of each printing in English, or in the language it only has."""
    kinds = ask("https://api.scryfall.com/bulk-data").json()["data"]
    address = next(kind["jsonl_download_uri"] for kind in kinds if kind["type"] == "default_cards")
    with requests.get(address, headers=AGENT, timeout=60, stream=True) as answer:
        answer.raise_for_status()
        # Half a gigabyte once unpacked, with a card on each line.
        for line in gzip.GzipFile(fileobj=answer.raw):
            card = json.loads(line)
            if "paper" not in card.get("games", ()) or card.get("image_status") in ("placeholder", "missing"):
                continue
            for side in [card] if card.get("image_uris") else card.get("card_faces") or []:
                if small := (side.get("image_uris") or {}).get("small"):
                    yield card["id"], small


def tcgdex() -> Iterator[tuple[str, str]]:
    root = "https://api.tcgdex.net/v2/en"
    on_phones = {found["id"] for found in ask(f"{root}/series/tcgp").json()["sets"]}
    for card in ask(f"{root}/cards").json():
        if card.get("image") and card["id"].removesuffix(f"-{card['localId']}") not in on_phones:
            yield card["id"], f"{card['image']}/low.webp"


def ygoprodeck() -> Iterator[tuple[str, str]]:
    for card in ask("https://db.ygoprodeck.com/api/v7/cardinfo.php").json()["data"]:
        for picture in card.get("card_images") or []:
            yield str(card["id"]), picture["image_url_small"]


SOURCES = {"scryfall": scryfall, "tcgdex": tcgdex, "ygoprodeck": ygoprodeck}


def look(cards: list[tuple[str, str]], a_second: int) -> list[tuple[str, int]]:
    """The fingerprints of these, without those whose picture isn't there or can't be read."""
    turn, following = threading.Lock(), time.monotonic()

    def one(card: tuple[str, str]) -> tuple[str, int] | None:
        nonlocal following
        with turn:
            following = max(following, time.monotonic()) + 1 / a_second
            wait = following - time.monotonic()
        time.sleep(max(0, wait))
        number, address = card
        try:
            with Image.open(io.BytesIO(ask(address).content)) as picture:
                if picture.width > picture.height:  # a card that lies on its side is held upright
                    picture = picture.rotate(90, expand=True)
                return number, int.from_bytes(pictures.fingerprint(picture))
        except (requests.RequestException, OSError) as exc:
            print(f"  {number}: {type(exc).__name__}", flush=True)
            return None

    with ThreadPoolExecutor(12) as several:
        return [found for found in several.map(one, cards) if found]


def make(last: pictures.Known) -> pictures.Known:
    made, start, before = pictures.Known(), 0, {}
    for key, count in last.sources:
        rows = before.setdefault(key, {})
        for row in range(start, start + count):
            rows.setdefault(last.numbers[row], []).append(last.prints[row])
        start += count
    for key, listed in SOURCES.items():
        cards = list(listed())
        there = before.get(key, {})
        new = [card for card in cards if card[0] not in there]
        print(f"{key}: {len(cards)} pictures, {len(new)} of them new", flush=True)
        kept = [(number, one) for number in dict.fromkeys(card[0] for card in cards) for one in there.get(number, ())]
        fresh = look(new, PACE[key])
        if len(new) - len(fresh) > len(cards) * MISSING or not kept + fresh:
            sys.exit(f"{key} only gave {len(fresh)} of {len(new)} new pictures. Nothing is written.")
        found = [(number, one) for number, one in kept + fresh if (one ^ BACK).bit_count() > pictures.SURE]
        made.numbers += [number for number, _one in found]
        made.prints += [one for _number, one in found]
        made.sources.append((key, len(found)))
    return made


def main(target: str, last: str = "") -> None:
    known = pictures.Known()
    if last and Path(last).exists():
        try:
            known = pictures.Known.unpack(gzip.decompress(Path(last).read_bytes()))
        except (OSError, ValueError) as exc:
            print(f"The last list can't be used, so everything is looked at again: {exc}")
    made = make(known)
    Path(target).write_bytes(pictures.packed(made))
    print(f"{len(made.prints)} fingerprints, {Path(target).stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main(*sys.argv[1:])
