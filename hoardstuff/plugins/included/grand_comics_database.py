"""The Grand Comics Database. Its facts are CC BY-SA 4.0. Its covers aren't, and their addresses only work for a
while, so they are left out."""

import re

from django.utils.translation import gettext_lazy as _

from hoardstuff.plugins import (
    PAGE,
    Candidate,
    Plugin,
    Words,
    comic_format,
    comic_title,
    comics_in,
    fetch,
    filled,
    identifier,
    is_isbn,
    joined,
    language,
    read_json,
    series_name,
    several,
    year,
)  # fmt: skip

API = "https://www.comics.org/api/v2"
SERIES = 3  # of one name, that are looked in for a number: it allows 30 requests an hour


class GrandComicsDatabase(Plugin):
    key, name, kinds = "gcd", "Grand Comics Database", ("comics",)
    about = _("Comics from everywhere and every time, without covers.")
    rank = 20

    @classmethod
    def _ask(cls, what: str, **params) -> dict:
        headers = {"Accept": "application/json"}
        return read_json(cls.name, fetch(cls.name, f"{API}/{what}/", params, headers, pace=1))

    @classmethod
    def by_identifier(cls, code: str, kind: str) -> list[Candidate]:
        # It writes an ISBN with its dashes, and can only be asked for exactly that.
        if is_isbn(code) or len(code) < 14:
            return []
        found = cls._ask("issues", barcode=code, page_size=PAGE).get("results") or []
        return [cls._found(issue, {}, exact=True) for issue in found]

    @classmethod
    def search(cls, words: Words, kind: str = "", page: int = 1) -> list[Candidate]:
        for one in comics_in(words.as_comic):
            asked = filled(search=one.name, year_began=one.began, page_size=50)
            known = cls._ask("series", **asked).get("results") or []
            if words.publisher:
                known = [series for series in known if words.publisher.lower() in series["publisher"]["name"].lower()]
            if words.year:
                known = [
                    series for series in known
                    if (series.get("year_began") or 0) <= words.year <= (series.get("year_ended") or 9999)
                ]  # fmt: skip
            # Just this name first, and the long series before the reprints in other countries.
            known.sort(key=lambda series: (_plain(series["name"]) != _plain(one.name), -(series["issue_count"] or 0)))
            found = []
            for series in known[:SERIES] if one.number else known[:1]:
                asked = filled(series=series["id"], number=one.number, page_size=PAGE, page=page if page > 1 else None)
                issues = cls._ask("issues", variant_of="false", **asked).get("results") or []
                found += [cls._found(issue, series) for issue in issues]
            if words.year and one.number:
                found = [issue for issue in found if issue.year == words.year]
            if found:
                return found[:PAGE]
        return []

    @classmethod
    def by_id(cls, source_id: str, kind: str) -> Candidate | None:
        issue = cls._ask(f"issues/{int(source_id)}")
        return cls._closer(issue) if issue else None

    @classmethod
    def enrich(cls, found: Candidate) -> Candidate:
        if found.maker or found.data.get("artists"):
            return found
        issue = cls._ask(f"issues/{int(found.source_id)}")
        return cls._closer(issue) if issue else found

    @classmethod
    def has_editions(cls, found: Candidate) -> bool:
        return bool(found.data.get("in_series"))

    @classmethod
    def editions(cls, work: Candidate) -> tuple[list[Candidate], int]:
        """The issue and its variants, which are issues of their own here with the same number."""
        answer = cls._ask("issues", series=work.data["in_series"], number=work.series_number, page_size=100)
        mine = {int(work.source_id)}
        issues = [one for one in answer.get("results") or [] if mine & {one["id"], one.get("variant_of")}]
        found = [cls._found(issue, {}) for issue in issues]
        for one in found:
            one.series = work.series
        return found, len(found)

    @classmethod
    def _closer(cls, issue: dict) -> Candidate:
        """With its series, for the year that started, and the stories, for who made them."""
        found = cls._found(issue, cls._ask(f"series/{int(issue['series']['id'])}"))
        stories = [story for story in issue.get("stories") or [] if story["type"]["name"].lower() == "comic story"]
        longest = max(stories, key=lambda story: float(story.get("page_count") or 0), default={})

        def by(role: str) -> list[str]:
            # The main story's first, without remarks such as "(credited)".
            names = [name for story in [longest, *stories] for name in story.get(role) or []]
            return [name for text in names if (name := re.sub(r"\s*[(\[].*?[)\]]|\?", "", text).strip()) != "None"]

        found.maker = joined(by("script"), 3)
        genres = [part.strip() for story in stories for part in (story.get("genre") or "").split(";")]
        found.data |= {
            "artists": several(by("pencils")),
            "genre": several(genre[:1].upper() + genre[1:] for genre in genres),
            "summary": longest.get("synopsis") or "",
        }
        found.data.pop("in_series", None)
        return found

    @classmethod
    def _found(cls, issue: dict, series: dict, exact: bool = False) -> Candidate:
        name, number = issue["series"]["name"], issue.get("number") or ""
        number = "" if number.startswith("[") else number  # "[nn]" is for one without a number
        form = comic_format(f"{series.get('publishing_format', '')}") if series else ""
        if any(word in (series.get("binding") or "").lower() for word in ("hard", "trade", "perfect")):
            form = comic_format(series["binding"]) or "Paperback"
        numbers = [part for text in (issue.get("barcode"), issue.get("isbn")) for part in re.split("[;,]", text or "")]
        publisher = (series.get("publisher") or issue.get("indicia_publisher") or {}).get("name", "")
        return Candidate(
            title=comic_title(name, number, form, issue.get("title") or ""),
            year=year(issue.get("key_date")) or year(issue.get("publication_date")),
            identifier=next((code for text in numbers if (code := identifier(text))), ""),
            series=series_name(name, series.get("year_began")),
            series_number=number,
            data={
                "format": form or ("Single issue" if series else ""),
                "edition": issue.get("variant_name") or "",
                "publisher": publisher,
                "published": issue.get("publication_date") or "",
                "pages": round(float(issue.get("page_count") or 0)) or None,
                "age_rating": issue.get("rating") or "",
                "language": language(series.get("language") or ""),
                "in_series": issue["series"]["id"] if series and not issue.get("variant_of") else "",
            },
            source=cls.key,
            source_id=str(issue["id"]),
            source_url=f"https://www.comics.org/issue/{int(issue['id'])}/",
            exact=exact,
        )


def _plain(name: str) -> str:
    return "".join(letter for letter in name.lower().removeprefix("the ") if letter.isalnum())
