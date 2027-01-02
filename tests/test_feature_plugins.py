"""Plugins that add features: what their code can hold, what they get to do, and that a fault breaks nothing else."""

import gzip
import json
from dataclasses import replace
from functools import cache
from pathlib import Path

import pytest
from django.core.exceptions import PermissionDenied
from django.urls import reverse

from hoardstuff import packages
from hoardstuff.bundles import kinds
from hoardstuff.bundles.models import Bundle
from hoardstuff.inventory import facets
from hoardstuff.inventory.models import Collection, CollectionType, Place
from hoardstuff.packages import checking, code, plugin_checking
from hoardstuff.plugins import asking, features, running
from hoardstuff.plugins.here import Here

SPEC = {
    "format": 1, "package": "shelfie", "version": "1.0.0", "name": "Shelfie", "about": "Notes about books.",
    "permissions": {"things": "read"}, "keeps": {"note": {"says": {"text": {"text": 20}}}},
}  # fmt: skip
SEES = packages.PLUGINS["picture-keywords"].spec["sees"]
FILE = {
    "name": "List", "address": "https://example.com/list.gz", "days": 7, "usual": 1, "most": 2, "unpacked": 5,
    "kept": 1.5, "memory": 2,
}  # fmt: skip
CODE = """
from hoardstuff.plugins.features import Away, Feature, Shown, page


class Shelfie(Feature):
    views = {"notes": "Notes"}

    def view(self, here, key):
        return Shown("notes.html", {"things": here.things(), "notes": here.bundles("note")})

    def called(self, kind, name, data):
        raise ValueError("no name today")

    @page("new/")
    def new(self, here):
        here.start("note", "First", {"text": "Much longer than twenty letters", "more": 1})
        return Away(here.view_address("notes"))

    @page("both/")
    def both(self, here):
        here.start("note", "Second", {})
        raise ValueError("half way")

    @page("lent/")
    def lent(self, here):
        return Shown("lent.html", {"thing": here.things()[0]})

    @page("away/")
    def away(self, here):
        return Away("//example.com/")
"""
NOTES = "{% for thing in things %}<b>{{ thing }}</b>{% endfor %}{% for one in notes %}<i>{{ one }}</i>{% endfor %}"


def write(folder: Path, spec=SPEC, text=CODE, **pages) -> Path:
    folder = folder / spec["package"]
    (folder / "templates").mkdir(parents=True)
    (folder / "plugin.json").write_text(json.dumps(spec))
    (folder / "__init__.py").write_text(text)
    for name, page in ({"notes": NOTES, "lent": "{{ thing.lent }}"} | pages).items():
        (folder / "templates" / f"{name}.html").write_text(page)
    return folder


def _load_again(monkeypatch):
    """For this test only: other tests hold on to the plugins that were loaded first."""
    monkeypatch.setattr(running, "loaded", cache(running.loaded.__wrapped__))


@pytest.fixture
def shelfie(tmp_path, monkeypatch):
    """A plugin that books have, on this server only."""
    folder = write(tmp_path)
    package = packages.Package(*checking.look(folder, "features"), folder)
    monkeypatch.setitem(packages.PLUGINS, "shelfie", package)
    monkeypatch.setitem(packages.about("books"), "plugins", {"shelfie": {}})
    _load_again(monkeypatch)
    return package


@pytest.fixture
def shelf(people):
    return Collection.objects.create(
        owner=people["robin"], name="Study", type=CollectionType.objects.get(slug="books"), wall="plum"
    )


@pytest.fixture
def robin(client, people):
    client.force_login(people["robin"])
    return client


# ---- what the code can hold


@pytest.mark.parametrize(
    ("line", "wrong"),
    [
        ("import os", "“os” isn't"),
        ("from os import path", "“os” isn't"),
        ("import urllib.request", "isn't for plugins"),
        ("from django.db import connection", "“django.db” isn't"),
        ("from hoardstuff.inventory.models import Item", "isn't for plugins"),
        ("from hoardstuff.plugins.features import Http404", "“Http404” of"),
        ("from hoardstuff.plugins.features import *", "“*” of"),
        ("from . import other", "isn't in the plugin"),
        ("from ..decks import games", "isn't in the plugin"),
        ("import json\njson.codecs.open('x')", "“json.codecs”"),
        ("import json\nx = json", "something behind it"),
        ("from enum import sys", "“sys” of enum"),
        ("from hoardstuff.plugins.features import forms\nforms.fields.os", "“forms.fields”"),
        ("from hoardstuff.plugins.features import np\nnp.load('x')", "“np.load”"),
        ("from hoardstuff.plugins.features import np\nx = np.linalg", "“np.linalg”"),
        ("from hoardstuff.plugins.features import np\nnp.linalg.linalg.warnings", "“np.linalg”"),
        ("from hoardstuff.plugins.features import np\nnp.zeros(3).tofile('x')", "“tofile”"),
        ("open('/data/key')", "“open”"),
        ("x = eval", "“eval”"),
        ("getattr(x, 'y')", "“getattr”"),
        ("thing._item", "“_item” is the business"),
        ("().__class__.__base__.__subclasses__()", "“__class__”"),
        ("def f(self):\n    return self.__class__", "“__class__”"),
        ("'{0.__class__}'.format(1)", "not with .format()"),
        ("x = str.format_map", "not with .format()"),
        ("class A:\n    def __getattribute__(self, name): ...", "“__getattribute__”"),
        ("def deep(self):\n    return self._item", "“_item” is a name of HoardStuff's own"),
        ("class A:\n    def deep(self):\n        return self._here._user", "“_user” is a name of"),
        ("class A:\n    _item: int", "“_item” is a name of"),
        ("match x:\n    case object(_item=y): pass", "“_item” is the business"),
        ("class A:\n    __match_args__ = ('_item',)", "“__match_args__”"),
        ("import string\nstring.Formatter()", "“string.Formatter”"),
        ("from functools import update_wrapper", "“update_wrapper”"),
        ("from typing import evaluate_forward_ref", "“evaluate_forward_ref”"),
        ("type('A', (), {'__getattr__': f})", "“type” only says"),
        ("class A(type): ...", "“type” isn't"),
        ("class A(metaclass=B): ...", "“metaclass” isn't"),
        ("(x for x in y).gi_frame.f_globals", "“gi_frame”"),
        ("form.renderer", "“renderer”"),
        ("from . import games\ngames.re.enum.sys", "“games.re”"),
        ("from . import games\nx = games", "something behind it"),
        ("from . import games\ndef f(games):\n    def g():\n        global games\n        return games", "behind it"),
        ("from .games import re\nre.enum.sys", "“re” is imported from where it is"),
        ("def f(:", "isn't Python"),
        ("(" * 5000, "read"),
    ],
)
def test_what_code_cannot_hold(line, wrong):
    assert wrong in " ".join(code.in_code(line, {"__init__", "games"}))


def test_what_code_can_hold():
    fine = (
        "import re\nfrom datetime import date\nfrom . import games\nfrom .games import x\n"
        "from hoardstuff.plugins.features import _, forms\n\n\nclass A(forms.Form):\n    def __init__(self):\n"
        "        super().__init__()\n        self._own = re.sub('a', 'b', 'c') + _('Yes')\n"
        "\n\ndef has(games):\n    return games, type(games)\n"
        "\n\ndef far(x):\n    from hoardstuff.plugins.features import np\n\n    return np.linalg.norm(np.ones(3) + x)\n"
    )
    assert code.in_code(fine, {"__init__", "games"}) == []


@pytest.mark.parametrize(
    ("page", "wrong"),
    [
        ("<p>\n<script>", "line 2: it has a tag <script"),
        ('<a onclick="x()">', "“onclick”"),
        ('<a href="JavaScript:x">', "javascript"),
        ("{{ name | safe }}", "“safe”"),
        ("{% autoescape off %}", "“autoescape”"),
        ("{% load static %}", "“load”"),
        ('<img src="https://example.com/?t={{ thing }}">', "“src” with an address elsewhere"),
        ('<form action="//example.com/">', "“action” with an address elsewhere"),
        ('{% extends "base.html" %}', "“extends”"),
    ],
)
def test_what_a_page_cannot_hold(page, wrong):
    assert wrong.casefold() in " ".join(code.in_page(page)).casefold()


def test_what_a_page_can_hold():
    assert code.in_page('{% with one=two %}<a href="{{ one.href }}" data-popup>{{ one }}</a>{% endwith %}') == []


@pytest.mark.parametrize(
    "shown",
    [
        '<img src="https://example.com/?t=Emma">', "<img src=//example.com/>",
        "<img/src='&#104;ttps:/&#47;example.com'>",
        '<img alt="a > b" srcset="/a.webp 1x, https://example.com/b 2x">', '<i style="background:url(//example.com)">',
        '<i style="background:u\\72l(//example.com)">', '<button formaction="ht\ntps://example.com">',
        '<meta http-equiv="refresh" content="0">', '<svg><image href="/a"></svg>', '<b onclick="x()">',
        '<a href="/x" ping="https://example.com">', '<img src="/a',
    ],
)  # fmt: skip
def test_what_a_page_cannot_have_once_it_is_filled_in(shown):
    assert code.in_shown(shown)


def test_what_a_page_can_have_once_it_is_filled_in():
    """Also what people wrote, whatever that looks like."""
    assert not code.in_shown(
        '<a href="https://example.com/" title="src=//x on=1 once = 2">src=https://x &lt;script></a>'
        '<img alt="" src="/media/a.webp"><form method="post" action="/collections/1/">'
        '<i style="--wall:#123;width:5%">3 < 4</i><input hidden value="https://example.com">'
    )


def test_a_page_that_would_load_something_elsewhere_is_not_shown(robin, shelf, tmp_path, monkeypatch, shelfie, caplog):
    shelf.items.create(title="https://example.com/?Emma", added_by=shelf.owner)
    (shelfie.folder / "templates/notes.html").write_text('<img src="{{ things.0 }}">')
    page = robin.get(reverse("collection", args=[shelf.pk]) + "?view=notes")
    assert page.status_code == 200 and "example.com/?Emma" not in page.text and "leads out" in caplog.text


@pytest.mark.parametrize(
    ("change", "wrong"),
    [
        ({"permissions": {"prices": True}}, "“prices”, which isn't known"),
        ({"permissions": {"things": "delete"}}, "is one of read, change"),
        ({"permissions": {"places": 1}}, "is one of true"),
        ({"permissions": []}, "between braces"),
        ({"keeps": {"Note": {}}}, "small letters"),
        ({"keeps": {"list": {}}}, "used by HoardStuff itself"),
        ({"keeps": {"note": {"says": {"text": {"text": 0}}}}}, "has a length"),
        ({"keeps": {"note": {"parts": "main"}}}, "“parts” is a list"),
        ({"keeps": {"note": {"holds": True}}}, "has to ask for"),
        ({"keeps": {"note": {"most": 5000}}}, "up to 1000"),
        ({"keeps": {"note": {"open": ["text"]}}}, "“open” is a list"),
        ({"keeps": {"note": {"says": 5, "open": ["text"]}}}, "has a length"),
        ({"package": "p" * 31}, "2 to 30"),
        ({"code": "x"}, "“code” isn't known"),
        ({"scripts": {"page": ["a.js"]}}, "“scripts” can have"),
        ({"scripts": {"camera": ["../a.js"]}}, "a list of files"),
        ({"scripts": {"camera": "a.js"}}, "a list of files"),
        ({"scripts": {"camera": ["a.js"]}}, "has to ask for “camera”"),
        ({"fetches": {"list": {"address": "https://example.com/list"}}}, "needs: name, address"),
        ({"fetches": {"list": FILE | {"address": "http://example.com/list"}}}, "starts with https://"),
        ({"fetches": {"list": FILE | {"address": "https://me@example.com/list"}}}, "starts with https://"),
        ({"fetches": {"list": FILE | {"most": 10**6}}}, "“most” is a number up to"),
        ({"fetches": {"list": FILE | {"kept": 0}}}, "“kept” says how many times"),
        ({"sees": SEES}, "belong together"),
        ({"permissions": {"pictures": True}}, "belong together"),
        ({"sees": SEES | {"kept": True}}, "“kept” is how much"),
        ({"sees": SEES | {"models": {"small": SEES["models"]["small"]}}}, "has each of small"),
        ({"sees": SEES | {"pieces": SEES["pieces"] | {"address": "http://example.com/x"}}}, "“pieces” says where"),
        ({"sees": SEES | {"models": SEES["models"] | {"large": {"looks": {}, "reads": {}}}}}, "“large”: “looks”"),
        ({"sees": []}, "“sees” needs"),
    ],
)
def test_what_a_plugin_cannot_say(change, wrong):
    assert wrong in " ".join(checking.plugin_problems(SPEC | change))


def test_a_script_that_is_named_is_there(tmp_path):
    folder = write(tmp_path)
    (folder / "plugin.json").write_text(
        json.dumps(SPEC | {"permissions": {"camera": True}, "scripts": {"camera": ["a.js"]}, "fetches": {"list": FILE}})
    )
    with pytest.raises(checking.Problems, match=r"names files/a\.js"):
        checking.look(folder, "features")
    (folder / "files").mkdir()
    (folder / "files" / "a.js").write_text("1")
    checking.look(folder, "features")
    (folder / "files" / "a.html").write_text("<p>")
    with pytest.raises(checking.Problems, match=r"a\.html"):
        checking.look(folder, "features")


@pytest.mark.django_db
def test_a_browser_gets_the_files_of_a_plugin_and_nothing_else(client, people):
    camera = running.loaded()["card-scanning"]
    address = camera.file("camera.js")
    assert client.get(address).status_code == 302
    client.force_login(people["robin"])
    plain = client.get(address)
    packed = client.get(address, headers={"Accept-Encoding": "gzip"})
    assert plain["Content-Type"] == "text/javascript; charset=utf-8" and "immutable" in plain["Cache-Control"]
    assert gzip.decompress(packed.content) == plain.content == (camera.folder / "files/camera.js").read_bytes()
    mark = address.split("/")[-2]
    for wrong in (
        address.replace(mark, "0" * 12), address.replace("camera.js", "known.py"), address.replace("camera", "no"),
        address.replace("camera.js", "..%2Fplugin.json"), address.replace("card-scanning", "decks"),
    ):  # fmt: skip
        assert client.get(wrong).status_code == 404


def test_a_plugin_holds_only_its_own_kinds_of_files(tmp_path):
    folder = write(tmp_path)
    checking.look(folder, "features")
    (folder / "data.bin").write_bytes(b"x")
    with pytest.raises(checking.Problems, match=r"data\.bin"):
        checking.look(folder, "features")


def test_the_interface_has_what_it_says():
    assert code.interface() == set(features.__all__) and all(hasattr(features, name) for name in features.__all__)
    assert all(hasattr(features.forms, name) for name in code.FORMS)
    assert all(hasattr(features.np, name) for name in code.NUMPY)
    assert all(hasattr(features.np.linalg, name) for name in code.OF_LINALG)


def test_a_search_goes_by_other_names_than_those_of_kinds():
    keys = {facet.key for facet in facets.facets_of([])}
    assert {key for key in keys if "." not in key} <= {*plugin_checking.TAKEN}


def test_ours_ask_for_what_is_said_in_words():
    for package in packages.PLUGINS.values():
        asks = package.spec.get("permissions", {})
        downloads = len(package.spec.get("fetches", {})) + ("sees" in package.spec)
        more = len(package.spec.get("shows", ())) + ("jobs" in package.spec) + ("websites" in package.spec)
        assert len(asking.in_words(package.spec)) == max(1, len(asks) + downloads + more)


# ---- what it gets to do


def test_a_view_of_its_own(robin, shelf, shelfie):
    shelf.items.create(title="Emma <1>", added_by=shelf.owner)
    page = robin.get(reverse("collection", args=[shelf.pk]) + "?view=notes").text
    assert "<b>Emma &lt;1&gt;</b>" in page and ">Notes</a>" in page


def test_only_a_form_changes_something(robin, shelf, shelfie):
    page = reverse("plugin_page", args=[shelf.pk, "shelfie", "new/"])
    assert robin.get(page).status_code == 500 and not Bundle.objects.exists()
    assert robin.post(page).status_code == 302
    one = Bundle.objects.get()
    assert (one.plugin, one.kind, one.data, one.owner) == ("shelfie", "note", {"text": "Much longer than twe"}, None)
    assert str(one) == "First"  # its own way to call it fails


def test_a_fault_undoes_what_was_begun_and_shows_a_page(robin, shelf, shelfie, caplog):
    answer = robin.post(reverse("plugin_page", args=[shelf.pk, "shelfie", "both/"]))
    assert answer.status_code == 500 and b"has a fault" in answer.content and not Bundle.objects.exists()
    assert "half way" in caplog.text
    assert robin.get(reverse("collection", args=[shelf.pk])).status_code == 200


def test_what_it_did_not_ask_for_stays_shut(robin, shelf, shelfie, caplog):
    shelf.items.create(title="Emma", added_by=shelf.owner)
    assert robin.get(reverse("plugin_page", args=[shelf.pk, "shelfie", "lent/"])).status_code == 500
    assert "NotAsked" in caplog.text and "“loans”" in caplog.text


def test_it_never_leads_elsewhere_and_is_only_where_its_type_names_it(robin, shelf, shelfie, people):
    assert robin.get(reverse("plugin_page", args=[shelf.pk, "shelfie", "away/"])).status_code == 400
    assert robin.get(reverse("plugin_page", args=[shelf.pk, "decks", "new/"])).status_code == 404
    discs = Collection.objects.create(
        owner=people["robin"], name="Discs", type=CollectionType.objects.get(slug="music"), wall="plum"
    )
    assert robin.get(reverse("plugin_page", args=[discs.pk, "shelfie", "lent/"])).status_code == 404


def by_what_it_says(told):
    return told.title, tuple(sorted(told.data))


def looking(rf, shelf, person, *, form=True) -> Here:
    request = rf.post("/") if form else rf.get("/")
    request.user, shelf.role = person, shelf.role_of(person)
    return Here(request, shelf, running.loaded()["shelfie"])


def test_it_goes_over_only_what_the_person_can_see(rf, shelf, shelfie, people, monkeypatch):
    monkeypatch.setattr("hoardstuff.plugins.here._private_in", lambda shelf: {"secret"})
    data = {"pages": 5, "secret": "x"}
    robins, sams, hidden = (
        Collection.objects.create(owner=people[name], name="More", type=shelf.type) for name in ("robin", "sam", "sam")
    )
    sams.memberships.create(user=people["robin"], role="viewer")
    things = [each.items.create(title="Emma", data=data) for each in (shelf, robins, sams, hidden)]
    here = looking(rf, shelf, people["robin"])
    [(key, found)] = here.alike(by_what_it_says).items()
    assert key == ("Emma", ("pages",))
    assert {(one.n, one.here, one.mine) for one in found} == {
        (things[0].pk, True, True), (things[1].pk, False, True), (things[2].pk, False, False),
    }  # fmt: skip
    known = here.known(thing.pk for thing in things)
    assert set(known) == {thing.pk for thing in things[:3]}
    assert known[things[2].pk].data == {"pages": 5} and not known[things[2].pk].can_change


def test_a_search_tells_it_nothing_of_what_is_private(rf, shelf, shelfie, people):
    desk = Place.objects.create(user=people["robin"], name="Desk")
    shelf.items.create(title="Emma", notes="From Grandma", place=desk, added_by=shelf.owner)
    here = looking(rf, shelf, people["robin"])
    assert len(here.things("emma")) == 1 and not here.things("grandma") and not here.things("desk")


def test_a_place_is_only_a_name_to_it(rf, shelf, shelfie, people, monkeypatch):
    desk = Place.objects.create(user=people["robin"], name="Desk")
    monkeypatch.setitem(shelfie.spec["permissions"], "places", True)
    here = looking(rf, shelf, people["robin"])
    picked = here.place_field(None, empty="None").clean(str(desk.pk))
    bundle = here.start("note", "First", {}, place=picked)
    assert str(bundle.place) == "Desk" and not hasattr(bundle.place, "user")
    here.change(bundle, place=None)
    assert Bundle.objects.get().place is None and bundle.place is None
    here.change(bundle, place=picked)
    assert Bundle.objects.get().place == desk


def test_what_everyone_who_adds_things_can_change(rf, shelf, shelfie, people, monkeypatch):
    n = looking(rf, shelf, people["robin"]).start("note", "First", {"text": "Mine"}).n
    share = shelf.memberships.create(user=people["sam"], role="member")
    here = looking(rf, shelf, people["sam"])
    bundle = here.bundle("note", n)
    with pytest.raises(PermissionDenied):
        here.change(bundle, data={"text": "Theirs"})
    monkeypatch.setitem(
        running.loaded()["shelfie"].kinds, "note", replace(kinds.named("shelfie", "note"), open=("text",))
    )
    here.change(bundle, data={"text": "Theirs"})
    assert Bundle.objects.get().data == {"text": "Theirs"}
    with pytest.raises(PermissionDenied):
        here.change(bundle, name="Theirs")
    with pytest.raises(RuntimeError):
        (opened := looking(rf, shelf, people["sam"], form=False)).change(
            opened.bundle("note", n), data={"text": "Again"}
        )
    share.role = "viewer"
    share.save()
    with pytest.raises(PermissionDenied):
        (viewing := looking(rf, Collection.objects.get(pk=shelf.pk), people["sam"])).change(
            viewing.bundle("note", n), data={"text": "Again"}
        )


def test_an_empty_collection_has_what_a_plugin_offers(robin, shelf, shelfie, monkeypatch):
    offered = {"/collections/1/shelfie/new/": "Write <a note>", "//example.com/": "Elsewhere"}
    monkeypatch.setattr(running.loaded()["shelfie"].feature, "begin", lambda here: offered, raising=False)
    page = robin.get(reverse("collection", args=[shelf.pk])).text
    assert "Write &lt;a note&gt;" in page and "Elsewhere" not in page
    shelf.items.create(title="Emma")
    assert "Write &lt;" not in robin.get(reverse("collection", args=[shelf.pk])).text


def test_one_that_cannot_run_is_left_out(tmp_path, monkeypatch, caplog):
    folder = write(tmp_path, SPEC | {"package": "broken"}, "raise ValueError('not today')")
    monkeypatch.setitem(packages.PLUGINS, "broken", packages.Package(SPEC | {"package": "broken"}, {}, folder))
    _load_again(monkeypatch)
    assert "broken" not in running.loaded() and "decks" in running.loaded()
    assert "not today" in caplog.text and kinds.named("decks", "deck")
