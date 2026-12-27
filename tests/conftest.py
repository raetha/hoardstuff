import io
import json

import pytest
import requests
from django.core.cache import caches
from django.db import connection
from django.middleware import csrf
from django.test.utils import CaptureQueriesContext
from PIL import Image

from hoardstuff import jobs, kept, mail, siteconfig
from hoardstuff.accounts.models import User
from hoardstuff.groups.models import Group
from hoardstuff.inventory import covers
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.plugins.loading import loaded

loaded()  # tests import services as hoardstuff_service_…, which are there from here on


@pytest.fixture(autouse=True)
def _alone(monkeypatch):
    """Every test starts with an empty cache and no way out to the network."""
    for name in ("default", "guesses"):
        caches[name].clear()
    # A test runs inside a transaction of its own, which the app doesn't know about.
    kept.clear()
    monkeypatch.setattr(kept, "_halfway", lambda: len(connection.savepoint_ids) > 0)
    monkeypatch.setattr(kept, "_after_commit", lambda work: work())

    # The random letters in every form would now and then spell a word that a test says isn't there.
    monkeypatch.setattr(csrf, "CSRF_ALLOWED_CHARS", "BCDFGHJKLMNPQRSTVWXZ")

    def refuse(*args, **kwargs):
        raise requests.ConnectionError("tests don't use the network")

    monkeypatch.setattr(requests, "get", refuse)
    monkeypatch.setattr(mail, "deliver", refuse)
    monkeypatch.setattr(mail, "later", lambda work, *args, **more: work(*args, **more))
    monkeypatch.setattr(jobs, "soon", lambda work, *args: work(*args))


@pytest.fixture
def outbox(monkeypatch, db):
    """A server that can send email, and what it sent."""
    for key, value in (
        ("mail_host", "smtp.example.org"),
        ("mail_from", "hoard@example.org"),
        ("url", "https://hoard.example.org"),
    ):
        siteconfig.save(key, value)
    sent = []
    monkeypatch.setattr(mail, "deliver", lambda message, current: sent.append(message))
    return sent


@pytest.fixture
def people(db):
    made = {}
    for name, staff in (("alex", True), ("robin", False), ("sam", False)):
        made[name] = User.objects.create_user(
            name, f"{name}@example.org", "a-long-secret", name=name.title(), is_staff=staff
        )
    return made


@pytest.fixture
def robin(client, people):
    """A browser that Robin is signed in with."""
    client.force_login(people["robin"])
    return client


@pytest.fixture
def family(people):
    """Alex, who manages it, and Sam."""
    group = Group.objects.create(name="The family")
    group.people.create(user=people["alex"], manager=True)
    group.people.create(user=people["sam"])
    return group


@pytest.fixture
def shelf(people):
    """Robin's books, which Sam doesn't know about."""
    return Collection.objects.create(
        owner=people["robin"], name="Robin's books", type=CollectionType.objects.get(slug="books")
    )


@pytest.fixture
def book(shelf, people):
    return Item.objects.create(
        collection=shelf, title="The Hobbit", maker="J. R. R. Tolkien", year=1937, identifier="0-261-10221-4",
        data={"format": "Hardcover", "pages": 310}, added_by=people["robin"],
    )  # fmt: skip


@pytest.fixture
def picture():
    def make(color=(200, 30, 30), size=(400, 600), kind="PNG") -> bytes:
        out = io.BytesIO()
        Image.new("RGB", size, color).save(out, kind)
        return out.getvalue()

    return make


@pytest.fixture
def asks():
    """How often these pages ask the database something, when nothing is kept from before."""

    def count(client, *pages):
        kept.clear()
        with CaptureQueriesContext(connection) as seen:
            for page in pages:
                assert client.get(page).status_code == 200
        return len(seen)

    return count


class Answer:
    def __init__(self, body, status=200, headers=None):
        self.body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.status_code, self.headers = status, headers or {}
        self.raw = self
        self.is_redirect = status in (301, 302, 307)

    def read1(self, size, decode_content=True):
        return self.left.read(size)

    def __enter__(self):
        self.left = io.BytesIO(self.body)
        return self

    def __exit__(self, *_):
        pass


@pytest.fixture
def web(monkeypatch):
    """Answers by the start of the address. Notes every request."""
    answers, asked = {}, []

    def get(url, headers=None, **_):
        asked.append((url, headers))
        for start, answer in answers.items():
            if start in url:
                return answer if isinstance(answer, Answer) else Answer(answer)
        return Answer(b"", 404)

    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr("hoardstuff.lookup.http._wait_turn", lambda *_: None)
    monkeypatch.setattr("hoardstuff.lookup.http.BUSY_WAITS", (0, 0))
    monkeypatch.setattr(covers, "_public_address", lambda url: url.startswith("https://"))
    get.answers, get.asked = answers, asked
    return get
