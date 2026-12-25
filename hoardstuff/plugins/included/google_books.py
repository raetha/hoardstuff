import html
import re
from urllib.parse import quote

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.plugins import (
    PAGE,
    Candidate,
    LookupKey,
    Plugin,
    SourceError,
    Words,
    fetch,
    is_isbn,
    joined,
    language,
    read_json,
    several,
    terms,
    year,
)


class GoogleBooks(Plugin):
    key, name, kinds = "googlebooks", "Google Books", ("books",)
    about = gettext_lazy("Books by ISBN and title, when Open Library doesn't know them.")
    rank = 20
    lookup_key = LookupKey(
        gettext_lazy("A second place to look for books."),
        "https://raetha.github.io/hoardstuff/guide/keys.html#google-books",
        needed=False,
    )

    @classmethod
    def by_identifier(cls, isbn: str, kind: str = "books") -> list[Candidate]:
        return cls._ask(f"isbn:{isbn}", isbn)[:1] if is_isbn(isbn) else []

    @classmethod
    def search(cls, words: Words, kind: str = "", page: int = 1) -> list[Candidate]:
        asked = {"intitle": words.title, "inauthor": words.maker, "inpublisher": words.publisher}
        parts = [f'{field}:"{" ".join(terms(text))}"' for field, text in asked.items() if terms(text)]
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
        if key := cls.lookup_login()[1]:
            params["key"] = key
        try:
            return read_json(cls.name, fetch(cls.name, f"https://www.googleapis.com/books/v1/volumes{path}", params))
        except SourceError as exc:
            if exc.status == 400 and key:  # which is how it answers a key it doesn't know
                raise SourceError(_("Google Books refused the request. Check its key."), exc.status) from exc
            raise

    @classmethod
    def _ask(cls, query: str, isbn: str = "", page: int = 1) -> list[Candidate]:
        found = cls._get(q=query, maxResults=PAGE, startIndex=(page - 1) * PAGE, printType="books").get("items", [])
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
        summary = re.sub(r"<(br|/p)\b[^<>]*>", "\n", info.get("description", ""))
        return Candidate(
            title=title,
            maker=joined(info.get("authors", [])),
            year=year(info.get("publishedDate")),
            identifier=isbn or codes.get("ISBN_13", ""),
            data={
                "publisher": info.get("publisher", ""),
                "published": info.get("publishedDate", ""),
                "pages": info.get("pageCount"),
                "language": language(info.get("language", "")),
                "subjects": several(info.get("categories", [])),
                "summary": html.unescape(re.sub(r"<[^<>]+>", "", summary)).strip(),
            },
            cover_url=pictures.get("thumbnail", ""),
            cover_full=next((pictures[s] for s in ("extraLarge", "large", "medium", "small") if s in pictures), ""),
            source=cls.key,
            source_id=volume.get("id", ""),
            source_url=f"https://books.google.com/books?id={quote(volume.get('id', ''))}",
            exact=bool(isbn),
        )
