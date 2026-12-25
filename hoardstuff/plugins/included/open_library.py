import re
from urllib.parse import quote

from django.utils.translation import gettext_lazy as _

from hoardstuff.plugins import (
    PAGE,
    Candidate,
    Plugin,
    Words,
    book_format,
    fetch,
    identifier,
    is_isbn,
    joined,
    language,
    read_json,
    several,
    terms,
    year,
)

MANY_EDITIONS = 500


def _series(text: str) -> tuple[str, str]:
    """The name and number in a series statement, such as "Discworld ; 8" or "Discworld (Book 8)"."""
    text = " ".join(text[:300].split())  # which also keeps the pattern quick
    number = r"(?:\s*[,;:(#\-–]+\s*|\s+(?=(?:no|nr|bk|book|vol|volume|pt|part)\b))"
    number += r"(?:(?:no|nr|bk|book|vol|volume|pt|part)\b\.?)?\s*#?\s*(\d+(?:\.\d+)?)\s*\)?$"
    found = re.fullmatch(rf"(.*?){number}", text, re.IGNORECASE)
    return (found[1].strip(" ,;:(-–"), found[2]) if found else (text, "")


class OpenLibrary(Plugin):
    key, name, kinds = "openlibrary", "Open Library", ("books", "comics")
    about = _("Books by ISBN and title, with every edition.")
    rank = 10

    @classmethod
    def by_identifier(cls, isbn: str, kind: str = "books") -> list[Candidate]:
        if not is_isbn(isbn):
            return []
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
        return list(read_json(cls.name, fetch(cls.name, "https://openlibrary.org/api/books", params, pace=1)).values())

    @classmethod
    def enrich(cls, found: Candidate) -> Candidate:
        """Adds what only an edition's own record has, and the summary, which belongs to the work."""
        if not found.source_id.endswith("M"):
            return found
        address = f"https://openlibrary.org/books/{quote(found.source_id)}.json"
        book = read_json(cls.name, fetch(cls.name, address, pace=1))
        found.series, found.series_number = _series(next(iter(book.get("series") or []), ""))
        found.data |= cls._copy(book)
        found.amazon = cls._at_amazon(book) or found.amazon
        work = next((w.get("key", "") for w in book.get("works") or []), "")
        if re.fullmatch(r"/works/OL\d+W", work):
            about = read_json(cls.name, fetch(cls.name, f"https://openlibrary.org{work}.json", pace=1)).get(
                "description"
            )
            found.data["summary"] = about.get("value", "") if isinstance(about, dict) else about or ""
        return found

    @staticmethod
    def _at_amazon(book: dict) -> str:
        return next(iter((book.get("identifiers") or {}).get("amazon") or []), "")

    @staticmethod
    def _copy(book: dict) -> dict:
        """What an edition's own record says about how it was made."""
        languages = [(entry.get("key") or "").rsplit("/", 1)[-1] for entry in book.get("languages") or []]
        return {
            "edition": book.get("edition_name") or "",
            "format": book_format(book.get("physical_format") or ""),
            "language": joined(language(code) for code in languages),
        }

    @classmethod
    def _edition(cls, book: dict, isbn: str) -> Candidate:
        title = book.get("title", "")
        if book.get("subtitle"):
            title += f": {book['subtitle']}"
        cover = (book.get("cover") or {}).get("large", "")
        return Candidate(
            title=title,
            maker=joined(a.get("name") for a in book.get("authors", [])),
            year=year(book.get("publish_date")),
            identifier=isbn,
            data={
                "publisher": joined((p.get("name") for p in book.get("publishers", [])), 2),
                "published": book.get("publish_date", ""),
                "pages": book.get("number_of_pages"),
                "subjects": several(s.get("name") for s in book.get("subjects", [])),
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
        parts = [f"{field}:({' '.join(terms(text))})" for field, text in asked.items() if terms(text)]
        if words.year:
            parts.append(f"publish_year:{words.year}")
        return " ".join([words.text, *parts]).strip()

    @classmethod
    def search(cls, words: Words, kind: str = "", page: int = 1) -> list[Candidate]:
        fields = "key,title,author_name,first_publish_year,cover_i,number_of_pages_median,publisher"
        if kind == "comics":
            return []  # it only has those with an ISBN, among a great many books
        params = {"q": cls._query(words), "limit": PAGE, "page": page, "fields": fields}
        body = fetch(cls.name, "https://openlibrary.org/search.json", params, pace=1)
        return [
            Candidate(
                title=book["title"],
                maker=joined(book.get("author_name", []), 3),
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
            for book in read_json(cls.name, body).get("docs", [])
            if book.get("title")
        ]

    @classmethod
    def has_editions(cls, found: Candidate) -> bool:
        """Its search finds works. Those with an ISBN are editions already."""
        return found.source_id.endswith("W")

    @classmethod
    def editions(cls, work: Candidate) -> tuple[list[Candidate], int]:
        """The editions of a book that search() found, and how many there are in all."""
        body = fetch(
            cls.name,
            f"https://openlibrary.org/works/{quote(work.source_id)}/editions.json",
            {"limit": MANY_EDITIONS},
            pace=1,
        )
        answer = read_json(cls.name, body)
        found = [cls._one_of(work, book) for book in answer.get("entries", []) if book.get("key")]
        return found, answer.get("size") or len(found)

    @classmethod
    def _one_of(cls, work: Candidate, book: dict) -> Candidate:
        title = book.get("title") or work.title
        if book.get("subtitle"):
            title += f": {book['subtitle']}"
        isbns = [identifier(str(code)) for code in (*book.get("isbn_13", []), *book.get("isbn_10", []))]
        # A cover number can be -1 or empty, for one that was taken away.
        covers = [number for number in book.get("covers") or [] if isinstance(number, int) and number > 0]
        series, number = _series(next(iter(book.get("series") or []), ""))
        return Candidate(
            title=title,
            maker=work.maker,
            year=year(book.get("publish_date")),
            identifier=next((isbn for isbn in isbns if isbn), ""),
            amazon=cls._at_amazon(book),
            data={
                **cls._copy(book),
                "publisher": joined(book.get("publishers", []), 2),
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
