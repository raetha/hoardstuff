"""Hardcover's answers here follow its documentation. It has not been asked for real."""

import io
from dataclasses import replace
from datetime import date
from decimal import Decimal

import hoardstuff_service_hardcover as hardcover
import pytest
from django.conf import settings

from hoardstuff import lookup, packages, plugins
from hoardstuff.importing import read
from hoardstuff.plugins import Account, Busy, Read, Record, ServiceError, SignInNeeded, Status, web
from hoardstuff.plugins.loading import Found, loaded
from hoardstuff.plugins.signin import GRANT, DeviceSignIn, Tokens, begin, finish, renew

from .making_services import a_service

WORKING = """
from hoardstuff.plugins import Plugin, Record, read_rows

class Shelfie(Plugin):
    key, name, kinds = "shelfie", "Shelfie", ("books",)

    def recognises(self, file):
        return file.has("Shelfie title")

    def read_file(self, file):
        return read_rows(self.key, file, lambda row, line: Record(title=row["Shelfie title"], line=line))
"""


def test_included_plugins():
    found = loaded()
    assert found.problems == {}
    reading = {key for key, plugin in found.plugins.items() if plugin.reads_files}
    assert reading == {"goodreads", "storygraph", "dvd-profiler", "discogs", "bgg", "epub", "hoardstuff"} | {
        "clz-comics",
        "comicinfo",
        "kindle",
    }
    assert {key for key, plugin in found.plugins.items() if plugin.pushes} == {
        "brickset-collection",
        "discogs-collection",
        "hardcover",
        "metron-collection",
        "rebrickable-collection",
        "trakt",
    }
    for plugin in found.plugins.values():
        assert plugin.about and (plugin.kinds or plugin.can("in_shops"))
        assert plugin.file_help or not plugin.reads_files
        assert plugin.key_help or plugin.signin or not plugin.pulls


def test_our_own_export_goes_into_every_type():
    """Also into one with a lookup name of its own, which packages can have."""
    assert {one.lookup for one in packages.COLLECTIONS} <= {*loaded().plugins["hoardstuff"].kinds}
    assert lookup.knows("books") and not lookup.knows("jewelry")  # bringing in a file isn't looking something up


LOOKS_UP = """
from hoardstuff.plugins import Candidate, LookupKey, Plugin

class Filmery(Plugin):
    key, name, kinds, rank = "film-ery", "Filmery", ("screen",), 5
    lookup_key = LookupKey("Every film.", "https://filmery.example/keys")

    def by_identifier(self, code, kind):
        return [Candidate(f"Film {code} for {self.lookup_login()[1]}", "someone else", "7", exact=True)]

    def search(self, words, kind, page=1):
        raise KeyError("changed")

    def by_id(self, source_id, kind):
        return Candidate("Again", self.key, source_id)
"""


@pytest.mark.django_db
def test_someone_elses_plugin_looks_things_up(tmp_path, monkeypatch, client, people, web):
    both = LOOKS_UP.replace("film-ery", "both") + "    check = pull = lambda self, account: ''\n"
    for key, code, does in (("film-ery", LOOKS_UP, ["details"]), ("both", both, ["details", "account"])):
        package = a_service(tmp_path, key, code, kinds=["screen"], does=does)
        monkeypatch.setitem(packages.SERVICES, key, package)
    found = loaded.__wrapped__()
    assert set(found.problems) == {"both"}
    monkeypatch.setattr("hoardstuff.plugins.loading.loaded", lambda: found)
    client.force_login(people["robin"])
    assert "Every film." in client.get("/sources/").text
    code = "0025192354328"
    assert not lookup.ready("film-ery") and not lookup.find("screen", code, shops=False).candidates
    monkeypatch.setenv("HOARDSTUFF_PLUGIN_FILM_ERY_KEY", "the-servers")
    assert "This server has a key" in client.get("/sources/").text
    result = lookup.find("screen", code, shops=False)
    assert result.certain and result.candidates[0].title.endswith("for the-servers")
    assert result.candidates[0].source == "film-ery" and result.candidates[0].source_name == "Filmery"
    assert not lookup.find("books", code, shops=False).candidates
    assert lookup.find("screen", "Heat").problems[0] == "Filmery sent something that can't be read."
    assert "film-ery" in lookup.asked_again() and lookup.again("film-ery", "7", "screen").title == "Again"


def test_services_that_do_not_work_are_left_out(tmp_path, monkeypatch):
    codes = {
        "shelfie": WORKING, "broken": "import nothing_like_this", "empty": "",
        "newer": WORKING.replace("key, name", "api = 2\n    key, name").replace("shelfie", "newer"),
        "again": WORKING.replace('"shelfie"', '"goodreads"'), "badkey": WORKING.replace('"shelfie"', '"Bad key"'),
    }  # fmt: skip
    for key, code in codes.items():
        package = a_service(tmp_path, key, code, checked=False, does=["files"], websites=[])
        monkeypatch.setitem(packages.SERVICES, key, package)
    found = loaded.__wrapped__()
    assert {"shelfie", "goodreads"} <= set(found.plugins)
    assert set(found.problems) == {"broken", "empty", "newer", "again", "badkey"}
    assert type(found.plugins["goodreads"]).__module__ == "hoardstuff_service_goodreads"


def test_no_folder_is_searched_for_code(tmp_path, monkeypatch):
    """Code only comes as a package, which is signed or was allowed."""
    (tmp_path / "shelfie.py").write_text(WORKING)
    monkeypatch.setenv("HOARDSTUFF_PLUGINS_DIR", str(tmp_path))
    assert "shelfie" not in loaded.__wrapped__().plugins and not hasattr(settings, "PLUGINS_DIR")


@pytest.fixture
def shelfie(tmp_path, monkeypatch):
    def install(code):
        package = a_service(tmp_path, "shelfie", code, does=["files"], websites=[])
        monkeypatch.setitem(packages.SERVICES, "shelfie", package)
        found = loaded.__wrapped__()
        monkeypatch.setattr("hoardstuff.importing.loaded", lambda: Found({"shelfie": found.plugins["shelfie"]}))

    return install


def test_a_file_goes_to_the_plugin_that_knows_it(shelfie):
    shelfie(WORKING)
    result = read(b"Shelfie title\nDune\n", "books")
    assert (result.source, result.records) == ("shelfie", [Record(title="Dune", line=2)])


def test_a_plugin_that_fails_says_so(shelfie):
    shelfie(WORKING.replace('row["Shelfie title"]', 'row["Oops"]'))
    with pytest.raises(plugins.BadFile, match="Shelfie plugin"):
        read(b"Shelfie title\nDune\n", "books")


def test_what_is_offered_to_plugins_exists():
    assert [name for name in plugins.__all__ if not hasattr(plugins, name)] == []


# ---- talking to a service


class Answer:
    def __init__(self, status=200, body=b"{}", headers=None):
        self.status_code, self.body, self.headers, self.raw = status, body, headers or {}, self

    def read1(self, limit, decode_content):
        return self.left.read(limit)

    def __enter__(self):
        self.left = io.BytesIO(self.body)
        return self

    def __exit__(self, *exc):
        pass


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        (Answer(401), SignInNeeded),
        (Answer(429, headers={"Retry-After": "90"}), Busy),
        (Answer(302), ServiceError),
        (Answer(body=b"<html>"), ServiceError),
        (web.requests.ConnectionError("secret in here"), ServiceError),
    ],
)
def test_services_that_do_not_answer(monkeypatch, db, answer, problem):
    def request(method, url, **sent):
        assert sent["allow_redirects"] is False
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(web.requests, "request", request)
    with pytest.raises(problem) as caught:
        web.ask("Shelfie", "https://shelfie.example/", headers={"Authorization": "x"})
    assert "secret" not in str(caught.value)
    if problem is Busy:
        assert caught.value.wait == 90


def test_only_https():
    with pytest.raises(ValueError, match="https"):
        web.ask("Shelfie", "http://shelfie.example/")


# ---- Hardcover


def on_hardcover(**more):
    return {
        "id": 7, "status_id": 2, "rating": 4.5, "owned": True, "owned_copies": 1, "read_count": 1, "review_raw": None,
        "private_notes": None,
        "book": {"title": "Dune", "release_year": 1965, "contributions": [{"author": {"name": "Frank Herbert"}}]},
        "edition": {
            "isbn_13": "9780441013593", "isbn_10": None, "pages": 658, "edition_format": "Paperback",
            "publisher": {"name": "Ace"},
        },
        "user_book_reads": [
            {"id": 1, "started_at": "2020-05-01", "finished_at": "2020-05-05", "progress_pages": 658,
             "progress_seconds": None},
            {"id": 2, "started_at": "2026-12-01", "finished_at": None, "progress_pages": 120, "progress_seconds": None},
        ],
        **more,
    }  # fmt: skip


@pytest.fixture
def service(monkeypatch):
    """A Hardcover with one book in it, which remembers what it was told to do."""

    class Service:
        book = on_hardcover()
        editions = [{"id": 70, "book_id": 700}]
        told = []
        error = None

        def ask(self, name, url, *, json, headers):
            assert (url, headers) == (hardcover.ADDRESS, {"Authorization": "Bearer abc"})
            operation, given = json["query"].split()[1].partition("(")[0], json["variables"]
            books = [self.book] if self.book else []
            match operation:
                case "Me":
                    data = {"me": [{"id": 3, "username": "sam"}]}
                case "Library":
                    data = {"user_books": books if given["from"] == 0 else []}
                case "One" | "ByBook":
                    data = {"user_books": books}
                case "ByIsbn":
                    data = {"editions": self.editions}
                case _:
                    self.told.append((operation, given))
                    data = {"done": {"id": 7, "error": self.error}}
                    if operation == "Add":
                        self.book = on_hardcover(status_id=1, user_book_reads=[], rating=None)
                    if operation == "Change" and given["new"].get("status_id") == 3:
                        reads = [{**self.book["user_book_reads"][-1], "finished_at": "2026-12-23"}]
                        self.book = {**self.book, "status_id": 3, "user_book_reads": reads}
            return {"data": data}

    fake = Service()
    fake.told = []
    monkeypatch.setattr(hardcover, "ask", fake.ask)
    return fake


@pytest.fixture
def plugin():
    return loaded().plugins["hardcover"]


@pytest.fixture
def account():
    return Account("Bearer abc")


def test_hardcover_pull(service, plugin, account):
    assert plugin.check(account) == "sam"
    [dune] = plugin.pull(account)
    assert (dune.title, dune.maker, dune.year, dune.identifier) == ("Dune", "Frank Herbert", 1965, "9780441013593")
    assert dune.data == {"format": "Paperback", "pages": 658, "publisher": "Ace"}
    assert (dune.status, dune.pages_read, dune.rating, dune.owned) == (Status.READING, 120, Decimal("4.50"), True)
    assert dune.reads == [Read(date(2020, 5, 1), date(2020, 5, 5)), Read(date(2026, 12, 1), None)]
    assert dune.source_id == "7"


def test_what_came_from_hardcover_goes_back_without_a_change(service, plugin, account):
    [dune] = plugin.pull(account)
    assert plugin.push(account, dune) == "7"
    assert service.told == []


def test_hardcover_progress(service, plugin, account):
    [dune] = plugin.pull(account)
    dune.pages_read = 200
    plugin.push(account, dune)
    assert service.told == [("ChangeRead", {"id": 2, "new": {"progress_pages": 200}})]


@pytest.mark.parametrize(("finished", "sent"), [(date(2026, 12, 20), "2026-12-20"), (None, None)])
def test_finishing_a_book_keeps_our_date(service, plugin, account, finished, sent):
    [dune] = plugin.pull(account)
    dune.status, dune.reads = Status.READ, [Read(date(2026, 12, 1), finished)]
    plugin.push(account, dune)
    assert service.told == [
        ("Change", {"id": 7, "new": {"status_id": 3}}),
        ("ChangeRead", {"id": 2, "new": {"started_at": "2026-12-01", "finished_at": sent}}),
    ]


def test_a_book_that_is_new_to_hardcover(service, plugin, account):
    service.book = None
    new = Record(title="Dune", identifier="9780441013593", status=Status.WANTED, rating=Decimal("4.25"))
    assert plugin.push(account, new) == "7"
    assert service.told == [
        ("Add", {"new": {"book_id": 700, "edition_id": 70, "status_id": 1}}),
        ("Change", {"id": 7, "new": {"rating": 4.0}}),
    ]


def test_books_hardcover_can_not_take(service, plugin, account):
    service.editions = []
    assert plugin.push(account, Record(title="Zine", identifier="9780441013593", status=Status.READ)) == ""
    assert plugin.push(account, Record(title="Zine", status=Status.READ)) == ""
    assert plugin.push(account, Record(title="Zine")) == ""
    assert service.told == []


def test_hardcover_says_no(service, plugin, account, monkeypatch):
    [dune] = plugin.pull(account)
    dune.pages_read, service.error = 200, "not yours"
    with pytest.raises(ServiceError, match="not yours"):
        plugin.push(account, dune)
    monkeypatch.setattr(hardcover, "ask", lambda *args, **more: {"errors": [{"message": "field not found"}]})
    with pytest.raises(ServiceError, match="field not found"):
        plugin.check(account)


READS_A_FILE = """
from hoardstuff.plugins import Plugin, Record, amount, day, filled, identifier, read_rows, whole


class Shelfie(Plugin):
    key = "shelfie"
    name = "Shelfie"
    about = "Your books, and what you paid."
    kinds = ("books",)
    file_help = "In Shelfie: Settings, then Export."
    file_link = "https://shelfie.example/settings/export"

    def recognises(self, file):
        return file.has("Shelfie ID", "Book")

    def read_file(self, file):
        return read_rows(self.key, file, record_of)


def record_of(row, line):
    return Record(
        title=row["Book"],
        line=line,
        maker=row.get("Writer", ""),
        identifier=identifier(row.get("ISBN", "")) or "",
        data=filled(pages=whole(row.get("Pages", ""))),
        acquired_on=day(row.get("Bought", "")),
        price=amount(row.get("Paid", "")),
        source_id=row["Shelfie ID"],
    )
"""


def test_a_file_is_read_with_the_help_there_is(shelfie):
    shelfie(READS_A_FILE)
    content = b"Shelfie ID,Book,Writer,ISBN,Pages,Bought,Paid\n9,Dune,Frank Herbert,0441013597,658,2024-01-02,$9.99\n"
    [dune] = read(content, "books").records
    assert (dune.identifier, dune.data, dune.price) == ("9780441013593", {"pages": 658}, Decimal("9.99"))


# ---- signing in with a code

SHELFIE = DeviceSignIn("app", "https://shelfie.example/device", "https://shelfie.example/token", "read write")
STARTED = {
    "device_code": "long", "user_code": "ABCD-1234", "verification_uri": "https://shelfie.example/link",
    "expires_in": 600, "interval": 7,
}  # fmt: skip


@pytest.fixture
def answers(monkeypatch):
    """Answers to give, in turn. What was sent is kept."""

    def give(*waiting):
        waiting, sent = list(waiting), []

        def send(name, url, *, form, headers):
            sent.append((url, form))
            return waiting.pop(0)

        monkeypatch.setattr("hoardstuff.plugins.signin.send", send)
        return sent

    return give


def test_signing_in_with_a_code(answers):
    tokens = {"access_token": "a", "refresh_token": "r", "expires_in": 7200}
    waits = [(400, {"error": "authorization_pending"}), (400, {"error": "slow_down"})]
    sent = answers((200, STARTED), *waits, (200, tokens))
    pending = begin("Shelfie", SHELFIE)
    assert (pending.code, pending.link, pending.interval) == ("ABCD-1234", "https://shelfie.example/link", 7)
    assert finish("Shelfie", SHELFIE, pending) is None
    assert finish("Shelfie", SHELFIE, pending) is None
    assert pending.interval == 12
    got = finish("Shelfie", SHELFIE, pending)
    assert (got.access, got.refresh, got.old) == ("a", "r", False)
    assert sent[0] == ("https://shelfie.example/device", {"client_id": "app", "scope": "read write"})
    assert sent[-1][1] == {"grant_type": GRANT, "device_code": "long", "client_id": "app"}
    assert "long" not in repr(pending) and "'a'" not in repr(got)


@pytest.mark.parametrize(
    ("given", "filled_in", "opens"),
    [
        ("https://shelfie.example/link?c=ABCD-1234", "", "https://shelfie.example/link?c=ABCD-1234"),
        (None, "/{code}", "https://shelfie.example/link/ABCD-1234"),
        (None, "", ""),
        ("https://elsewhere.example/link", "", ""),
        ("javascript:alert(1)", "", ""),
        (7, "", ""),
    ],
)
def test_a_link_with_the_code_filled_in(answers, given, filled_in, opens):
    answers((200, STARTED | ({"verification_uri_complete": given} if given else {})))
    pending = begin("Shelfie", replace(SHELFIE, filled_in=filled_in))
    assert (pending.opens, pending.code, pending.link) == (opens, "ABCD-1234", "https://shelfie.example/link")


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        ((400, {"error": "access_denied"}), SignInNeeded),
        ((400, {"error": "expired_token"}), SignInNeeded),
        ((500, None), ServiceError),
        ((200, {}), ServiceError),
    ],
)
def test_signing_in_that_fails(answers, answer, problem):
    answers((200, STARTED), answer)
    with pytest.raises(problem):
        finish("Shelfie", SHELFIE, begin("Shelfie", SHELFIE))


@pytest.mark.parametrize("answer", [(500, None), (200, {}), (200, {**STARTED, "verification_uri": "http://x"})])
def test_signing_in_that_can_not_start(answers, answer):
    answers(answer)
    with pytest.raises(ServiceError):
        begin("Shelfie", SHELFIE)


def test_new_tokens_for_old(answers):
    old = Tokens("a", "r", 1)
    assert old.old and not Tokens("key").old
    sent = answers((200, {"access_token": "b", "expires_in": 7200}), (400, {"error": "invalid_grant"}), (503, None))
    new = renew("Shelfie", SHELFIE, old)
    assert (new.access, new.refresh) == ("b", "r")
    assert sent[0][1] == {"grant_type": "refresh_token", "refresh_token": "r", "client_id": "app"}
    with pytest.raises(SignInNeeded):
        renew("Shelfie", SHELFIE, old)
    with pytest.raises(ServiceError) as caught:
        renew("Shelfie", SHELFIE, old)
    assert not isinstance(caught.value, SignInNeeded)  # it is only down for now, so the link stays
    with pytest.raises(SignInNeeded):
        renew("Shelfie", SHELFIE, Tokens("a"))
