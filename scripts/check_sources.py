#!/usr/bin/env python3
"""Asks each lookup source a real question and checks the answer: python3 scripts/check_sources.py

The tests use sample answers, so this is what notices a source that changed. Google Books,
TMDB and BoardGameGeek are only asked when their HOARDSTUFF_ key is set."""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hoardstuff.settings")
os.environ["HOARDSTUFF_DATA_DIR"] = tempfile.mkdtemp(prefix="hoardstuff-sources-")

import django  # noqa: E402

django.setup()

from django.core.management import call_command  # noqa: E402

from hoardstuff.inventory import covers  # noqa: E402
from hoardstuff.lookup import ASKED_AGAIN, again, find, sources  # noqa: E402
from hoardstuff.lookup.http import BUSY, SourceError  # noqa: E402

# source, what to ask, a word the title must have, details that must be filled in, whether it has a cover
QUESTIONS = [
    (sources.OpenLibrary.by_identifier, ["9780441013593"], "dune", ["publisher", "pages"], True),
    (sources.OpenLibrary.search, ["The Left Hand of Darkness"], "darkness", [], True),
    (sources.MusicBrainz.by_identifier, ["724384260958"], "", ["format", "tracks"], False),
    (sources.MusicBrainz.search, ["Homogenic Björk"], "homogenic", ["format", "tracks"], False),
    (sources.Wikidata.search, ["Blade Runner", "screen"], "blade runner", ["runtime", "cast"], False),
    (sources.Wikidata.search, ["Catan", "boardgames"], "catan", ["max_players", "maker"], False),
    (sources.UpcItemDb.by_identifier, ["029877030712"], "", [], False),
]
if os.environ.get("HOARDSTUFF_GOOGLE_BOOKS_KEY"):
    QUESTIONS.append((sources.GoogleBooks.by_identifier, ["9780441013593"], "dune", ["pages"], True))
if os.environ.get("HOARDSTUFF_TMDB_KEY"):
    QUESTIONS.append((sources.Tmdb.search, ["Blade Runner"], "blade runner", ["runtime", "cast"], True))
if os.environ.get("HOARDSTUFF_BGG_TOKEN"):
    QUESTIONS.append((sources.BoardGameGeek.search, ["Catan"], "catan", ["max_players", "complexity"], True))


def problem(ask, words, title, details, cover) -> str:
    try:
        found = ask(*words)
    except SourceError as error:
        return str(error)
    if not found:
        return "nothing found"
    first = found[0]
    if more := getattr(ask.__self__, "enrich", None):
        # Not lookup.enrich, which keeps quiet about a source that is busy.
        try:
            first = more(first)
        except SourceError as error:
            return f"looking closer: {error}"
    print(f"  {len(found)} found. First: {first}"[:900])
    if title not in first.title.lower():
        return f"unexpected title {first.title!r}"
    if missing := [key for key in details if not (first.data.get(key) or getattr(first, key, ""))]:
        return f"missing {', '.join(missing)}"
    if first.pictures:
        address, picture = covers.fetch(first.pictures) or ("", None)
        print(f"  cover: {picture.size} from {address}" if picture else "  no cover")
        if cover and not picture:
            return "the cover didn't load"
    if first.source in ASKED_AGAIN:
        try:
            now = again(first.source, first.source_id, words[-1])
        except SourceError as error:
            return f"asked again: {error}"
        if not now or title not in now.title.lower():
            return f"asked again for {first.source_id}, it gave {now}"
    return ""


def main() -> None:
    call_command("migrate", verbosity=0)
    failed = 0
    for ask, words, *expected in QUESTIONS:
        print(f"{ask.__self__.name}, {ask.__name__}: {', '.join(words)}")
        if wrong := problem(ask, words, *expected):
            # MusicBrainz often turns away the shared addresses GitHub's machines have.
            if any(f"({status})" in wrong for status in BUSY):
                print(f"::warning title={ask.__self__.name}::{wrong}")
                continue
            failed += 1
            print(f"::error title={ask.__self__.name}::{ask.__name__}({', '.join(words)}): {wrong}")
    # The whole way, for a thing whose database doesn't know barcodes.
    result = find("boardgames", "029877030712")
    print("Barcode to game:", result.product, "->", [c.title for c in result.candidates], result.problems)
    failed += not result.product
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
