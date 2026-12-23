"""The outside sources. Each turns its own answers into Candidates; __init__ decides which to ask."""

import html
import json
import re
from urllib.parse import quote
from xml.etree import ElementTree

from hoardstuff import siteconfig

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


class OpenLibrary:
    key, name = "openlibrary", "Open Library"

    @classmethod
    def by_identifier(cls, isbn: str) -> list[Candidate]:
        body = fetch(
            cls.name,
            "https://openlibrary.org/api/books",
            {"bibkeys": f"ISBN:{isbn}", "jscmd": "data", "format": "json"},
            pace=1,
        )
        return [cls._edition(book, isbn) for book in _json(cls.name, body).values()]

    @classmethod
    def _edition(cls, book: dict, isbn: str) -> Candidate:
        title = book.get("title", "")
        if book.get("subtitle"):
            title += f": {book['subtitle']}"
        return Candidate(
            title=title,
            maker=_joined(a.get("name") for a in book.get("authors", [])),
            year=_year(book.get("publish_date")),
            identifier=isbn,
            data={
                "publisher": _joined((p.get("name") for p in book.get("publishers", [])), 2),
                "published": book.get("publish_date", ""),
                "pages": book.get("number_of_pages"),
                "subjects": _joined((s.get("name") for s in book.get("subjects", [])), 5),
            },
            cover_url=(book.get("cover") or {}).get("large", ""),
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
    def _ask(cls, query: str, isbn: str = "") -> list[Candidate]:
        params = {"q": query, "maxResults": FEW, "printType": "books"}
        if key := siteconfig.get("google_books_key"):
            params["key"] = key
        body = fetch(cls.name, "https://www.googleapis.com/books/v1/volumes", params)
        return [cls._volume(v, isbn) for v in _json(cls.name, body).get("items", []) if v.get("volumeInfo")]

    @classmethod
    def _volume(cls, volume: dict, isbn: str) -> Candidate:
        info = volume["volumeInfo"]
        codes = {c.get("type"): c.get("identifier", "") for c in info.get("industryIdentifiers", [])}
        title = info.get("title", "")
        if info.get("subtitle"):
            title += f": {info['subtitle']}"
        return Candidate(
            title=title,
            maker=_joined(info.get("authors", [])),
            year=_year(info.get("publishedDate")),
            identifier=isbn or codes.get("ISBN_13", ""),
            data={
                "publisher": info.get("publisher", ""),
                "published": info.get("publishedDate", ""),
                "pages": info.get("pageCount"),
                "language": info.get("language", ""),
                "subjects": _joined(info.get("categories", [])),
                "summary": info.get("description", ""),
            },
            cover_url=info.get("imageLinks", {}).get("thumbnail", "").replace("http://", "https://", 1),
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
        params = {"inc": "artist-credits+labels+recordings", "fmt": "json"}
        body = fetch(cls.name, f"{cls.API}/{quote(found.source_id)}", params, pace=1)
        if release := _json(cls.name, body):
            found.data["tracks"] = cls._tracks(release.get("media") or [])
        return found


class Tmdb:
    key, name = "tmdb", "TMDB"

    @classmethod
    def ready(cls) -> bool:
        return bool(siteconfig.get("tmdb_key"))

    @classmethod
    def _get(cls, path: str, **params) -> dict:
        key = siteconfig.get("tmdb_key")
        # TMDB gives out a short key and a long token; either works here.
        headers = {"Authorization": f"Bearer {key}"} if len(key) > 40 else {}
        if not headers:
            params["api_key"] = key
        return _json(cls.name, fetch(cls.name, f"https://api.themoviedb.org/3/{path}", params, headers))

    @classmethod
    def search(cls, text: str) -> list[Candidate]:
        found = [r for r in cls._get("search/multi", query=text).get("results", []) if r.get("media_type") != "person"]
        return [
            Candidate(
                title=r.get("title") or r.get("name", ""),
                year=_year(r.get("release_date") or r.get("first_air_date")),
                data={"summary": r.get("overview", "")},
                cover_url=f"https://image.tmdb.org/t/p/w500{r['poster_path']}" if r.get("poster_path") else "",
                source=cls.key,
                source_id=f"{r['media_type']}/{r['id']}",
                source_url=f"https://www.themoviedb.org/{r['media_type']}/{r['id']}",
            )
            for r in found[:FEW]
        ]

    @classmethod
    def enrich(cls, found: Candidate) -> Candidate:
        info = cls._get(found.source_id, append_to_response="credits")
        credits = info.get("credits", {})
        directors = [p["name"] for p in credits.get("crew", []) if p.get("job") == "Director"]
        found.maker = _joined(directors or (p.get("name") for p in info.get("created_by", [])))
        found.data |= {
            "runtime": info.get("runtime"),
            "genre": _joined(g.get("name") for g in info.get("genres", [])),
            "cast": _joined(p.get("name") for p in credits.get("cast", [])),
            "studio": _joined((c.get("name") for c in info.get("production_companies", [])), 2),
        }
        return found


class BoardGameGeek:
    key, name = "bgg", "BoardGameGeek"

    @classmethod
    def ready(cls) -> bool:
        return bool(siteconfig.get("bgg_token"))

    @classmethod
    def _get(cls, path: str, **params) -> ElementTree.Element:
        headers = {"Authorization": f"Bearer {siteconfig.get('bgg_token')}"}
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
                "mechanics": links("boardgamemechanic", 6),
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
        if not ids:
            return []
        entities = cls._entities(ids, "labels|claims")
        linked = {
            q
            for entity in entities.values()
            for prop in ("P57", "P161", "P136", "P272", *cls.GAME_MAKERS, "P123")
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
    def _values(entity: dict, prop: str) -> list:
        """A statement's values, leaving out the ones marked as wrong or unknown."""
        return [
            claim["mainsnak"]["datavalue"]["value"]
            for claim in entity.get("claims", {}).get(prop, [])
            if claim.get("rank") != "deprecated" and "datavalue" in claim.get("mainsnak", {})
        ]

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
    def _base(cls, entity: dict, maker: str, data: dict) -> Candidate:
        return Candidate(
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
            "cast": named("P161", 6),
            "genre": named("P136", 3),
            "studio": named("P272", 2),
        }
        return cls._base(entity, named("P57", 3), data)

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
        return cls._base(entity, maker, data)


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
