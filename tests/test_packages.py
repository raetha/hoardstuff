"""Types as packages: what one can say, and that nothing else gets in."""

import json
import re
import shutil
import sys
from pathlib import Path

import pytest
from django.utils import translation

from hoardstuff import packages
from hoardstuff.importing import spreadsheet
from hoardstuff.inventory import features, wording
from hoardstuff.inventory.models import CollectionType
from hoardstuff.packages import checking
from hoardstuff.packages.__main__ import main
from hoardstuff.tracking.models import WORDS

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import get_packages  # noqa: E402

NAME = checking.SECTIONS["collections"]
BOOKS = packages.INCLUDED / "collections" / "books"


PAGES = {"sum": "pages", "label": "Pages in all", "largest": "The longest", "says": "{n} pages"}


SHOP = {"name": "A", "url": "https://a.example/search?q={q}"}


def _books(**changes) -> dict:
    return json.loads((BOOKS / NAME).read_text()) | changes


def test_ours_are_as_the_marketplace_has_them():
    about = json.loads((packages.INCLUDED / "from.json").read_text())
    assert about["files"] == get_packages._files(), "run scripts/get_packages.py instead"


def test_the_check_knows_what_the_app_does():
    assert set(checking.SHAPE) == set(CollectionType.Shape.values)
    assert set(checking.VIEW) == set(CollectionType.View.values)
    assert set(checking.CHOICES["progress"]) == set(WORDS)
    assert set(features.PLAIN_SEARCH) <= set(checking.SEARCHED)
    lookups = {package.lookup for package in packages.COLLECTIONS}
    assert len(lookups) == len(packages.COLLECTIONS)
    # One with a name of its own needs no change to the database: nothing looks it up.
    assert all(CollectionType(lookup=own).by_hand for own in lookups - set(CollectionType.Lookup.values))
    for name, longest in (("name", 60), ("noun", 30), ("maker_label", 30), ("additions", 40)):
        assert CollectionType._meta.get_field(name).max_length >= longest


@pytest.mark.parametrize(
    ("changes", "says"),
    [
        ({"format": 2}, "“format” has to be 1"),
        ({"format": True}, "“format” has to be 1"),
        ({"script": "x"}, "“script” isn't known"),
        ({"name": ""}, "“name” has to be a text"),
        ({"name": "Two\nlines"}, "line break"),
        ({"noun": "b" * 31}, "longer than 30"),
        ({"package": "../books"}, "small letters"),
        ({"version": "1.0"}, "three numbers"),
        ({"counted": ["a book", "{n} books"]}, "with {n}"),
        ({"shape": "ball"}, "“shape” is one of"),
        ({"sections": "data.condition"}, "“sections” is maker"),
        ({"sections": ["maker"]}, "“sections” is maker"),
        ({"features": {"flying": True}}, "no feature “flying”"),
        ({"features": {"flat": True}}, "no feature “flat”"),
        ({"features": {"one_card": 1}}, "true or false"),
        ({"features": {"progress": "eaten"}}, "is one of: read"),
        ({"features": {"progress": ["read"]}}, "is one of: read"),
        ({"features": {"found_by": {"title": ["title"]}}}, "“found_by” says"),
        ({"fields": {}}, "“fields” has to be a list"),
        ({"fields": [7]}, "Field 1 has to be"),
        ({"fields": [{"key": "my-own", "label": "Own", "kind": "text"}]}, "small letters, digits and _"),
        ({"fields": [{"key": "a", "label": "A", "kind": ["text"]}]}, "needs a kind"),
        ({"fields": [{"key": "a", "label": "A", "kind": "choice"}]}, "needs options"),
        (
            {"fields": [{"key": "a", "label": "A", "kind": "number", "subject": True}]},
            "of the kind text, list, choice",
        ),
        (
            {"fields": [{"key": "a", "label": "A", "kind": "text", "options": ["B"]}]},
            "only for a field of the kind choice",
        ),
        (
            {"fields": [{"key": "a", "label": "A", "kind": "text", "only": ["B"]}]},
            "isn't an option of the field “format”",
        ),
        ({"fields": [{"key": "a", "label": "A", "kind": "text"}] * 2}, "the same key"),
        ({"fields": [{"key": "a", "label": "A", "kind": "number", "upto": ["b"]}]}, "goes up to"),
        ({"fields": [{"key": "a", "label": "A", "kind": "text", "work": False}]}, "can only be true"),
        ({"fields": [{"key": "a", "label": "A", "kind": "text", "run": "x"}]}, "“run”, which isn't known"),
        ({"asks": {"colour": "Colour"}}, "“asks” can have"),
        ({"asks": {"title": 3}}, "a name that can't be one"),
        ({"called": {"pages": ["length"]}}, "“called” can have"),
        ({"called": {"title": "name"}}, "a list of short texts"),
        ({"schema": {"types": ["Book"]}}, "“types”, which is a list, and “names”"),
        ({"schema": {"types": [["Book"]], "names": {}}}, "a name that can't be one"),
        ({"schema": {"types": ["Book"], "names": {"pages": "@id"}}}, "a name that can't be one"),
        ({"shop_words": ["colour"]}, "is a list of some of"),
        ({"shops": {}}, "a list of at most 8"),
        ({"shops": ["A"]}, "needs a name"),
        ({"shops": [{"name": "A"}]}, "either “url” or “by_country”"),
        ({"shops": [SHOP | {"by_country": {"com": SHOP["url"]}}]}, "either “url” or “by_country”"),
        ({"shops": [SHOP | {"url": "javascript:alert({q})"}]}, "starts with https://"),
        ({"shops": [SHOP | {"url": "https://{q}.example/"}]}, "starts with https://"),
        ({"shops": [SHOP | {"url": "https://me@a.example/{q}"}]}, "starts with https://"),
        ({"shops": [{"name": "A", "by_country": {"moon": SHOP["url"]}}]}, "for some of: com"),
        ({"shops": [SHOP | {"only": {"data.weight": ["1"]}}]}, "“only” is about one of"),
        ({"shops": [SHOP | {"only": {"data.format": "Ebook"}}]}, "a list of short texts"),
        ({"statistics": {"page": []}}, "can have “facts” and “charts”"),
        ({"statistics": {"facts": {}}}, "have to be lists"),
        ({"statistics": {"facts": [{"sum": "format"}]}}, "the key of a number"),
        ({"statistics": {"facts": [{"sum": ["pages"]}]}}, "the key of a number"),
        ({"statistics": {"facts": [PAGES | {"says": "pages"}]}}, "has to have {n}"),
        ({"statistics": {"facts": [PAGES | {"per": 0}]}}, "“per” has to be"),
        ({"statistics": {"facts": [PAGES | {"run": "x"}]}}, "“run”, which isn't known"),
        ({"statistics": {"charts": ["count"]}}, "is one of: count"),
        ({"statistics": {"charts": [{"count": "maker", "add": "pages"}]}}, "is one of: count"),
        ({"statistics": {"charts": [{"count": "data.pages"}]}}, "is about one of"),
        ({"statistics": {"charts": [{"count": ["maker"]}]}}, "is about one of"),
        ({"statistics": {"charts": [{"count": "maker", "most": 1000}]}}, "up to 30"),
        ({"statistics": {"charts": [{"add": "pages", "label": "Pages"}]}}, "“by” is one of"),
        ({"statistics": {"charts": [{"spread": "pages", "from": [1, 1], "label": "Size"}]}}, "each higher than"),
        ({"statistics": {"charts": [{"spread": "pages", "from": 7, "label": "Size"}]}}, "each higher than"),
        ({"statistics": {"charts": [{"years": 1999}]}}, "“years” has to be a text"),
    ],
)
def test_what_is_wrong_is_said(changes, says):
    assert says in "\n".join(checking.problems(_books(**changes)))


@pytest.mark.parametrize("spec", [None, [], "books", 3, {}, {"format": 1}])
def test_something_else_entirely(spec):
    assert checking.problems(spec)


@pytest.fixture
def books(tmp_path) -> Path:
    return shutil.copytree(BOOKS, tmp_path / "books")


@pytest.mark.parametrize("name", ["run.py", "locale/de.txt", "locale/deep/de.json", ".git/config"])
def test_only_descriptions_are_let_in(books, name):
    (books / name).parent.mkdir(parents=True, exist_ok=True)
    (books / name).write_text("{}")
    with pytest.raises(checking.Problems, match="can't be in a package"):
        checking.look(books, "collections")


def test_a_link_to_another_file_is_not_followed(books, tmp_path):
    (tmp_path / "secret").write_text("{}")
    (books / "README.md").symlink_to(tmp_path / "secret")
    with pytest.raises(checking.Problems, match=r"README\.md can't be"):
        checking.look(books, "collections")


@pytest.mark.parametrize(
    ("text", "says"),
    [
        ('{"format": 1, "format": 1}', "in there twice"),
        ('{"format": NaN}', "isn't a number"),
        ("[" * 100_000, "can't be read"),
        (" " * (checking.LARGEST + 1), "larger than"),
        ("\udcff", "can't be read"),
    ],
)
def test_a_file_that_can_not_be_read(books, text, says):
    (books / NAME).write_text(text, errors="surrogateescape")
    with pytest.raises(checking.Problems, match=says):
        checking.look(books, "collections")


def test_the_folder_has_the_name_of_the_package(books):
    with pytest.raises(checking.Problems, match="is called novels"):
        checking.look(books.rename(books.parent / "novels"), "collections")


GERMAN = {
    "words": {"Books": "Bücher", "Author": "Autor", "a book": "ein Buch"},
    "counted": ["{n} Buch", "{n} Bücher"],
    "plural": "nplurals=2; plural=(n != 1);",
}


@pytest.mark.parametrize(
    ("changes", "says"),
    [
        ({"words": {"Shoes": "Schuhe"}}, "“Shoes” isn't in the package"),
        ({"words": {"Books": 3}}, "a text for each"),
        ({"code": "x"}, "it can have"),
        ({"counted": ["{n} Bücher"]}, "as many texts"),
        ({"plural": "nplurals=2; plural=n;"}, "as many texts"),
        ({"plural": "nplurals=2; plural=n%0;"}, "as many texts"),
        ({"plural": "nplurals=2; plural=__import__;"}, "as many texts"),
        ({"plural": None}, "as many texts"),
    ],
)
def test_a_translation_that_is_wrong(books, changes, says):
    (books / "locale").mkdir()
    (books / "locale" / "de.json").write_text(json.dumps(GERMAN | changes))
    with pytest.raises(checking.Problems, match=re.escape(says)):
        checking.look(books, "collections")


def test_a_package_brings_its_own_translations(books, db, monkeypatch):
    (books / "locale").mkdir()
    (books / "locale" / "de.json").write_text(json.dumps(GERMAN))
    monkeypatch.setattr(wording, "COLLECTIONS", [packages.Package(*checking.look(books, "collections"))])
    for kept in (wording._translated, wording._of_noun, wording._words):
        kept.cache_clear()
    kind = CollectionType.objects.get(slug="books")
    try:
        with translation.override("de"):
            assert wording.said("Books") == "Bücher" and wording.said("Pages") == "Pages"
            assert [wording.counted(kind, total) for total in (0, 1)] == ["0 Bücher", "1 Buch"]
            assert wording.one(kind) == "ein Buch"
        assert wording.said("Books") == "Books" and wording.counted(kind, 2) == "2 books"
    finally:
        for kept in (wording._translated, wording._of_noun, wording._words):
            kept.cache_clear()


def test_the_command_says_which_are_fine(books, capsys):
    assert main([str(books)]) == 0 and "books 1.0.1 is fine." in capsys.readouterr().out
    (books / NAME).write_text(json.dumps(_books(version="new")))
    assert main([str(books)]) == 1 and "three numbers" in capsys.readouterr().out
    assert main([str(packages.INCLUDED)]) == 0


def test_a_type_can_name_a_plugin_that_we_do_not_have(books, tmp_path, capsys):
    (books / NAME).write_text(json.dumps(_books(plugins={"reading-club": {"weeks": 4}})))
    assert main([str(books)]) == 0
    whole = tmp_path / "market"
    shutil.copytree(books, whole / "collections" / "books")
    assert main([str(whole)]) == 0
    (whole / "features" / "decks").mkdir(parents=True)  # among plugins, it is most likely a mistake
    assert main([str(whole)]) == 1 and "no plugin “reading-club” beside it" in capsys.readouterr().out


def test_another_type_never_speaks_for_ours():
    manga = packages.Package(_books(package="manga", features={"progress": "watched"}), origin="signed")
    books = packages.Package(_books(version="9.0.0"), origin="signed")  # ours, updated
    for types in ([books, manga], [manga, books]):
        assert packages._by_lookup(types)["books"]["package"] == "books"


@pytest.mark.parametrize("lookup", [{}, {"lookup": "none"}, {"lookup": "barcode"}])
def test_what_many_types_share_says_nothing_about_them_all(lookup):
    spec = _books(**lookup)
    if not lookup:
        del spec["lookup"]
    assert "a name of its own" in "\n".join(checking.problems(spec))
    assert not packages._by_lookup([packages.Package(spec)])


def test_a_type_with_a_lookup_of_its_own_is_filled_in_by_hand(db):
    assert CollectionType(lookup="teapots").by_hand and not CollectionType(lookup="books").by_hand


def test_other_names_of_columns_stay_out_of_the_database():
    spec = next(spec for spec in packages.about("books")["fields"] if spec["key"] == "pages")
    assert spec["called"] and not any("called" in field for one in packages.COLLECTIONS for field in one.row["fields"])


def test_what_a_package_knows_of_a_common_column_is_known(db):
    assert set(checking.COMMON) == set(spreadsheet.NAMES)


# ---- themes


def _harbour(**changes) -> dict:
    spec = json.loads(json.dumps(packages.THEMES["harbour"].spec))
    for mode in ("light", "dark"):
        spec[mode] |= changes.pop(mode, {})
    return spec | changes


@pytest.mark.parametrize(
    ("changes", "says"),
    [
        ({"dark": {"glow": "#ffffff"}}, "each of these colours, and no others"),
        ({"light": {"bg": "red"}}, "looks like #1f1428"),
        ({"light": {"bg": "#ffffff;x:url(//evil.example)"}}, "looks like #1f1428"),
        ({"light": {"bg": None}}, "looks like #1f1428"),
        ({"light": {"soft": "#cccccc"}}, "soft on bg is hard to read"),
        ({"css": "body {}"}, "“css” isn't known"),
        ({"version": 1}, "three numbers"),
    ],
)
def test_what_is_wrong_with_a_theme(changes, says):
    assert checking.theme_problems(_harbour()) == []
    assert says in "\n".join(checking.theme_problems(_harbour(**changes)))


def test_a_theme_is_translated_but_counts_nothing(tmp_path):
    folder = shutil.copytree(packages.INCLUDED / "themes" / "harbour", tmp_path / "harbour")
    (folder / "locale").mkdir()
    (folder / "locale" / "de.json").write_text(json.dumps({"words": {"Harbour": "Hafen"}}))
    assert checking.look(folder, "themes")[1] == {"de": {"words": {"Harbour": "Hafen"}}}
    (folder / "locale" / "de.json").write_text(json.dumps(GERMAN | {"words": {}}))
    with pytest.raises(checking.Problems, match="as many texts"):
        checking.look(folder, "themes")
