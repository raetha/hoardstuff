"""Services as packages: what a service.json can say, and that each is kept to it."""

import json
import re
from pathlib import Path

import pytest

from hoardstuff import packages
from hoardstuff.lookup import limits
from hoardstuff.packages import checking, code
from hoardstuff.plugins import asking, loading

SPEC = {
    "format": 1, "package": "filmery", "version": "1.0.0", "name": "Filmery", "about": "Films.", "kinds": ["screen"],
    "does": ["details"], "websites": ["api.filmery.example"],
}  # fmt: skip
CODE = """
from functools import partial

from hoardstuff.plugins import DeviceSignIn, Plugin, ask, ask_once, fetch


class Filmery(Plugin):
    key, name, kinds = "filmery", "Filmery", ("screen",)

    def search(self, words, kind, page=1):
        return fetch(self.name, words)

    def by_id(self, source_id, kind):
        return ask(self.name, source_id) or ask_once(self.name, source_id, b"")

    def later(self, *urls):
        return map(partial(fetch, self.name), urls)

    def signs_in(self, url):
        return DeviceSignIn("x", start="https://api.filmery.example/start", token=url)

    def key_of(self, key):
        return self.server_login(key)
"""


def write(folder: Path, text=CODE, **spec) -> packages.Package:
    folder = folder / "filmery"
    folder.mkdir()
    (folder / "service.json").write_text(json.dumps(SPEC | spec))
    (folder / "__init__.py").write_text(text)
    return packages.Package(*checking.look(folder, "services"), folder)


@pytest.mark.parametrize(
    ("change", "wrong"),
    [
        ({"websites": ["https://api.example.org"]}, "names of servers"),
        ({"websites": ["example.org/x"]}, "names of servers"),
        ({"websites": ["127.0.0.1"]}, "names of servers"),
        ({"websites": ["localhost"]}, "names of servers"),
        ({"websites": "example.org"}, "names of servers"),
        ({"websites": []}, "can only read files"),
        ({"kinds": ["screen", "screen"]}, "each once"),
        ({"kinds": [{}]}, "each once"),
        ({"does": ["everything"]}, "what it does"),
        ({"does": []}, "what it does"),
        ({"code": "x"}, "“code” isn't known"),
    ],
)
def test_what_a_service_cannot_say(change, wrong):
    assert wrong in " ".join(checking.service_problems(SPEC | change))


@pytest.mark.parametrize(
    ("line", "wrong"),
    [
        ("import requests", "“requests” isn't"),
        ("import urllib.parse", "“urllib.parse” isn't"),
        ("from urllib.request import urlopen", "isn't for plugins"),
        ("import posixpath\nposixpath.exists('/data')", "“posixpath.exists”"),
        ("from hashlib import file_digest", "“file_digest”"),
        ("from hoardstuff.plugins import web", "“web” of"),
        ("from hoardstuff.plugins.features import Here", "isn't for plugins"),
        ("import json\njson._own", "“json._own”"),
    ],
)
def test_what_its_code_cannot_hold(line, wrong):
    assert wrong in " ".join(code.in_code(line, {"__init__"}, code.INTERFACES["services"]))


def test_it_only_asks_the_websites_it_names(tmp_path):
    service = loading.in_module(loading._service(write(tmp_path)))[0]()
    for url in (
        "https://filmery.example/", "http://api.filmery.example/", "https://api.filmery.example:8443/",
        "https://api.filmery.example@evil.example/", "https://192.168.1.1/",
    ):  # fmt: skip
        for way in (lambda: service.search(url, ""), lambda: service.signs_in(url)):  # noqa: B023
            with pytest.raises(PermissionError, match="websites"):
                way()
        with pytest.raises((PermissionError, ValueError)):
            service.by_id(url, "")
    assert service.signs_in("https://api.filmery.example/token").token


def test_what_it_asks_later_is_kept_to_them_too(tmp_path, monkeypatch):
    """Once HoardStuff reads what it gave back, none of its own code is running any more."""
    monkeypatch.setattr("hoardstuff.lookup.http._ask", lambda *_, **__: b"yes")
    service = loading.in_module(loading._service(write(tmp_path)))[0]()
    good, bad = "https://api.filmery.example/1", "https://evil.example/1"
    assert [*service.later(good)] == [b"yes"]
    with pytest.raises(PermissionError, match="websites"):
        [*service.later(bad)]


def test_signing_in_is_kept_to_them_too(tmp_path, monkeypatch):
    service = loading.in_module(loading._service(write(tmp_path)))[0]()
    limits.check("https://evil.example/")  # HoardStuff's own code may ask anyone
    with limits.on_behalf_of(service), pytest.raises(PermissionError, match="websites"):
        limits.check("https://evil.example/")


def test_it_only_gets_its_own_keys(tmp_path, db):
    service = loading.in_module(loading._service(write(tmp_path)))[0]()
    assert service.key_of("filmery") == ("", "")
    for key in ("tmdb", "trakt"):
        with pytest.raises(PermissionError, match="same package"):
            service.key_of(key)
        with pytest.raises(PermissionError, match="same package"):
            service.linked_secret(key)


def test_what_it_keeps_for_a_while_is_its_own(tmp_path, db):
    service = loading.in_module(loading._service(write(tmp_path)))[0]
    service.remember("token", "abc", 60)
    assert service.recall("token") == "abc" and loading.loaded().plugins["igdb"].recall("token") is None


@pytest.mark.parametrize(
    ("spec", "wrong"), [({"does": ["prices"]}, "but it does details"), ({"kinds": ["books"]}, "other “kinds”")]
)
def test_what_it_says_has_to_be_so(tmp_path, spec, wrong):
    with pytest.raises(ValueError, match=wrong):
        loading._service(write(tmp_path, **spec))


def test_one_that_fails_stops_no_other(tmp_path, monkeypatch, caplog):
    monkeypatch.setitem(packages.SERVICES, "filmery", write(tmp_path, does=["prices"]))
    found = loading.loaded.__wrapped__()
    assert set(found.problems) == {"filmery"} and "tmdb" in found.plugins


def test_every_service_names_the_websites_in_its_code():
    """Those that are never asked are for people: a page to look at, or a picture that a browser loads."""
    for package in packages.SERVICES.values():
        text = (package.folder / "__init__.py").read_text()
        for site in package.spec["websites"]:
            assert re.search(rf"https://{re.escape(site)}\b", text), (package.key, site)
        assert asking.in_words(package.spec)
