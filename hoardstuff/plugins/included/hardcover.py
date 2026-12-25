from datetime import date
from decimal import Decimal

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.plugins import (
    Account,
    DeviceSignIn,
    Member,
    Plugin,
    Read,
    Record,
    ServiceError,
    SignInNeeded,
    Status,
    WholeSeries,
    ask,
    book_format,
    day,
    filled,
    identifier,
    plain,
    plain_name,
    rating,
)  # fmt: skip

ADDRESS = "https://api.hardcover.app/v1/graphql"
CLIENT_ID = "2af38ff3-b116-41a9-af28-a291e91785ec"  # HoardStuff at Hardcover, a public app, so not a secret
SIGNIN = DeviceSignIn(
    CLIENT_ID,
    start="https://api.hardcover.app/oauth2/device",
    token="https://api.hardcover.app/oauth2/token",
    scope="read:me:content read:library read:catalog write:library",
)
PAGE = 100
STATUSES = {1: Status.WANTED, 2: Status.READING, 3: Status.READ, 4: Status.READING, 5: Status.STOPPED}
NUMBERS = {Status.WANTED: 1, Status.READING: 2, Status.READ: 3, Status.STOPPED: 5}
GROUPS = {1: "Want to read", 2: "Currently reading", 3: "Read", 4: "Paused", 5: "Did not finish"}

READS = "user_book_reads(order_by: {id: asc}) { id started_at finished_at progress_pages progress_seconds }"
LIBRARY = f"""query Library($user: Int!, $from: Int!, $limit: Int!) {{
  user_books(where: {{user_id: {{_eq: $user}}}}, order_by: {{id: asc}}, limit: $limit, offset: $from) {{
    id status_id rating owned owned_copies read_count review_raw private_notes
    book {{ title release_year contributions {{ author {{ name }} }} }}
    edition {{ isbn_13 isbn_10 pages edition_format publisher {{ name }} }}
    {READS}
  }}
}}"""
ONE = f"""query One($id: Int!) {{
  user_books(where: {{id: {{_eq: $id}}}}, limit: 1) {{ id status_id rating {READS} }}
}}"""
BY_ISBN = """query ByIsbn($isbn: String!) { editions(where: {isbn_13: {_eq: $isbn}}, limit: 1) { id book_id } }"""
BY_BOOK = """query ByBook($user: Int!, $book: Int!) {
  user_books(where: {user_id: {_eq: $user}, book_id: {_eq: $book}}, limit: 1) { id }
}"""
ADD = "mutation Add($new: UserBookCreateInput!) { done: insert_user_book(object: $new) { id error } }"
CHANGE = """mutation Change($id: Int!, $new: UserBookUpdateInput!) {
  done: update_user_book(id: $id, object: $new) { error }
}"""
ADD_READ = """mutation AddRead($book: Int!, $new: DatesReadInput!) {
  done: insert_user_book_read(user_book_id: $book, user_book_read: $new) { error }
}"""
CHANGE_READ = """mutation ChangeRead($id: Int!, $new: DatesReadInput!) {
  done: update_user_book_read(id: $id, object: $new) { error }
}"""
SERIES = """query Series($names: [String!]!) {
  series(where: {name: {_in: $names}, canonical_id: {_is_null: true}}, order_by: {books_count: desc}, limit: 5) {
    id name slug
  }
}"""
IN_SERIES = """query InSeries($series: Int!) {
  book_series(where: {series_id: {_eq: $series}}, order_by: {position: asc}, limit: 500) {
    position compilation
    book {
      id title slug release_date release_year users_count canonical_id image { url } contributions { author { name } }
    }
  }
}"""
ICON = (  # from selfh.st/icons, CC BY 4.0, made smaller
    (
        "m21.558 19.28-0.502-1.88c-0.169-0.628-0.816-1.003-1.444-0.834l-10.533 2.822-4.453-16.617c-1.612 0.431-2.569 "
        "2.086-2.138 3.698L6.469 21.309l0.098 0.361 0.005 0.014c0.455 1.669 2.17 2.658 3.844 2.208l10.036-2.691c0.834"
        "-0.225 1.331-1.083 1.106-1.922",
        "#4f46e5",
    ),
    (
        "m18.886 15.145 1.458-0.389 0.825 3.075c0.216 0.806-0.262 1.631-1.069 1.852z",
        "#4338ca",
    ),
    (
        "m16.702 1.163c-0.225-0.839-1.087-1.336-1.922-1.111L4.688 2.756c-0.839 0.225-1.336 1.087-1.111 1.922l4.453 16"
        ".612L13.833 19.734c0.417-0.112 0.666-0.539 0.553-0.956s0.136-0.844 0.553-0.956l4.294-1.148c0.839-0.225 1.336"
        "-1.087 1.111-1.922z",
        "#6366f1",
    ),
    (
        "m12.666 5.217c0.038-0.464 0.637-0.628 0.905-0.244l0.112 0.164c0.084 0.117 0.211 0.197 0.356 0.211l0.244 0.02"
        "3c0.455 0.047 0.609 0.628 0.239 0.895l-0.197 0.145c-0.117 0.084-0.192 0.216-0.202 0.361l-0.014 0.197c-0.038 "
        "0.464-0.637 0.628-0.905 0.244l-0.112-0.164c-0.084-0.117-0.211-0.197-0.356-0.211l-0.244-0.023c-0.455-0.047-0."
        "609-0.628-0.239-0.895l0.197-0.145c0.117-0.084 0.192-0.216 0.202-0.361zm-2.109 3.802c0.038-0.464 0.637-0.628 "
        "0.905-0.244l0.802 1.158c0.084 0.117 0.211 0.197 0.356 0.211l1.416 0.15c0.455 0.047 0.609 0.628 0.239 0.895l-"
        "1.148 0.844c-0.117 0.084-0.192 0.216-0.202 0.361l-0.112 1.406c-0.038 0.464-0.637 0.628-0.905 0.244l-0.802-1."
        "158c-0.084-0.117-0.211-0.197-0.356-0.211l-1.416-0.15c-0.455-0.047-0.609-0.628-0.239-0.895l1.153-0.839c0.117-"
        "0.084 0.192-0.216 0.202-0.361z",
        "#312e81",
    ),
    (
        "m8.025 21.291c-0.225-0.834 0.272-1.692 1.106-1.917l10.158-2.723 0.811 3.023-10.158 2.723c-0.834 0.225-1.692-"
        "0.272-1.917-1.106",
        "#eef2ff",
    ),
)


class Hardcover(Plugin):
    key, name, kinds = "hardcover", "Hardcover", ("books",)
    about = gettext_lazy("Keeps your books, reading dates, ratings and progress the same here and there.")
    signin = SIGNIN
    icon = ICON
    reads = gettext_lazy("The books on your lists, with their status, progress, reading dates, ratings and reviews.")
    changes = gettext_lazy(
        "The status, progress, reading dates and rating of books that you said something about here. Books that aren't "
        "on your lists there yet are added."
    )

    def check(self, account):
        found = _ask(account, "query Me { me { id username } }")["me"]
        me = found[0] if isinstance(found, list) and found else found
        if not me:
            raise SignInNeeded(_("Hardcover doesn't say whose key this is. Link your account again."))
        account.state["user"] = me["id"]
        return me["username"]

    def pull(self, account):
        start = 0
        while True:
            books = _ask(account, LIBRARY, user=self._user(account), limit=PAGE, **{"from": start})["user_books"]
            yield from (record_of(book) for book in books if book["status_id"] in STATUSES)
            if len(books) < PAGE:
                return
            start += PAGE

    def push(self, account, record):
        if record.status is None:
            return record.source_id  # Hardcover has no place for a book that isn't on a list
        where = int(record.source_id) if record.source_id else self._place(account, record)
        if not where:
            return ""
        books = _ask(account, ONE, id=where)["user_books"]
        if not books:
            return ""
        there = books[0]
        changed = {}
        moved = STATUSES.get(there["status_id"]) != record.status
        if moved:
            changed["status_id"] = NUMBERS[record.status]
        # It keeps half stars.
        stars = float(round(record.rating * 2) / Decimal(2)) if record.rating else None
        if stars and stars != there["rating"]:
            changed["rating"] = stars
        if changed:
            _do(account, CHANGE, id=where, new=changed)
        if moved:
            # Moving a book to another list starts or finishes a read over there, dated today.
            there = _ask(account, ONE, id=where)["user_books"][0]
        self._push_reads(account, record, where, there["user_book_reads"], moved)
        return str(where)

    rank = 10

    def whole_series(self, name, things, kind):
        """The series of someone who linked their account, since it answers nobody else."""
        secret = self.linked_secret(self.key)
        if not secret:
            return None
        account = Account(secret)
        names = [name, f"The {name}", name.removeprefix("The "), f"{name} Series"]
        try:
            for series in _ask(account, SERIES, names=list(dict.fromkeys(names)))["series"]:
                listed = _ask(account, IN_SERIES, series=series["id"])["book_series"]
                address = f"https://hardcover.app/series/{series['slug']}"
                whole = WholeSeries(series["name"], _members(listed), source=self.key, source_url=address)
                if plain_name(whole.name) == plain_name(name) and whole.tidy().matches(things):
                    return whole
        except SignInNeeded:
            pass  # the way in is renewed when the account syncs, and until then others may know the series
        return None

    def _user(self, account) -> int:
        if "user" not in account.state:
            self.check(account)
        return account.state["user"]

    def _place(self, account, record) -> int | None:
        """Where a book is in the library, after adding it if need be. None when Hardcover doesn't know it."""
        isbn = identifier(record.identifier) or ""
        editions = _ask(account, BY_ISBN, isbn=isbn)["editions"] if len(isbn) == 13 else []
        if not editions:
            return None
        book, edition = editions[0]["book_id"], editions[0]["id"]
        if there := _ask(account, BY_BOOK, user=self._user(account), book=book)["user_books"]:
            return there[0]["id"]
        new = {"book_id": book, "edition_id": edition, "status_id": NUMBERS[Status.WANTED]}
        return _do(account, ADD, new=new)["id"]

    def _push_reads(self, account, record, where: int, there: list[dict], moved: bool) -> None:
        finished = [read for read in record.reads if read.finished]
        now = next((read for read in reversed(there) if not read["finished_at"]), None)
        if record.status == Status.READING:
            started = next(
                (read.started for read in reversed(record.reads) if read.started and not read.finished), None
            )
            new = filled(
                progress_pages=record.pages_read,
                progress_seconds=record.seconds_heard,
                started_at=started and started.isoformat(),
            )
            if now is None:
                _do(account, ADD_READ, book=where, new=new)
            elif new := {key: value for key, value in new.items() if now[key] != value}:
                _do(account, CHANGE_READ, id=now["id"], new=new)
        elif moved and record.status == Status.READ and there:
            # Our own last date, or none, in place of today's.
            last = finished.pop() if finished else Read()
            _do(account, CHANGE_READ, id=there[-1]["id"], new=_dates(last, there[-1]))
        known = {read["finished_at"] for read in there}
        for read in finished:
            if read.finished.isoformat() not in known:
                _do(account, ADD_READ, book=where, new=_dates(read, {}))


def _members(listed: list[dict]) -> list[Member]:
    """One book for each place. Translations and doubles share a place with the one that most people have."""
    best = {}
    for one in listed:
        book, place = one["book"], one["position"]
        if not book or not book["title"] or one["compilation"] or book["canonical_id"]:
            continue
        key = book["id"] if place is None else f"place {place}"
        if key not in best or (book["users_count"] or 0) > (best[key]["book"]["users_count"] or 0):
            best[key] = one
    return [
        Member(
            book["title"], str(book["id"]), "" if one["position"] is None else f"{float(one['position']):g}",
            maker=", ".join(dict.fromkeys(part["author"]["name"] for part in book["contributions"] if part["author"])),
            date=book["release_date"] or str(book["release_year"] or ""),
            beside=one["position"] is None or float(one["position"]) % 1 > 0,  # a novella, at 2.5
            cover_url=(book["image"] or {}).get("url") or "",
            source_url=f"https://hardcover.app/books/{book['slug']}",
        )
        for one in best.values() if (book := one["book"])
    ]  # fmt: skip


def _dates(read: Read, there: dict) -> dict:
    started = read.started.isoformat() if read.started else there.get("started_at")
    end = read.finished.isoformat() if read.finished else None
    if started and end and started > end:
        started = None
    return {"started_at": started, "finished_at": end}


def _ask(account, query: str, **variables) -> dict:
    # What Hardcover shows people to copy starts with "Bearer" already.
    secret = account.secret.strip().removeprefix("Bearer ").strip()
    headers = {"Authorization": f"Bearer {secret}"}
    answer = ask("Hardcover", ADDRESS, json={"query": query, "variables": variables}, headers=headers)
    if not isinstance(answer, dict) or answer.get("errors") or not isinstance(answer.get("data"), dict):
        errors = answer.get("errors") if isinstance(answer, dict) else None
        said = errors[0].get("message", "") if isinstance(errors, list) and errors else ""
        if said:
            raise ServiceError(_("Hardcover couldn't do that: %(error)s") % {"error": said[:200]})
        raise ServiceError(_("Hardcover couldn't do that."))
    return answer["data"]


def _do(account, mutation: str, **variables) -> dict:
    done = _ask(account, mutation, **variables)["done"] or {}
    if done.get("error"):
        raise ServiceError(_("Hardcover couldn't do that: %(error)s") % {"error": str(done["error"])[:200]})
    return done


def record_of(there: dict) -> Record:
    book, edition = there["book"], there["edition"] or {}
    reads = [Read(_day(read["started_at"]), _day(read["finished_at"])) for read in there["user_book_reads"]]
    now = next((read for read in reversed(there["user_book_reads"]) if not read["finished_at"]), {})
    reading = there["status_id"] in (2, 4)
    return Record(
        title=book["title"],
        maker=", ".join(dict.fromkeys(part["author"]["name"] for part in book["contributions"] if part["author"])),
        year=book["release_year"],
        identifier=identifier(edition.get("isbn_13") or edition.get("isbn_10") or "") or "",
        data=filled(
            format=book_format(edition.get("edition_format") or ""),
            pages=edition.get("pages"),
            publisher=(edition.get("publisher") or {}).get("name"),
        ),
        group=GROUPS[there["status_id"]],
        owned=True if there["owned"] else None,
        copies=there["owned_copies"] or 1,
        notes=there["private_notes"] or "",
        status=STATUSES[there["status_id"]],
        reads=[read for read in reads if read.started or read.finished],
        read_count=there["read_count"] or 0,
        pages_read=now.get("progress_pages") if reading else None,
        seconds_heard=now.get("progress_seconds") if reading else None,
        rating=rating(str(there["rating"] or 0)),
        review=plain(there["review_raw"] or ""),
        source_id=str(there["id"]),
    )


def _day(value: str | None) -> date | None:
    return day(value or "")
