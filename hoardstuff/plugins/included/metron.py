"""Metron, a comic database that volunteers keep. Its facts are CC BY-SA 4.0, also for commercial use, as long as
Metron is credited. Its covers belong to their publishers.

https://metron-project.github.io/blog/commercial-api-use says that everyone needs an account of their own there, so
HoardStuff comes without a key."""

from urllib.parse import quote

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.plugins import (
    PAGE,
    Account,
    Candidate,
    LookupKey,
    Plugin,
    Read,
    Record,
    SourceError,
    Status,
    Words,
    ask,
    comic_format,
    comic_title,
    comics_in,
    day,
    fetch,
    filled,
    identifier,
    is_isbn,
    joined,
    language,
    rating,
    read_json,
    series_name,
    several,
    year,
)  # fmt: skip

API = "https://metron.cloud/api"
TOKENS = "https://raetha.github.io/hoardstuff/guide/keys.html#metron"
MOST_CLOSER = 3  # with one barcode, that are looked at closer
WRITERS = {"writer", "script", "story", "plot"}
ARTISTS = {"artist", "penciller", "illustrator", "breakdowns"}
ONCE = {"graphic novel", "one-shot"}  # the only one of its series, so its number says nothing


class Metron(Plugin):
    key, name, kinds = "metron", "Metron", ("comics",)
    about = gettext_lazy("Comics, with every cover and the full barcode.")
    rank = 10
    lookup_key = LookupKey(
        gettext_lazy(
            "Covers, writers, artists and variants for comics. Free: make an account, then an API token on its page."
        ),
        TOKENS,
    )

    @classmethod
    def _ask(cls, what: str, **params) -> dict:
        headers = {"Authorization": f"Bearer {cls.lookup_login()[1]}", "Accept": "application/json"}
        return read_json(cls.name, fetch(cls.name, f"{API}/{what}/", params, headers, pace=1))

    @classmethod
    def _issues(cls, **asked) -> list[dict]:
        return cls._ask("issue", **filled(**asked)).get("results") or []

    @classmethod
    def by_identifier(cls, code: str, kind: str) -> list[Candidate]:
        if is_isbn(code):
            return []  # it has them, but can't be asked for one
        if found := cls._issues(upc=code)[:MOST_CLOSER]:
            closer = [cls._ask(f"issue/{int(issue['id'])}") for issue in found]
            return [cls._closer(issue, code, exact=True) for issue in closer if issue]
        # Without the five small digits a barcode only says which series it is.
        return [cls._found(issue) for issue in cls._issues(upc_starts_with=code)[:PAGE]] if len(code) == 12 else []

    @classmethod
    def search(cls, words: Words, kind: str = "", page: int = 1) -> list[Candidate]:
        narrow = {"publisher_name": words.publisher, "cover_year": words.year}
        meant = comics_in(words.as_comic)
        # Its pages have 100, so one of them holds ten of ours.
        theirs, start = divmod((page - 1) * PAGE, 100)
        for one in meant:
            asked = {"series_name": one.name, "number": one.number, "series_year_began": one.began}
            if found := cls._issues(**asked, **narrow, page=theirs + 1 if theirs else None):
                # A series with just this name before those that only have the words in it.
                found.sort(key=lambda issue: _plain(issue["series"]["name"]) != _plain(one.name))
                return [cls._found(issue) for issue in found[start : start + PAGE]]
        return []

    @classmethod
    def by_id(cls, source_id: str, kind: str) -> Candidate | None:
        """An issue, or one of its covers: 123@75960608377000321."""
        if not cls.ready():
            raise SourceError(_("Metron needs a token."))
        number, _mark, cover = source_id.partition("@")
        issue = cls._ask(f"issue/{int(number)}")
        found = cls._closer(issue, cover) if issue else None
        return found if found and found.source_id == source_id else None

    @classmethod
    def enrich(cls, found: Candidate) -> Candidate:
        """A list has little more than the number and the cover."""
        if "covers" not in found.data:
            return found
        number = found.source_id.partition("@")[0]
        issue = cls._ask(f"issue/{int(number)}")
        return cls._closer(issue, "") if issue else found

    @classmethod
    def has_editions(cls, found: Candidate) -> bool:
        return "covers" in found.data

    @classmethod
    def editions(cls, work: Candidate) -> tuple[list[Candidate], int]:
        """Its covers."""
        issue = cls._ask(f"issue/{int(work.source_id.partition('@')[0])}")
        if not issue:
            return [], 0
        found = [cls._closer(issue, "")]
        found += [cls._closer(issue, _cover_key(cover)) for cover in issue.get("variants") or [] if _cover_key(cover)]
        return found, len(found)

    @classmethod
    def _found(cls, issue: dict) -> Candidate:
        series = issue["series"]
        return Candidate(
            title=comic_title(series["name"], issue["number"]),
            year=year(issue.get("cover_date")),
            series=series_name(series["name"], series.get("year_began")),
            series_number=issue["number"],
            data={"covers": True, "published": issue.get("cover_date") or ""},  # covers: more to choose from
            cover_url=issue.get("image") or "",
            source=cls.key,
            source_id=str(issue["id"]),
            source_url=f"https://metron.cloud/issue/{int(issue['id'])}/",
        )

    @classmethod
    def _closer(cls, issue: dict, cover: str, exact: bool = False) -> Candidate:
        """An issue with one of its covers: the main one, or the variant with *cover* for its barcode or name."""

        def names(key: str) -> list[str]:
            return [entry.get("name", "") for entry in issue.get(key) or []]

        def by(roles: set[str]) -> list[str]:
            return [
                credit["creator"] for credit in issue.get("credits") or []
                if roles & {role.get("name", "").lower() for role in credit.get("role") or []}
            ]  # fmt: skip

        series, number = issue["series"], issue["number"]
        kind = (series.get("series_type") or {}).get("name", "")
        form = comic_format(kind) or "Single issue"
        shown = "" if kind.lower() in ONCE and number == "1" else number
        variant = next((one for one in issue.get("variants") or [] if cover and _cover_key(one) == cover), None)
        numbers = [variant.get("upc")] if variant else [issue.get("upc"), issue.get("isbn")]
        age = (issue.get("rating") or {}).get("name", "")
        return Candidate(
            title=comic_title(series["name"], shown, form, issue.get("title") or ""),
            maker=joined(by(WRITERS), 3),
            year=year(issue.get("cover_date")),
            identifier=next((code for text in numbers if (code := identifier(text or ""))), ""),
            series=series_name(series["name"], series.get("year_began")),
            series_number=number,
            data={
                "format": form,
                "edition": (variant.get("name") or "Variant cover") if variant else "",
                "artists": several(by(ARTISTS)),
                "publisher": (issue.get("publisher") or {}).get("name", ""),
                "published": issue.get("cover_date") or "",
                "pages": issue.get("page"),
                "arcs": several(names("arcs")),
                "characters": several(names("characters"), 20),
                "genre": several(entry.get("name") for entry in series.get("genres") or []),
                "age_rating": "" if age == "Unknown" else age,
                "language": language(series.get("language") or ""),
                "summary": issue.get("desc") or "",
            },
            cover_url=(variant or {}).get("image") or issue.get("image") or "",
            source=cls.key,
            source_id=f"{issue['id']}@{cover}" if variant else str(issue["id"]),
            source_url=issue.get("resource_url") or f"https://metron.cloud/issue/{int(issue['id'])}/",
            exact=exact,
        )


def _cover_key(variant: dict) -> str:
    return (variant.get("upc") or variant.get("sku") or variant.get("name") or "")[:40]


def _plain(name: str) -> str:
    name = name.lower().removeprefix("the ")
    return "".join(letter for letter in name if letter.isalnum())


class MetronCollection(Plugin):
    """Someone's collection there. It has room for what they have and when they read it, not for reading halfway.

    Metron can't be told to forget a read or change how many copies there are, so neither is tried."""

    key, name, kinds = "metron-collection", gettext_lazy("Metron collection"), ("comics",)
    about = gettext_lazy("Keeps your comics, the days you read them and your ratings the same here and there.")
    key_help = gettext_lazy(
        "An API token, which you make on your account page at Metron. It has no other way to sign in yet."
    )
    key_link = TOKENS
    reads = gettext_lazy("The comics in your collection, the days you read them, and your ratings and their grade.")
    changes = gettext_lazy(
        "Adds the comics you have here to your collection, with the days you read them and your rating. Takes nothing "
        "away."
    )
    sends = "both"
    whole_stars = True
    says_all = False

    def check(self, account):
        found = self._ask(account, "collection").get("results") or []
        return found[0]["user"]["username"] if found else "your account"

    def pull(self, account):
        page = 1
        while True:
            answer = self._ask(account, "collection", params={"page": page})
            yield from (record_of(one) for one in answer.get("results") or [])
            if not answer.get("next"):
                return
            page += 1

    def push(self, account, record):
        issue = record.source_id or record.ids.get("metron") or self._find(account, record)
        if not issue:
            return ""
        there = self._ask(account, "collection/add", json=filled(
            issue_id=int(issue),
            quantity=max(1, record.copies),
            book_format="DIGITAL" if record.data.get("format") == "Digital" else "PRINT",
        ))  # fmt: skip
        known = {read["read_date"][:10] for read in there.get("read_dates") or []}
        for read in record.reads:
            # Without a day it would write down today.
            if read.finished and read.finished.isoformat() not in known:
                sent = {"issue_id": int(issue), "date_read": f"{read.finished.isoformat()}T12:00:00Z"}
                self._ask(account, "collection/scrobble", json=sent)
        stars = min(5, max(1, round(record.rating))) if record.rating else None
        if stars and stars != there.get("rating"):
            self._ask(account, f"collection/{int(there['id'])}", json={"rating": stars}, method="PATCH")
        return str(issue)

    def _find(self, account, record) -> str:
        """The issue's number at Metron, only when there is no doubt which it is."""
        code = identifier(record.identifier) or ""
        if code and not is_isbn(code):
            found = self._ask(account, "issue", params={"upc": code}).get("results") or []
            if len(found) == 1:
                return str(found[0]["id"])
        for one in comics_in(record.series)[-1:]:
            if one.began and record.series_number:
                asked = {"series_name": one.name, "series_year_began": one.began, "number": record.series_number}
                found = self._ask(account, "issue", params=asked).get("results") or []
                found = [issue for issue in found if _plain(issue["series"]["name"]) == _plain(one.name)]
                if len(found) == 1:
                    return str(found[0]["id"])
        return ""

    def _ask(self, account: Account, what: str, **more) -> dict:
        headers = {"Authorization": f"Bearer {account.secret.strip().removeprefix('Bearer ').strip()}"}
        return ask("Metron", f"{API}/{quote(what)}/", headers=headers, statuses=(200, 201), **more) or {}


def record_of(there: dict) -> Record:
    issue, reads = there["issue"], there.get("read_dates") or []
    series = issue["series"]
    return Record(
        title=comic_title(series["name"], issue["number"]),
        year=year(issue.get("cover_date")),
        series=series_name(series["name"], series.get("year_began")),
        series_number=issue["number"],
        data=filled(
            format="Digital" if there.get("book_format") == "Digital" else "",
            published=issue.get("cover_date"),
            grade=str(there.get("grade") or ""),
            graded_by=(there.get("grading_company") or "").partition(" (")[0],
        ),
        owned=True,
        copies=there.get("quantity") or 1,
        acquired_on=day(there.get("purchase_date") or ""),
        status=Status.READ if there.get("is_read") else None,
        reads=sorted((Read(finished=day(read["read_date"])) for read in reads), key=lambda read: read.finished),
        read_count=there.get("read_count") or 0,
        rating=rating(str(there.get("rating") or 0)),
        ids={"metron": str(issue["id"])},
        source_id=str(issue["id"]),
    )
