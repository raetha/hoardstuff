"""The outside sources. Each turns its own answers into Candidates; __init__ decides which to ask."""

import html
import json
import re
from urllib.parse import quote
from xml.etree import ElementTree

from hoardstuff import connections

from .candidate import Candidate
from .http import SourceError, fetch

FEW = 8


def _json(name: str, body: bytes) -> dict:
    if not body:
        return {}
    try:
        answer = json.loads(body)
    except ValueError as exc:
        raise SourceError(f"{name} sent something that can't be read.") from exc
    return answer if isinstance(answer, dict) else {}


def _year(value) -> int | None:
    found = re.search(r"\b(1[4-9]\d\d|20\d\d)\b", str(value or ""))
    return int(found[1]) if found else None


def _joined(values, limit: int = 6) -> str:
    return ", ".join(list(dict.fromkeys(str(v) for v in values if v))[:limit])


def _several(values, limit: int = 8) -> list[str]:
    return list(dict.fromkeys(str(v).strip() for v in values if v))[:limit]


# What sources call languages: ISO 639-1, and the older codes libraries use.
LANGUAGES = {
    "en": "English", "eng": "English", "de": "German", "ger": "German", "fr": "French", "fre": "French",
    "es": "Spanish", "spa": "Spanish", "it": "Italian", "ita": "Italian", "nl": "Dutch", "dut": "Dutch",
    "pt": "Portuguese", "por": "Portuguese", "sv": "Swedish", "swe": "Swedish", "da": "Danish", "dan": "Danish",
    "no": "Norwegian", "nor": "Norwegian", "fi": "Finnish", "fin": "Finnish", "pl": "Polish", "pol": "Polish",
    "ru": "Russian", "rus": "Russian", "ja": "Japanese", "jpn": "Japanese", "zh": "Chinese", "chi": "Chinese",
    "ko": "Korean", "kor": "Korean", "la": "Latin", "lat": "Latin",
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
            found = cls.search(f"key:/works/{source_id}")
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
        languages = [entry.get("key", "").rsplit("/", 1)[-1] for entry in book.get("languages") or []]
        found.data |= {
            "edition": book.get("edition_name") or "",
            "format": _binding(book.get("physical_format") or ""),
            "language": _joined(LANGUAGES.get(code, code) for code in languages),
        }
        work = next((w.get("key", "") for w in book.get("works") or []), "")
        if re.fullmatch(r"/works/OL\d+W", work):
            about = _json(cls.name, fetch(cls.name, f"https://openlibrary.org{work}.json", pace=1)).get("description")
            found.data["summary"] = about.get("value", "") if isinstance(about, dict) else about or ""
        return found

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

    @classmethod
    def search(cls, text: str) -> list[Candidate]:
        fields = "key,title,author_name,first_publish_year,cover_i,number_of_pages_median,publisher"
        body = fetch(
            cls.name, "https://openlibrary.org/search.json", {"q": text, "limit": FEW, "fields": fields}, pace=1
        )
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


class GoogleBooks:
    key, name = "googlebooks", "Google Books"

    @classmethod
    def by_identifier(cls, isbn: str) -> list[Candidate]:
        return cls._ask(f"isbn:{isbn}", isbn)[:1]

    @classmethod
    def search(cls, text: str) -> list[Candidate]:
        return cls._ask(text)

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
    def _ask(cls, query: str, isbn: str = "") -> list[Candidate]:
        found = cls._get(q=query, maxResults=FEW, printType="books").get("items", [])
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
    def search(cls, text: str) -> list[Candidate]:
        # Lucene's own characters would change what is searched for.
        return cls._ask(re.sub(r'([+\-&|!(){}\[\]^"~*?:\\/])', r"\\\1", text))

    @classmethod
    def _ask(cls, query: str, barcode: str = "") -> list[Candidate]:
        body = fetch(cls.name, cls.API, {"query": query, "limit": FEW, "fmt": "json"}, pace=1)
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
    def search(cls, text: str) -> list[Candidate]:
        found = [r for r in cls._get("search/multi", query=text).get("results", []) if r.get("media_type") != "person"]
        return [cls._title(r, f"{r['media_type']}/{r['id']}") for r in found[:FEW]]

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
    def search(cls, text: str) -> list[Candidate]:
        hits = cls._get("search", query=text, type="boardgame,boardgameexpansion").findall("item")
        wanted = text.lower()
        # Exact names first, then the shortest, which is rarely an expansion.
        hits.sort(key=lambda i: (cls._name(i).lower() != wanted, len(cls._name(i))))
        ids = list(dict.fromkeys(i.get("id", "") for i in hits))[:FEW]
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


class Wikidata:
    """Films and board games without a key. Facts only: the pictures it links are rarely covers."""

    key, name = "wikidata", "Wikidata"
    API = "https://www.wikidata.org/w/api.php"
    GAME_MAKERS = ("P287", "P50", "P170", "P178")  # designed by, author, creator, developer
    KINDS = {
        "screen": ["Q11424", "Q5398426", "Q24869", "Q202866", "Q29168811", "Q1259759"],
        "boardgames": ["Q131436", "Q142714", "Q1191150"],
    }

    @classmethod
    def _get(cls, **params) -> dict:
        return _json(cls.name, fetch(cls.name, cls.API, {"format": "json", **params}))

    @classmethod
    def search(cls, text: str, kind: str) -> list[Candidate]:
        only = "|".join(f"P31={q}" for q in cls.KINDS[kind])
        words = re.sub(r"[^\w\s'&.,-]", " ", text)
        hits = cls._get(
            action="query", list="search", srsearch=f"{words} haswbstatement:{only}", srlimit=FEW, srnamespace=0
        )
        ids = [hit["title"] for hit in hits.get("query", {}).get("search", [])]
        return cls._made(ids, kind) if ids else []

    @classmethod
    def by_id(cls, source_id: str, kind: str) -> Candidate | None:
        return next(iter(cls._made([source_id], kind)), None)

    @classmethod
    def _made(cls, ids: list[str], kind: str) -> list[Candidate]:
        entities = cls._entities(ids, "labels|claims")
        linked = {
            q
            for entity in entities.values()
            for prop in ("P57", "P161", "P136", "P272", *cls.GAME_MAKERS, "P123", "P179")
            for q in cls._ids(entity, prop)[:6]
        }
        names = {}
        for start in range(0, len(linked), 50):
            for q, entity in cls._entities(sorted(linked)[start : start + 50], "labels").items():
                names[q] = cls._label(entity)
        make = cls._film if kind == "screen" else cls._game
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


ALL = {s.key: s for s in (OpenLibrary, GoogleBooks, MusicBrainz, Tmdb, BoardGameGeek, Wikidata, UpcItemDb)}
