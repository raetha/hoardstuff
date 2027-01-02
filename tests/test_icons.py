"""The icon of each package: what one may hold, and where it shows."""

import json

import pytest
from django.urls import reverse

from hoardstuff import packages
from hoardstuff.inventory.models import CollectionType
from hoardstuff.market import listing
from hoardstuff.packages import checking, icons
from hoardstuff.plugins.loading import loaded
from hoardstuff.plugins.marks import type_mark

from .making_services import a_service

TOP = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
PLAIN = f'{TOP}<path d="M1 1h4v4z" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>'


def test_our_types_and_features_have_one():
    without = [
        one.key for one in packages.EVERY.values() if one.section in ("collections", "features") and not one.icon
    ]
    assert without == []


def test_what_an_icon_says(tmp_path):
    assert icons.read(tmp_path) == ()
    (tmp_path / "icon.svg").write_text(PLAIN)
    path = {"d": "M1 1h4v4z", "fill": "none", "stroke": "currentColor", "stroke-width": "1.5"}
    assert icons.read(tmp_path) == (path,)


@pytest.mark.parametrize(
    ("text", "why"),
    [
        (f"{TOP}<script>alert(1)</script></svg>", "only have paths"),
        (f'{TOP}<path d="M1 1z"><script/></path></svg>', "only have paths"),
        (f'{TOP}<path d="M1 1z" onclick="alert(1)"/></svg>', "can't have “onclick”"),
        (f'{TOP}<path d="M1 1z" fill="url(https://elsewhere.example/)"/></svg>', "can't be"),
        (f"{TOP}<path d='M1 1\"/>'/></svg>", "can't be|can't be read"),
        (f"{TOP}</svg>", "needs 1 to 16"),
        (PLAIN.replace("24 24", "48 48"), "has to start with"),
        (PLAIN.replace("<svg", '<svg onload="alert(1)"'), "has to start with"),
        (f'<!DOCTYPE svg [<!ENTITY a "b">]>{PLAIN}', "DOCTYPE"),
        (f"{TOP}<path", "can't be read"),
        (PLAIN + " " * icons.LARGEST, "larger"),
    ],
)
def test_what_an_icon_cannot_hold(tmp_path, text, why):
    (tmp_path / "icon.svg").write_text(text)
    with pytest.raises(ValueError, match=why):
        icons.read(tmp_path)


def test_a_package_with_a_wrong_icon_is_refused(tmp_path):
    folder = tmp_path / "harbour"
    folder.mkdir()
    (folder / "theme.json").write_bytes((packages.INCLUDED / "themes/harbour/theme.json").read_bytes())
    (folder / "icon.svg").write_text(PLAIN)
    with pytest.raises(checking.Problems, match="icon.svg can't be in a package"):  # a theme shows its colours
        checking.look(folder, "themes")
    folder = tmp_path / "books"
    folder.mkdir()
    (folder / "collection.json").write_bytes((packages.INCLUDED / "collections/books/collection.json").read_bytes())
    (folder / "icon.svg").write_text(f"{TOP}<image/></svg>")
    with pytest.raises(checking.Problems, match="icon.svg: it can only have paths"):
        checking.look(folder, "collections")


def test_a_service_that_someone_added_can_have_one(tmp_path, monkeypatch):
    code = """
from hoardstuff.plugins import Plugin


class One(Plugin):
    key, name, kinds = "one", "One", ("books",)
    search = lambda self, words, kind, page=1: []
"""
    monkeypatch.setitem(packages.SERVICES, "one", one := a_service(tmp_path, "one", code))
    (one.folder / "icon.svg").write_text(PLAIN)
    assert loaded.__wrapped__().plugins["one"].icon[0]["d"] == "M1 1h4v4z"


def test_marks_of_types(client, people):
    books = CollectionType.objects.get(slug="books", builtin=True)
    mine = CollectionType.objects.create(name="<Pens>", slug="pens", noun="pen", created_by=people["alex"])
    assert '<svg class="mark own"' in type_mark(books) and packages.EVERY["books"].icon[0]["d"] in type_mark(books)
    assert type_mark(mine) == '<b class="mark" aria-hidden="true">&lt;</b>'
    client.force_login(people["alex"])
    page = client.get(reverse("collection_new") + "?type=books").text
    assert type_mark(books) in page and f'value="{books.pk}" required checked' in page


def test_the_marketplace_shows_them_for_what_is_not_here(client, people, monkeypatch):
    client.force_login(people["alex"])
    harbour = json.loads((packages.INCLUDED / "themes/harbour/theme.json").read_text()) | {"package": "bay"}
    decks = packages.EVERY["decks"].spec | {"package": "piles", "name": "Piles"}
    version = (listing.Version("1.0.0", "", 1),)
    there = {
        "bay": listing.Listed("themes", harbour, version),
        "piles": listing.Listed("features", decks, version, ({"d": "M7 7h7v7z"},)),
    }
    monkeypatch.setattr(listing, "latest", lambda: listing.Listing(1, "", there))
    page = client.get(reverse("packages")).text
    assert '<path d="M7 7h7v7z"/>' in page
    assert f"--bar:light-dark({harbour['light']['bar']}," in page
    assert "A page in" in client.get(reverse("package", args=["bay"])).text
