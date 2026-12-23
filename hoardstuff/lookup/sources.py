"""The outside sources. Each turns its own answers into Candidates; __init__ decides which to ask."""

import html
import json
import re
from datetime import UTC, datetime
from hashlib import sha256
from urllib.parse import quote, urlencode
from xml.etree import ElementTree

from django.core.cache import cache

from hoardstuff import connections
from hoardstuff.inventory import identifiers

from . import platforms
from .candidate import Candidate
from .http import SourceError, ask_once, fetch
from .words import Words, plain

FEW = 10  # results to a page
MANY_EDITIONS = 500


def _json(name: str, body: bytes, kind: type = dict):
    """An answer read as JSON. An empty one when it isn't of the *kind* the source normally sends."""
    if not body:
        return kind()
    try:
        answer = json.loads(body)
    except ValueError as exc:
        raise SourceError(f"{name} sent something that can't be read.") from exc
    return answer if isinstance(answer, kind) else kind()


def _year(value) -> int | None:
    found = re.search(r"\b(1[4-9]\d\d|20\d\d)\b", str(value or ""))
    return int(found[1]) if found else None


def _joined(values, limit: int = 6) -> str:
    return ", ".join(list(dict.fromkeys(str(v) for v in values if v))[:limit])


def _several(values, limit: int = 8) -> list[str]:
    return list(dict.fromkeys(str(v).strip() for v in values if v))[:limit]


def _on_platforms(game: Candidate, years: dict[str, int | None]) -> Candidate:
    """The game with what it came out for. When that is one platform, a copy can only be for that."""
    if len(years) == 1:
        game.data["platform"] = next(iter(years))
    else:
        game.platforms = years
    return game


def _which(game: Candidate | None, platform: str) -> Candidate | None:
    """The game on the *platform* its source_id named, if it named one."""
    return game.on(platform) if game and platform else game


# What sources call languages: ISO 639-1, and the older codes libraries use.
LANGUAGES = {
    "en": "English", "eng": "English", "de": "German", "ger": "German", "fr": "French", "fre": "French",
    "es": "Spanish", "spa": "Spanish", "it": "Italian", "ita": "Italian", "nl": "Dutch", "dut": "Dutch",
    "pt": "Portuguese", "por": "Portuguese", "sv": "Swedish", "swe": "Swedish", "da": "Danish", "dan": "Danish",
    "no": "Norwegian", "nor": "Norwegian", "fi": "Finnish", "fin": "Finnish", "pl": "Polish", "pol": "Polish",
    "ru": "Russian", "rus": "Russian", "ja": "Japanese", "jpn": "Japanese", "zh": "Chinese", "chi": "Chinese",
    "ko": "Korean", "kor": "Korean", "la": "Latin", "lat": "Latin", "ara": "Arabic", "cze": "Czech",
    "gre": "Greek", "heb": "Hebrew", "hun": "Hungarian", "tur": "Turkish", "ukr": "Ukrainian",
}  # fmt: skip
BINDINGS = (
    ("e-?book|electronic|kindle", "Ebook"),
    ("audio|cassette|mp3", "Audiobook"),
    ("hard|cloth|library binding", "Hardcover"),
    ("paper|softcover|soft cover|pocket", "Paperback"),
)


def _binding(text: str) -> str:
    return next((ours for words, ours in BINDINGS if re.search(words, text, re.IGNORECASE)), "")


def _series(text: str) -> tuple[str, str]:
    """The name and number in a series statement, such as "Discworld ; 8" or "Discworld (Book 8)"."""
    number = r"(?:\s*[,;:(#\-–]+\s*|\s+(?=(?:no|nr|bk|book|vol|volume|pt|part)\b))"
    number += r"(?:(?:no|nr|bk|book|vol|volume|pt|part)\b\.?)?\s*#?\s*(\d+(?:\.\d+)?)\s*\)?$"
    found = re.fullmatch(rf"(.*?){number}", text.strip(), re.IGNORECASE)
    return (found[1].strip(" ,;:(-–"), found[2]) if found else (text.strip(), "")


class OpenLibrary:
    key, name = "openlibrary", "Open Library"

    @classmethod
    def by_identifier(cls, isbn: str) -> list[Candidate]:
        return [cls._edition(book, isbn) for book in cls._books(f"ISBN:{isbn}")]

    @classmethod
    def by_id(cls, source_id: str, kind: str) -> Candidate | None:
        """An edition (OL1M), or for a result found by title the work (OL1W)."""
        if source_id.endswith("M"):
            found = [cls._edition(book, "") for book in cls._books(f"OLID:{source_id}")]
        else:
            found = cls.search(Words(f"key:/works/{source_id}"))
        return next((book for book in found if book.source_id == source_id), None)

    @classmethod
    def _books(cls, key: str) -> list[dict]:
        params = {"bibkeys": key, "jscmd": "data", "format": "json"}
        return list(_json(cls.name, fetch(cls.name, "https://openlibrary.org/api/books", params, pace=1)).values())

    @classmethod
    def enrich(cls, found: Candidate) -> Candidate:
        """Adds what only an edition's own record has, and the summary, which belongs to the work."""
        if not found.source_id.endswith("M"):
            return found
        address = f"https://openlibrary.org/books/{quote(found.source_id)}.json"
        book = _json(cls.name, fetch(cls.name, address, pace=1))
        found.series, found.series_number = _series(next(iter(book.get("series") or []), ""))
        found.data |= cls._copy(book)
        work = next((w.get("key", "") for w in book.get("works") or []), "")
        if re.fullmatch(r"/works/OL\d+W", work):
            about = _json(cls.name, fetch(cls.name, f"https://openlibrary.org{work}.json", pace=1)).get("description")
            found.data["summary"] = about.get("value", "") if isinstance(about, dict) else about or ""
        return found

    @staticmethod
    def _copy(book: dict) -> dict:
        """What an edition's own record says about how it was made."""
        languages = [(entry.get("key") or "").rsplit("/", 1)[-1] for entry in book.get("languages") or []]
        return {
            "edition": book.get("edition_name") or "",
            "format": _binding(book.get("physical_format") or ""),
            "language": _joined(LANGUAGES.get(code, code) for code in languages),
        }

    @classmethod
    def _edition(cls, book: dict, isbn: str) -> Candidate:
        title = book.get("title", "")
        if book.get("subtitle"):
            title += f": {book['subtitle']}"
        cover = (book.get("cover") or {}).get("large", "")
        return Candidate(
            title=title,
            maker=_joined(a.get("name") for a in book.get("authors", [])),
            year=_year(book.get("publish_date")),
            identifier=isbn,
            data={
                "publisher": _joined((p.get("name") for p in book.get("publishers", [])), 2),
                "published": book.get("publish_date", ""),
                "pages": book.get("number_of_pages"),
                "subjects": _several(s.get("name") for s in book.get("subjects", [])),
            },
            cover_url=cover,
            cover_full=cover.replace("-L.jpg", ".jpg"),  # as it was uploaded
            source=cls.key,
            source_id=(book.get("key") or "").rsplit("/", 1)[-1],
            source_url=book.get("url", "").replace("http://", "https://", 1),
            exact=True,
        )

    @staticmethod
    def _query(words: Words) -> str:
        asked = {"title": words.title, "author": words.maker, "publisher": words.publisher}
        parts = [f"{field}:({' '.join(plain(text))})" for field, text in asked.items() if plain(text)]
        if words.year:
            parts.append(f"publish_year:{words.year}")
        return " ".join([words.text, *parts]).strip()

    @classmethod
    def search(cls, words: Words, page: int = 1) -> list[Candidate]:
        fields = "key,title,author_name,first_publish_year,cover_i,number_of_pages_median,publisher"
        params = {"q": cls._query(words), "limit": FEW, "page": page, "fields": fields}
        body = fetch(cls.name, "https://openlibrary.org/search.json", params, pace=1)
        return [
            Candidate(
                title=book["title"],
                maker=_joined(book.get("author_name", []), 3),
                year=book.get("first_publish_year"),
                data={"pages": book.get("number_of_pages_median")},
                cover_url=f"https://covers.openlibrary.org/b/id/{int(book['cover_i'])}-L.jpg"
                if book.get("cover_i")
                else "",
                cover_full=f"https://covers.openlibrary.org/b/id/{int(book['cover_i'])}.jpg"
                if book.get("cover_i")
                else "",
                source=cls.key,
                source_id=book["key"].rsplit("/", 1)[-1],
                source_url=f"https://openlibrary.org{book['key']}",
            )
            for book in _json(cls.name, body).get("docs", [])
            if book.get("title")
        ]

    @classmethod
    def editions(cls, work: Candidate) -> tuple[list[Candidate], int]:
        """The editions of a book that search() found, and how many there are in all."""
        body = fetch(
            cls.name,
            f"https://openlibrary.org/works/{quote(work.source_id)}/editions.json",
            {"limit": MANY_EDITIONS},
            pace=1,
        )
        answer = _json(cls.name, body)
        found = [cls._one_of(work, book) for book in answer.get("entries", []) if book.get("key")]
        return found, answer.get("size") or len(found)

    @classmethod
    def _one_of(cls, work: Candidate, book: dict) -> Candidate:
        title = book.get("title") or work.title
        if book.get("subtitle"):
            title += f": {book['subtitle']}"
        isbns = [identifiers.parse(str(code)) for code in (*book.get("isbn_13", []), *book.get("isbn_10", []))]
        # A cover number can be -1 or empty, for one that was taken away.
        covers = [number for number in book.get("covers") or [] if isinstance(number, int) and number > 0]
        series, number = _series(next(iter(book.get("series") or []), ""))
        return Candidate(
            title=title,
            maker=work.maker,
            year=_year(book.get("publish_date")),
            identifier=next((isbn for isbn in isbns if isbn), ""),
            data={
                **cls._copy(book),
                "publisher": _joined(book.get("publishers", []), 2),
                "published": book.get("publish_date", ""),
                "pages": book.get("number_of_pages"),
            },
            series=series,
            series_number=number,
            cover_url=f"https://covers.openlibrary.org/b/id/{covers[0]}-L.jpg" if covers else "",
            cover_full=f"https://covers.openlibrary.org/b/id/{covers[0]}.jpg" if covers else "",
            source=cls.key,
            source_id=book["key"].rsplit("/", 1)[-1],
            source_url=f"https://openlibrary.org{book['key']}",
        )


class GoogleBooks:
    key, name = "googlebooks", "Google Books"

    @classmethod
    def by_identifier(cls, isbn: str) -> list[Candidate]:
        return cls._ask(f"isbn:{isbn}", isbn)[:1]

    @classmethod
    def search(cls, words: Words, page: int = 1) -> list[Candidate]:
        asked = {"intitle": words.title, "inauthor": words.maker, "inpublisher": words.publisher}
        parts = [f'{field}:"{" ".join(plain(text))}"' for field, text in asked.items() if plain(text)]
        # It has no way to ask for a year, so that only narrows what came back.
        found = cls._ask(" ".join([words.text, *parts]).strip() or str(words.year), page=page)
        return [book for book in found if not words.year or book.year == words.year]

    @classmethod
    def by_id(cls, source_id: str, kind: str) -> Candidate | None:
        volume = cls._get(f"/{quote(source_id)}")
        return cls._volume(volume, "") if volume.get("volumeInfo") else None

    @classmethod
    def enrich(cls, found: Candidate) -> Candidate:
        """Adds the larger cover, which search results leave out."""
        if not found.cover_full and (one := cls.by_id(found.source_id, "books")):
            found.cover_full = one.cover_full
        return found

    @classmethod
    def _get(cls, path: str = "", **params) -> dict:
        if key := connections.key("googlebooks"):
            params["key"] = key
        return _json(cls.name, fetch(cls.name, f"https://www.googleapis.com/books/v1/volumes{path}", params))

    @classmethod
    def _ask(cls, query: str, isbn: str = "", page: int = 1) -> list[Candidate]:
        found = cls._get(q=query, maxResults=FEW, startIndex=(page - 1) * FEW, printType="books").get("items", [])
        return [cls._volume(v, isbn) for v in found if v.get("volumeInfo")]

    @classmethod
    def _volume(cls, volume: dict, isbn: str) -> Candidate:
        info = volume["volumeInfo"]
        codes = {c.get("type"): c.get("identifier", "") for c in info.get("industryIdentifiers", [])}
        title = info.get("title", "")
        if info.get("subtitle"):
            title += f": {info['subtitle']}"
        pictures = {size: url.replace("http://", "https://", 1) for size, url in info.get("imageLinks", {}).items()}
        # One volume's description has markup, which a list of them leaves out.
        summary = re.sub(r"<(br|/p)\b[^>]*>", "\n", info.get("description", ""))
        return Candidate(
            title=title,
            maker=_joined(info.get("authors", [])),
            year=_year(info.get("publishedDate")),
            identifier=isbn or codes.get("ISBN_13", ""),
            data={
                "publisher": info.get("publisher", ""),
                "published": info.get("publishedDate", ""),
                "pages": info.get("pageCount"),
                "language": LANGUAGES.get(info.get("language", ""), info.get("language", "")),
                "subjects": _several(info.get("categories", [])),
                "summary": html.unescape(re.sub(r"<[^>]+>", "", summary)).strip(),
            },
            cover_url=pictures.get("thumbnail", ""),
            cover_full=next((pictures[s] for s in ("extraLarge", "large", "medium", "small") if s in pictures), ""),
            source=cls.key,
            source_id=volume.get("id", ""),
            source_url=f"https://books.google.com/books?id={quote(volume.get('id', ''))}",
            exact=bool(isbn),
        )


class MusicBrainz:
    key, name = "musicbrainz", "MusicBrainz"
    API = "https://musicbrainz.org/ws/2/release"

    @classmethod
    def by_identifier(cls, barcode: str) -> list[Candidate]:
        # A UPC is sometimes entered there with the leading zero of its EAN form.
        either = f"barcode:{barcode} OR barcode:0{barcode}" if len(barcode) == 12 else f"barcode:{barcode}"
        found = cls._ask(either, barcode)
        # A download can share the barcode of the disc, but only the disc was scanned.
        return sorted(found, key=lambda c: c.data["format"] == "Digital")

    @classmethod
    def search(cls, words: Words, page: int = 1) -> list[Candidate]:
        anywhere = [
            f"(release:{word} OR artist:{word} OR label:{word} OR catno:{word})" for word in cls._terms(words.text)
        ]
        asked = {"release": words.title, "artist": words.maker, "label": words.publisher}
        named = [f"{field}:{word}" for field, text in asked.items() for word in cls._terms(text)]
        year = [f"date:{words.year}*"] if words.year else []
        if not (every := [*anywhere, *named, *year]):
            return []
        # With a word it doesn't know, whatever matches the others best is still worth seeing.
        query = " AND ".join(every) if cls._ask(" AND ".join(every)) else " OR ".join(every)
        return cls._ask(query, page=page)

    @staticmethod
    def _terms(text: str) -> list[str]:
        """Each word, quoted so that none of it is taken for the search language."""
        return [f'"{word}"' for word in plain(text)]

    @classmethod
    def _ask(cls, query: str, barcode: str = "", page: int = 1) -> list[Candidate]:
        params = {"query": query, "limit": FEW, "offset": (page - 1) * FEW, "fmt": "json"}
        body = fetch(cls.name, cls.API, params, pace=1)
        return [cls._release(r, barcode) for r in _json(cls.name, body).get("releases", [])]

    @classmethod
    def by_id(cls, source_id: str, kind: str) -> Candidate | None:
        release = cls._one(source_id)
        return cls._release(release) if release else None

    @classmethod
    def _one(cls, source_id: str) -> dict:
        params = {"inc": "artist-credits+labels+recordings", "fmt": "json"}
        return _json(cls.name, fetch(cls.name, f"{cls.API}/{quote(source_id)}", params, pace=1))

    @classmethod
    def _release(cls, release: dict, barcode: str = "") -> Candidate:
        media = release.get("media") or []
        labels = release.get("label-info") or []
        artist = "".join(
            (c.get("name") or c.get("artist", {}).get("name", "")) + (c.get("joinphrase") or "")
            for c in release.get("artist-credit") or []
        )
        return Candidate(
            title=release.get("title", ""),
            maker=artist,
            year=_year(release.get("date")),
            identifier=barcode or release.get("barcode") or "",
            data={
                "format": cls._format(media[0].get("format") if media else ""),
                "label": _joined((entry.get("label") or {}).get("name") for entry in labels),
                "catalogue_number": _joined((entry.get("catalog-number") for entry in labels), 2),
                "country": release.get("country", ""),
                "discs": len(media) or None,
                "tracks": cls._tracks(media),
            },
            cover_url=f"https://coverartarchive.org/release/{release['id']}/front-500",
            cover_full=f"https://coverartarchive.org/release/{release['id']}/front-1200",
            source=cls.key,
            source_id=release["id"],
            source_url=f"https://musicbrainz.org/release/{release['id']}",
            exact=bool(barcode),
        )

    @staticmethod
    def _format(medium: str | None) -> str:
        medium = medium or ""
        if "7" in medium and "Vinyl" in medium:
            return '7" single'
        for word, ours in (("Vinyl", "LP"), ("CD", "CD"), ("Cassette", "Cassette"), ("Digital", "Digital")):
            if word in medium:
                return ours
        return ""

    @staticmethod
    def _tracks(media: list[dict]) -> str:
        lines = []
        for medium in media:
            for track in medium.get("tracks") or []:
                seconds = round((track.get("length") or 0) / 1000)
                length = f" ({seconds // 60}:{seconds % 60:02})" if seconds else ""
                lines.append(f"{track.get('number', '')}. {track.get('title', '')}{length}".lstrip(". "))
        return "\n".join(lines)

    @classmethod
    def enrich(cls, found: Candidate) -> Candidate:
        """Adds the track list, which search results leave out."""
        if release := cls._one(found.source_id):
            found.data["tracks"] = cls._tracks(release.get("media") or [])
        return found


class Tmdb:
    key, name = "tmdb", "TMDB"

    @classmethod
    def ready(cls) -> bool:
        return bool(connections.key("tmdb"))

    @classmethod
    def _get(cls, path: str, **params) -> dict:
        key = connections.key("tmdb")
        # TMDB gives out a short key and a long token; either works here.
        headers = {"Authorization": f"Bearer {key}"} if len(key) > 40 else {}
        if not headers:
            params["api_key"] = key
        return _json(cls.name, fetch(cls.name, f"https://api.themoviedb.org/3/{path}", params, headers))

    @classmethod
    def search(cls, words: Words, page: int = 1) -> list[Candidate]:
        title = words.title or words.text
        if words.maker:
            found = cls._made_by(words.maker, title)
        elif title:
            found = cls._get("search/multi", query=title, page=(page + 1) // 2).get("results", [])
            people = [r for r in found if r.get("media_type") == "person"]
            named = [r for r in people if (r.get("name") or "").lower() == title.lower()]
            if named or len(people) == len(found) > 0:
                # A name was typed, so what that person made is what they are after.
                found = cls._credits((named or people)[0]["id"])
            else:
                # Each of its pages holds two of ours.
                found = found[FEW:] if page % 2 == 0 else found[:FEW]
                return cls._candidates(found, words.year)
        else:
            return []
        return cls._candidates(found, words.year)[(page - 1) * FEW : page * FEW]

    @classmethod
    def _made_by(cls, name: str, title: str) -> list[dict]:
        people = cls._get("search/person", query=name).get("results", [])
        wanted = title.lower()
        found = cls._credits(people[0]["id"]) if people else []
        return [r for r in found if wanted in (r.get("title") or r.get("name") or "").lower()]

    @classmethod
    def _credits(cls, person: int) -> list[dict]:
        """What someone directed, created or acted in, best known first."""
        answer = cls._get(f"person/{int(person)}/combined_credits")
        made = [r for r in answer.get("crew", []) if r.get("job") in ("Director", "Creator")]
        by_id = {(r.get("media_type"), r["id"]): r for r in (*answer.get("cast", []), *made)}
        return sorted(by_id.values(), key=lambda r: -(r.get("vote_count") or 0))

    @classmethod
    def _candidates(cls, found: list[dict], year: int | None) -> list[Candidate]:
        made = [cls._title(r, f"{r['media_type']}/{r['id']}") for r in found if r.get("media_type") in ("movie", "tv")]
        return [c for c in made if not year or c.year == year]

    @classmethod
    def by_id(cls, source_id: str, kind: str) -> Candidate | None:
        if not cls.ready():
            raise SourceError(f"{cls.name} needs a key.")
        info = cls._one(source_id)
        return cls._title(info, source_id) if info.get("id") else None

    @classmethod
    def _one(cls, source_id: str) -> dict:
        return cls._get(source_id, append_to_response="credits")

    @classmethod
    def _title(cls, info: dict, source_id: str) -> Candidate:
        poster = info.get("poster_path")
        return Candidate(
            title=info.get("title") or info.get("name", ""),
            year=_year(info.get("release_date") or info.get("first_air_date")),
            data={"summary": info.get("overview", "")},
            cover_url=f"https://image.tmdb.org/t/p/w500{poster}" if poster else "",
            cover_full=f"https://image.tmdb.org/t/p/original{poster}" if poster else "",
            source=cls.key,
            source_id=source_id,
            source_url=f"https://www.themoviedb.org/{source_id}",
        )

    @classmethod
    def enrich(cls, found: Candidate) -> Candidate:
        info = cls._one(found.source_id)
        # TMDB says "Ghostbusters Collection". Here a collection is what someone owns.
        found.series = re.sub(
            r"\s+collection$", "", (info.get("belongs_to_collection") or {}).get("name") or "", flags=re.IGNORECASE
        )
        credits = info.get("credits", {})
        directors = [p["name"] for p in credits.get("crew", []) if p.get("job") == "Director"]
        found.maker = _joined(directors or (p.get("name") for p in info.get("created_by", [])))
        found.data |= {
            "runtime": info.get("runtime"),
            "genre": _several(g.get("name") for g in info.get("genres", [])),
            "cast": _several(p.get("name") for p in credits.get("cast", [])),
            "studio": _joined((c.get("name") for c in info.get("production_companies", [])), 2),
        }
        return found


class BoardGameGeek:
    key, name = "bgg", "BoardGameGeek"

    @classmethod
    def ready(cls) -> bool:
        return bool(connections.key("bgg"))

    @classmethod
    def _get(cls, path: str, **params) -> ElementTree.Element:
        headers = {"Authorization": f"Bearer {connections.key('bgg')}"}
        body = fetch(cls.name, f"https://boardgamegeek.com/xmlapi2/{path}", params, headers, pace=1)
        # A document type could define entities that expand without end; these answers never have one.
        if b"<!DOCTYPE" in body[:1000] or b"<!ENTITY" in body:
            raise SourceError(f"{cls.name} sent something that can't be read.")
        try:
            return ElementTree.fromstring(body or b"<items/>")
        except ElementTree.ParseError as exc:
            raise SourceError(f"{cls.name} sent something that can't be read.") from exc

    @classmethod
    def search(cls, words: Words, page: int = 1) -> list[Candidate]:
        """By name and year only: it can't be asked who made a game."""
        text = words.title or words.text
        if not text or words.maker or words.publisher:
            return []
        hits = cls._get("search", query=text, type="boardgame,boardgameexpansion").findall("item")
        if words.year:
            hits = [i for i in hits if i.find("yearpublished") is not None]
            hits = [i for i in hits if i.find("yearpublished").get("value") == str(words.year)]
        wanted = text.lower()
        # Exact names first, then the shortest, which is rarely an expansion.
        hits.sort(key=lambda i: (cls._name(i).lower() != wanted, len(cls._name(i))))
        ids = list(dict.fromkeys(i.get("id", "") for i in hits))[(page - 1) * FEW : page * FEW]
        if not ids:
            return []
        games = {g.get("id"): cls._game(g) for g in cls._get("thing", id=",".join(ids), stats=1).findall("item")}
        return [games[i] for i in ids if i in games]

    @classmethod
    def by_id(cls, source_id: str, kind: str) -> Candidate | None:
        if not cls.ready():
            raise SourceError(f"{cls.name} needs a token.")
        game = cls._get("thing", id=source_id, stats=1).find("item")
        return cls._game(game) if game is not None else None

    @staticmethod
    def _name(item: ElementTree.Element) -> str:
        names = item.findall("name")
        best = next((n for n in names if n.get("type") == "primary"), names[0] if names else None)
        return best.get("value", "") if best is not None else ""

    @classmethod
    def _game(cls, item: ElementTree.Element) -> Candidate:
        def value(tag: str) -> str:
            node = item.find(tag)
            return node.get("value", "") if node is not None else ""

        def whole(tag: str) -> int | None:
            return int(value(tag)) if value(tag).isdigit() and int(value(tag)) else None

        def links(kind: str, limit: int) -> str:
            return _joined((n.get("value") for n in item.findall("link") if n.get("type") == kind), limit)

        weight = value("statistics/ratings/averageweight")
        return Candidate(
            title=cls._name(item),
            maker=links("boardgamedesigner", 4),
            year=_year(value("yearpublished")),
            data={
                "format": "Expansion" if item.get("type") == "boardgameexpansion" else "Base game",
                "min_players": whole("minplayers"),
                "max_players": whole("maxplayers"),
                "minutes": whole("playingtime"),
                "min_age": whole("minage"),
                "complexity": f"{float(weight):.1f}" if re.fullmatch(r"[1-9][\d.]*", weight) else "",
                "publisher": links("boardgamepublisher", 1),
                "mechanics": _several(
                    n.get("value") for n in item.findall("link") if n.get("type") == "boardgamemechanic"
                ),
                "summary": html.unescape(item.findtext("description") or "").strip(),
            },
            cover_url=item.findtext("image") or "",
            source=cls.key,
            source_id=item.get("id", ""),
            source_url=f"https://boardgamegeek.com/boardgame/{item.get('id', '')}",
        )


class Igdb:
    """Video games. Belongs to Twitch, where whoever wants to use it registers an application."""

    key, name = "igdb", "IGDB"
    FIELDS = (
        "name,summary,url,first_release_date,cover.image_id,game_type.type,platforms.name,release_dates.y,"
        "release_dates.platform.name,genres.name,game_modes.name,collections.name,franchises.name,"
        "involved_companies.developer,involved_companies.publisher,involved_companies.company.name,"
        "age_ratings.organization.name,age_ratings.rating_category.rating,multiplayer_modes.offlinemax,"
        "multiplayer_modes.offlinecoopmax,multiplayer_modes.onlinemax,multiplayer_modes.onlinecoopmax"
    )

    @classmethod
    def ready(cls) -> bool:
        return all(connections.login("igdb"))

    @classmethod
    def _token(cls, client: str, secret: str, new: bool = False) -> str:
        """The pass that the client id and secret are traded for. It lasts about two months."""
        kept = "igdb-token:" + sha256(f"{client}|{secret}".encode()).hexdigest()
        if not new and (token := cache.get(kept)):
            return token
        asked = urlencode({"client_id": client, "client_secret": secret, "grant_type": "client_credentials"})
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
        try:
            answer = _json("Twitch", ask_once("Twitch", "https://id.twitch.tv/oauth2/token", asked.encode(), headers))
        except SourceError as exc:
            if exc.status in (400, 401, 403):
                raise SourceError("Twitch refused the client ID or secret for IGDB. Check both.", exc.status) from exc
            raise
        if not (token := answer.get("access_token")):
            raise SourceError("Twitch sent something that can't be read.")
        cache.set(kept, token, max(60, int(answer.get("expires_in") or 0) - 3600))
        return token

    @classmethod
    def _ask(cls, query: str) -> list[Candidate]:
        client, secret = connections.login("igdb")

        def answer(token: str) -> bytes:
            headers = {"Client-ID": client, "Authorization": f"Bearer {token}", "Accept": "application/json"}
            body = f"fields {cls.FIELDS}; {query}".encode()
            return fetch(cls.name, "https://api.igdb.com/v4/games", headers=headers, pace=1, body=body)

        try:
            found = answer(cls._token(client, secret))
        except SourceError as exc:
            if exc.status != 401:
                raise
            # A token can end early, for one when a new secret is made.
            found = answer(cls._token(client, secret, new=True))
        return [cls._game(game) for game in _json(cls.name, found, list) if game.get("name")]

    @classmethod
    def search(cls, words: Words, page: int = 1) -> list[Candidate]:
        title = " ".join(plain(words.title or words.text))
        having = [
            f'involved_companies.company.name ~ *"{" ".join(plain(name))}"*'
            for name in (words.maker, words.publisher) if plain(name)
        ]  # fmt: skip
        if words.year:
            start, end = (int(datetime(year, 1, 1, tzinfo=UTC).timestamp()) for year in (words.year, words.year + 1))
            having.append(f"first_release_date >= {start} & first_release_date < {end}")
        if not title and not having:
            return []
        found = cls._ask(cls._query(title, having, page))
        if not found and title and not words.title:
            # What was typed may be who made it.
            found = cls._ask(cls._query("", [f'involved_companies.company.name ~ *"{title}"*', *having], page))
        return found

    @staticmethod
    def _query(title: str, having: list[str], page: int) -> str:
        parts = [f'search "{title}"' if title else "sort total_rating_count desc"]
        if having:
            parts.append("where " + " & ".join(having if title else [*having, "total_rating_count != null"]))
        return "; ".join([*parts, f"limit {FEW}", f"offset {(page - 1) * FEW}"]) + ";"

    @classmethod
    def by_id(cls, source_id: str, kind: str) -> Candidate | None:
        if not cls.ready():
            raise SourceError(f"{cls.name} needs a client ID and secret.")
        number, _, platform = source_id.partition("@")
        return _which(next(iter(cls._ask(f"where id = {int(number)};")), None), platform)

    @classmethod
    def _game(cls, game: dict) -> Candidate:
        def names(key: str) -> list[str]:
            return [entry.get("name", "") for entry in game.get(key) or []]

        def companies(role: str, limit: int) -> str:
            made = [c for c in game.get("involved_companies") or [] if c.get(role)]
            return _joined(((c.get("company") or {}).get("name") for c in made), limit)

        released, picture = game.get("first_release_date"), (game.get("cover") or {}).get("image_id")
        release = (game.get("game_type") or {}).get("type", "")
        ages = {}
        for age in game.get("age_ratings") or []:
            board, rating = (
                (age.get("organization") or {}).get("name"),
                (age.get("rating_category") or {}).get("rating"),
            )
            if board in ("ESRB", "PEGI") and rating:
                ages[board] = f"{board} {rating}"
        players = [count for mode in game.get("multiplayer_modes") or [] for key, count in mode.items() if key != "id"]
        images = "https://images.igdb.com/igdb/image/upload"
        found = Candidate(
            title=game["name"],
            maker=companies("developer", 3),
            year=datetime.fromtimestamp(released, UTC).year if released else None,
            series=next(iter(names("collections") or names("franchises")), ""),
            data={
                "release": "" if release == "Main Game" else release,  # only shown among the results
                "publisher": companies("publisher", 2),
                "genre": _several(names("genres")),
                "modes": _several(names("game_modes")),
                "max_players": max(players, default=0) or None,
                "age_rating": ", ".join(ages[board] for board in sorted(ages)),
                "summary": game.get("summary", ""),
            },
            cover_url=f"{images}/t_cover_big_2x/{quote(picture)}.jpg" if picture else "",
            cover_full=f"{images}/t_1080p/{quote(picture)}.jpg" if picture else "",
            source=cls.key,
            source_id=str(game["id"]),
            source_url=game.get("url", ""),
        )
        years = {ours: None for name in names("platforms") if (ours := platforms.ours(name))}
        for release in game.get("release_dates") or []:
            ours, year = platforms.ours((release.get("platform") or {}).get("name", "")), release.get("y")
            if ours and year:
                years[ours] = min(year, years.get(ours) or year)
        return _on_platforms(found, years)


class Wikidata:
    """Films and games without a key. Facts only: the pictures it links are rarely covers."""

    key, name = "wikidata", "Wikidata"
    API = "https://www.wikidata.org/w/api.php"
    GAME_MAKERS = ("P287", "P50", "P170", "P178")  # designed by, author, creator, developer
    KINDS = {
        "screen": ["Q11424", "Q5398426", "Q24869", "Q202866", "Q29168811", "Q1259759"],
        "boardgames": ["Q131436", "Q142714", "Q1191150"],
        # Video games, their expansions, compilations, remakes and remasters.
        "videogames": ["Q7889", "Q209163", "Q16070115", "Q4393107", "Q65963104"],
    }
    # Who a search for a maker looks for: by which statements, and whether only among people.
    MAKERS = {
        "screen": (("P57", "P161"), ["P31=Q5"]),
        "boardgames": (GAME_MAKERS, ["P31=Q5"]),
        "videogames": (("P178",), []),
    }

    @classmethod
    def _get(cls, **params) -> dict:
        return _json(cls.name, fetch(cls.name, cls.API, {"format": "json", **params}))

    @classmethod
    def _find(cls, text: str, *having: str, limit: int = FEW, page: int = 1) -> list[str]:
        """The things described by these words that have one of each group of statements."""
        asked = " ".join([*plain(text), *(f"haswbstatement:{group}" for group in having)])
        hits = cls._get(
            action="query", list="search", srsearch=asked, srlimit=limit, sroffset=(page - 1) * limit, srnamespace=0
        )
        return [hit["title"] for hit in hits.get("query", {}).get("search", [])]

    @classmethod
    def _linked_to(cls, name: str, props: tuple, *having: str) -> str:
        """The statement group for "made by *name*", or nothing when nobody is called that."""
        who = cls._find(name, *having, limit=3)
        return "|".join(f"{prop}={q}" for prop in props for q in who)

    @classmethod
    def search(cls, words: Words, kind: str, page: int = 1) -> list[Candidate]:
        only = "|".join(f"P31={q}" for q in cls.KINDS[kind])
        makers, who = cls.MAKERS[kind]
        having = [only]
        for name, props, people in ((words.maker, makers, who), (words.publisher, ("P123",), [])):
            if name:
                if not (group := cls._linked_to(name, props, *people)):
                    return []
                having.append(group)
        # Descriptions hold the year, as in "1995 film by Michael Mann".
        text = " ".join(str(part) for part in (words.text, words.title, words.year) if part)
        ids = cls._find(text, *having, page=page)
        if not ids and words.text and (group := cls._linked_to(words.text, makers, *who)):
            ids = cls._find("", only, group, page=page)
        return cls._made(ids, kind) if ids else []

    @classmethod
    def by_id(cls, source_id: str, kind: str) -> Candidate | None:
        number, _, platform = source_id.partition("@")
        return _which(next(iter(cls._made([number], kind)), None), platform)

    @classmethod
    def _made(cls, ids: list[str], kind: str) -> list[Candidate]:
        entities = cls._entities(ids, "labels|claims")
        linked = {
            q
            for entity in entities.values()
            for prop in (
                "P57",
                "P161",
                "P136",
                "P272",
                *cls.GAME_MAKERS,
                "P123",
                "P179",
                "P400",
                "P404",
                "P852",
                "P908",
            )
            for q in cls._ids(entity, prop)[: 20 if prop == "P400" else 6]
        }
        names = {}
        for start in range(0, len(linked), 50):
            for q, entity in cls._entities(sorted(linked)[start : start + 50], "labels").items():
                names[q] = cls._label(entity)
        make = {"screen": cls._film, "boardgames": cls._game, "videogames": cls._video_game}[kind]
        return [make(entities[q], names) for q in ids if q in entities and cls._label(entities[q])]

    @classmethod
    def _entities(cls, ids: list[str], props: str) -> dict:
        answer = cls._get(action="wbgetentities", ids="|".join(ids), props=props, languages="en|mul")
        return {q: e for q, e in answer.get("entities", {}).items() if "missing" not in e}

    @staticmethod
    def _label(entity: dict) -> str:
        labels = entity.get("labels", {})
        return (labels.get("en") or labels.get("mul") or {}).get("value", "")

    @staticmethod
    def _claims(entity: dict, prop: str) -> list[dict]:
        """The statements about it, leaving out the ones marked as wrong or unknown."""
        return [
            claim
            for claim in entity.get("claims", {}).get(prop, [])
            if claim.get("rank") != "deprecated" and "datavalue" in claim.get("mainsnak", {})
        ]

    @classmethod
    def _values(cls, entity: dict, prop: str) -> list:
        return [claim["mainsnak"]["datavalue"]["value"] for claim in cls._claims(entity, prop)]

    @classmethod
    def _ids(cls, entity: dict, prop: str) -> list[str]:
        return [v["id"] for v in cls._values(entity, prop) if isinstance(v, dict) and "id" in v]

    @classmethod
    def _amount(cls, entity: dict, prop: str) -> int | None:
        amounts = [v["amount"] for v in cls._values(entity, prop) if isinstance(v, dict) and "amount" in v]
        return round(float(amounts[0])) if amounts else None

    @classmethod
    def _first_year(cls, entity: dict) -> int | None:
        years = [_year(v["time"]) for v in cls._values(entity, "P577") if isinstance(v, dict) and "time" in v]
        return min((y for y in years if y), default=None)

    @classmethod
    def _base(cls, entity: dict, names: dict, maker: str, data: dict) -> Candidate:
        # The first series it is part of, and its number there.
        claim = next(iter(cls._claims(entity, "P179")), {})
        series = claim.get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("id")
        number = next(iter(claim.get("qualifiers", {}).get("P1545", [])), {})
        return Candidate(
            series=names.get(series, ""),
            series_number=str(number.get("datavalue", {}).get("value", "")),
            title=cls._label(entity),
            maker=maker,
            year=cls._first_year(entity),
            data=data,
            source=cls.key,
            source_id=entity["id"],
            source_url=f"https://www.wikidata.org/wiki/{entity['id']}",
        )

    @classmethod
    def _film(cls, entity: dict, names: dict) -> Candidate:
        def named(prop: str, limit: int) -> str:
            return _joined((names.get(q) for q in cls._ids(entity, prop)[:6]), limit)

        data = {
            "runtime": cls._amount(entity, "P2047"),
            "cast": _several(names.get(q) for q in cls._ids(entity, "P161")[:6]),
            "genre": _several(names.get(q) for q in cls._ids(entity, "P136")[:6]),
            "studio": named("P272", 2),
        }
        return cls._base(entity, names, named("P57", 3), data)

    @classmethod
    def _game(cls, entity: dict, names: dict) -> Candidate:
        def named(prop: str, limit: int) -> str:
            return _joined((names.get(q) for q in cls._ids(entity, prop)[:6]), limit)

        data = {
            "min_players": cls._amount(entity, "P1872"),
            "max_players": cls._amount(entity, "P1873"),
            "minutes": cls._amount(entity, "P2047"),
            "min_age": cls._amount(entity, "P2899"),
            "publisher": named("P123", 1),
        }
        maker = next((n for p in cls.GAME_MAKERS if (n := named(p, 4))), "")
        return cls._base(entity, names, maker, data)

    @classmethod
    def _video_game(cls, entity: dict, names: dict) -> Candidate:
        def named(*props: str) -> list[str]:
            return _several(names.get(q) for prop in props for q in cls._ids(entity, prop)[:6])

        data = {
            "publisher": _joined(named("P123"), 2),
            "genre": named("P136"),
            "modes": [re.sub(r" (video game|mode)$", "", mode).capitalize() for mode in named("P404")],
            "max_players": cls._amount(entity, "P1873"),
            "age_rating": _joined([*(f"ESRB {rating}" for rating in named("P852")), *named("P908")]),
        }
        found = cls._base(entity, names, _joined(named("P178"), 3), data)
        years = {ours: None for q in cls._ids(entity, "P400") if (ours := platforms.ours(names.get(q) or ""))}
        for claim in cls._claims(entity, "P577"):
            year = _year(claim["mainsnak"]["datavalue"]["value"].get("time"))
            for on in claim.get("qualifiers", {}).get("P400", []):
                ours = platforms.ours(names.get(on.get("datavalue", {}).get("value", {}).get("id")) or "")
                if year and ours in years:
                    years[ours] = min(year, years[ours] or year)
        return _on_platforms(found, years)


class UpcItemDb:
    """What a shop would call the thing with this barcode. 100 requests a day without an account."""

    key, name = "upcitemdb", "UPCitemdb"

    @classmethod
    def by_identifier(cls, barcode: str) -> list[Candidate]:
        body = fetch(cls.name, "https://api.upcitemdb.com/prod/trial/lookup", {"upc": barcode}, pace=1)
        found = []
        for item in _json(cls.name, body).get("items", [])[:1]:
            pictures = [u for u in item.get("images") or [] if u.startswith("https://")]
            found.append(
                Candidate(
                    title=item.get("title", ""),
                    maker=item.get("brand") or "",
                    identifier=barcode,
                    data={"summary": item.get("description") or ""},
                    cover_url=pictures[0] if pictures else "",
                    source=cls.key,
                    source_id=item.get("ean") or barcode,
                    source_url=f"https://www.upcitemdb.com/upc/{barcode}",
                    exact=True,
                )
            )
        return found


ALL = {s.key: s for s in (OpenLibrary, GoogleBooks, MusicBrainz, Tmdb, BoardGameGeek, Igdb, Wikidata, UpcItemDb)}
