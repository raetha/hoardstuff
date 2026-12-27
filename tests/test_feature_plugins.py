"""Plugins that add features: what their code can hold, what they get to do, and that a fault breaks nothing else."""

import json
from pathlib import Path

import pytest
from django.urls import reverse

from hoardstuff import packages
from hoardstuff.bundles import kinds
from hoardstuff.bundles.models import Bundle
from hoardstuff.inventory import facets
from hoardstuff.inventory.models import Collection, CollectionType
from hoardstuff.packages import checking, code, plugin_checking
from hoardstuff.plugins import asking, features, running

SPEC = {
    "format": 1, "package": "shelfie", "version": "1.0.0", "name": "Shelfie", "about": "Notes about books.",
    "permissions": {"things": "read"}, "keeps": {"note": {"says": {"text": {"text": 20}}}},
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


@pytest.fixture
def shelfie(tmp_path, monkeypatch):
    """A plugin that books have, on this server only."""
    folder = write(tmp_path)
    package = packages.Package(*checking.look(folder, "features"), folder)
    monkeypatch.setitem(packages.PLUGINS, "shelfie", package)
    monkeypatch.setitem(packages.about("books"), "plugins", {"shelfie": {}})
    running.loaded.cache_clear()
    yield package
    running.loaded.cache_clear()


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
        ("open('/data/key')", "“open”"),
        ("x = eval", "“eval”"),
        ("getattr(x, 'y')", "“getattr”"),
        ("thing._item", "“_item” is the business"),
        ("().__class__.__base__.__subclasses__()", "“__class__”"),
        ("def f(self):\n    return self.__class__", "“__class__”"),
        ("'{0.__class__}'.format(1)", "not with .format()"),
        ("x = str.format_map", "not with .format()"),
        ("class A:\n    def __getattribute__(self, name): ...", "“__getattribute__”"),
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
        ('{% extends "base.html" %}', "“extends”"),
    ],
)
def test_what_a_page_cannot_hold(page, wrong):
    assert wrong.casefold() in " ".join(code.in_page(page)).casefold()


def test_what_a_page_can_hold():
    assert code.in_page('{% with one=two %}<a href="{{ one.href }}" data-popup>{{ one }}</a>{% endwith %}') == []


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
        ({"package": "p" * 31}, "2 to 30"),
        ({"code": "x"}, "“code” isn't known"),
    ],
)
def test_what_a_plugin_cannot_say(change, wrong):
    assert wrong in " ".join(checking.plugin_problems(SPEC | change))


def test_a_plugin_holds_only_its_own_kinds_of_files(tmp_path):
    folder = write(tmp_path)
    checking.look(folder, "features")
    (folder / "data.bin").write_bytes(b"x")
    with pytest.raises(checking.Problems, match=r"data\.bin"):
        checking.look(folder, "features")


def test_the_interface_has_what_it_says():
    assert code.interface() == set(features.__all__) and all(hasattr(features, name) for name in features.__all__)
    assert all(hasattr(features.forms, name) for name in code.FORMS)


def test_a_search_goes_by_other_names_than_those_of_kinds():
    keys = {facet.key for facet in facets.facets_of([])}
    assert {key for key in keys if "." not in key} <= {*plugin_checking.TAKEN}


def test_ours_ask_for_what_is_said_in_words():
    for package in packages.PLUGINS.values():
        asks = package.spec.get("permissions", {})
        assert len(asking.in_words(package.spec)) == max(1, len(asks))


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


def test_one_that_cannot_run_is_left_out(tmp_path, monkeypatch, caplog):
    folder = write(tmp_path, SPEC | {"package": "broken"}, "raise ValueError('not today')")
    monkeypatch.setitem(packages.PLUGINS, "broken", packages.Package(SPEC | {"package": "broken"}, {}, folder))
    running.loaded.cache_clear()
    try:
        assert "broken" not in running.loaded() and "decks" in running.loaded()
        assert "not today" in caplog.text and kinds.named("decks", "deck")
    finally:
        running.loaded.cache_clear()
