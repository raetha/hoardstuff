#!/usr/bin/env python3
"""Makes the list that every server recognizes cards by: python3 scripts/card_pictures.py <file> [<the last one>]

It looks at a small picture of every card that the plugins with every_card list, and keeps only a fingerprint, the
card's number there, and its name, set, number and year. With the last list, it only gets the pictures of cards that
aren't on it. What each source allows is in docs/integrations.md, "Card games"."""

import gzip
import importlib
import io
import os
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hoardstuff.settings")
os.environ["HOARDSTUFF_DATA_DIR"] = tempfile.mkdtemp(prefix="hoardstuff-cards-")

import django  # noqa: E402
import requests  # noqa: E402
from PIL import Image  # noqa: E402

django.setup()

from hoardstuff.card_games import CardGame  # noqa: E402
from hoardstuff.lookup import SourceError  # noqa: E402
from hoardstuff.plugins import Listed, Plugin, running  # noqa: E402
from hoardstuff.plugins.loading import loaded  # noqa: E402
from hoardstuff.plugins.recognizing import Printed  # noqa: E402

assert running.loaded()["card-scanning"], "its code is what makes a list"
known_cards = importlib.import_module("hoardstuff_plugin_card_scanning.known")
prints = importlib.import_module("hoardstuff_plugin_card_scanning.prints")
Known = known_cards.Known

AGENT = {"User-Agent": "HoardStuff card pictures (+https://github.com/raetha/hoardstuff)", "Accept": "*/*"}
TRIES = 3
MISSING = 0.03  # a list that lacks more of a source's cards than this isn't published


def ask(address: str, **how) -> requests.Response:
    for attempt in range(TRIES):
        try:
            answer = requests.get(address, headers=AGENT, timeout=60, **how)
            if answer.status_code < 500 and answer.status_code != 429:
                if answer.status_code >= 400:
                    raise SourceError(f"{address} answered {answer.status_code}", answer.status_code)
                return answer
        except requests.ConnectionError, requests.Timeout:
            pass
        time.sleep(5 * (attempt + 1))
    raise SourceError(f"no answer from {address}")


def sources() -> list[Plugin]:
    """The plugins that can list every card of their game."""
    return [plugin for _key, plugin in sorted(loaded().plugins.items()) if plugin.can("every_card")]


def fingerprint(picture: Image.Image) -> bytes:
    """Of a picture that shows a whole card and nothing else."""
    small = picture.convert("RGB").resize((prints.SIDE, prints.SIDE), Image.Resampling.BOX)
    return prints.fingerprint(list(small.get_flattened_data()))


def look(cards: list[Listed], a_second: int) -> list[tuple[str, int]]:
    """The fingerprints of these, without those whose picture isn't there or can't be read."""
    turn, following = threading.Lock(), time.monotonic()

    def one(card: Listed) -> tuple[str, int] | None:
        nonlocal following
        with turn:
            following = max(following, time.monotonic()) + 1 / a_second
            wait = following - time.monotonic()
        time.sleep(max(0, wait))
        number, address = card.source_id, card.picture
        try:
            with Image.open(io.BytesIO(ask(address).content)) as picture:
                if picture.width > picture.height:  # a card that lies on its side is held upright
                    picture = picture.rotate(90, expand=True)
                return number, int.from_bytes(fingerprint(picture))
        except (SourceError, requests.RequestException, OSError) as exc:
            print(f"  {number}: {type(exc).__name__}", flush=True)
            return None

    with ThreadPoolExecutor(12) as several:
        return [found for found in several.map(one, cards) if found]


def is_back(one: int, game: CardGame) -> bool:
    return any((one ^ back).bit_count() <= known_cards.SURE for back in game.backs)


def make(last: Known) -> Known:
    made, start, before = Known(), 0, {}
    for key, count in last.sources:
        rows = before.setdefault(key, {})
        for row in range(start, start + count):
            rows.setdefault(last.numbers[row], []).append(last.prints[row])
        start += count
    for plugin in sources():
        key, cards = plugin.key, list(plugin.every_card(ask))
        there = before.get(key, {})
        new = [card for card in cards if card.source_id not in there]
        print(f"{key}: {len(cards)} pictures, {len(new)} of them new", flush=True)
        numbers = dict.fromkeys(card.source_id for card in cards)
        kept = [(number, one) for number in numbers for one in there.get(number, ())]
        fresh = look(new, plugin.pictures_a_second)
        if len(new) - len(fresh) > len(cards) * MISSING or not kept + fresh:
            sys.exit(f"{key} only gave {len(fresh)} of {len(new)} new pictures. Nothing is written.")
        found = [(number, one) for number, one in kept + fresh if not is_back(one, plugin.game)]
        # A card with two sides has a row for each, and both of its names on both.
        names: dict[str, list[Printed]] = {}
        for card in cards:
            names.setdefault(card.source_id, []).append(card.printed)
        both = {
            number: replace(sides[0], name="|".join(dict.fromkeys(side.name for side in sides))).pack()
            for number, sides in names.items()
        }
        made.numbers += [number for number, _one in found]
        made.texts += [both[number] for number, _one in found]
        made.prints += [one for _number, one in found]
        made.sources.append((key, len(found)))
    return made


def main(target: str, last: str = "") -> None:
    known = Known()
    if last and Path(last).exists():
        try:
            known = Known.unpack(gzip.decompress(Path(last).read_bytes()))
        except (OSError, ValueError) as exc:
            print(f"The last list can't be used, so everything is looked at again: {exc}")
    made = make(known)
    Path(target).write_bytes(gzip.compress(made.pack(), mtime=0))
    print(f"{len(made.prints)} fingerprints, {Path(target).stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main(*sys.argv[1:])
