"""Packages that bring their own translations: what is in the files, where they count, and how they are made."""

import json
import re
import shutil
import subprocess
import sys
from functools import cache
from pathlib import Path

import pytest
from django.urls import reverse
from django.utils import translation
from django.utils.translation import template as django_template

from hoardstuff import languages, packages
from hoardstuff.inventory import wording
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.packages import checking, po, texts
from hoardstuff.packages.__main__ import translate
from hoardstuff.plugins import loading, running, speaking

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_words  # noqa: E402

HEADER = 'msgid ""\nmsgstr "Plural-Forms: nplurals=2; plural=(n != 1);\\n"\n\n'
POLISH = (
    "Plural-Forms: nplurals=3; plural=(n==1 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);"
)  # fmt: skip


def _po(**said) -> str:
    return HEADER + "\n".join(f'msgid "{one}"\nmsgstr "{other}"\n' for one, other in said.items())


def _texts(*every) -> dict:
    return {text.key: text for text in every}


# ---- the files


def test_what_a_file_says():
    file = po.parse(
        '# by Sam\nmsgid ""\nmsgstr ""\n"Language: pl\\n"\n"' + POLISH + '\\n"\n\n'
        '#. In notes.html:3\n#, python-format\nmsgid "{n} book"\nmsgid_plural "{n} books"\n'
        'msgstr[0] "{n} książka"\nmsgstr[1] "{n} książki"\nmsgstr[2] "{n} książek"\n\n'
        'msgctxt "a month"\nmsgid "May"\nmsgstr "maj"\n'
        'msgid ""\n"Say \\"hello\\"\\n"\n"twice"\nmsgstr "Powiedz\\tdwa razy"\n\n'
        '#, fuzzy\n#| msgid "Older"\nmsgid "Old"\nmsgstr "Stary"\n\nmsgid "New"\nmsgstr ""\n\n'
        '#~ msgid "Gone"\n#~ msgstr "Nie ma"\n'
    )
    assert [entry.one for entry in file.gone] == ["Gone"] and [entry.unsure for entry in file.entries][-2:] == [
        True,
        False,
    ]
    every = [po.Text(one.one, one.many, one.context, in_code=False) for one in file.entries]
    catalog, wrong = po.catalog(file, _texts(*every))
    assert wrong == []
    assert [catalog.count("{n} book", n) for n in (1, 3, 5, 22)] == [
        "{n} książka", "{n} książki", "{n} książek", "{n} książki",
    ]  # fmt: skip
    assert catalog.get("May", "a month") == "maj" and catalog.get("May") == ""
    assert catalog.get('Say "hello"\ntwice') == "Powiedz\tdwa razy"
    assert catalog.get("Old") == catalog.get("New") == catalog.get("Gone") == ""  # people see English


@pytest.mark.parametrize(
    ("content", "says"),
    [
        ("{}", "line 1: it can't be read"),
        ('msgid "Books', "line 1: it can't be read"),
        ('"Books"', "belongs to nothing"),
        ('msgid "Books"\n', "no “msgstr”"),
        (r'msgid "\x41"', "isn't known"),
        ('msgid "a"\nmsgid_plural "b"\nmsgstr[1] "c"', "in order"),
    ],
)
def test_a_file_that_cannot_be_read(content, says):
    with pytest.raises(ValueError, match=re.escape(says)):
        po.parse(content)


@pytest.mark.parametrize(
    "rule",
    ["", "nplurals=2; plural=n;", "nplurals=2; plural=n%0;", "nplurals=2; plural=__import__;", "nplurals=9; plural=0;"],
)
def test_a_way_of_counting_that_does_not_work(rule):
    with pytest.raises(ValueError, match="how the language counts"):
        po.rule_of(f"Plural-Forms: {rule}\n")


PAGE = po.Text("%(n)s <b>things</b> at 5%%", in_page=True)


@pytest.mark.parametrize(
    ("text", "said", "wrong"),
    [
        (po.Text("Hello %(name)s"), "Hallo %(name)s", ""),
        (po.Text("Hello %(name)s"), "Hallo", "lost %(name)s"),
        (po.Text("Hello %(name)s"), "Hallo %(name)s %(key)s", "which the English doesn't"),
        (po.Text("Hello {name}"), "Hallo {nom}", "which the English doesn't"),
        (po.Text("%s of %d"), "%d von %s", "has to have %s %d"),
        (po.Text("Hello %(name)s"), "Hallo %(name)s, 5 % mehr", "write %%"),
        (po.Text("90% silver"), "90 % Silber", ""),
        (po.Text("90% silver", in_code=False), "90 %s", ""),
        (PAGE, "%(n)s <b>Dinge</b> zu 5 %%", ""),
        (PAGE, "%(n)s Dinge zu 5 %%", "the same tags"),
        (PAGE, "%(n)s <b onclick=x>Dinge</b> zu 5 %%", "the same tags"),
        (PAGE, "%(n)s <b>Dinge</b> <script zu 5 %%", "the same tags"),
        (po.Text("Notes", in_page=True), 'No" autofocus x="', "can't have a plain"),
        (po.Text("Notes"), "x" * 5000, "too long"),
    ],
)
def test_a_translation_that_would_break_a_page(text, said, wrong):
    found = po.wrong_with(text, said)
    assert wrong in found and bool(found) == bool(wrong)


def test_one_thing_needs_no_number():
    text = po.Text("%(n)s book", "%(n)s books")
    assert po.wrong_with(text, "ein Buch", counts=True) == ""
    assert "which the English doesn't" in po.wrong_with(text, "%(x)s Buch", counts=True)


@pytest.fixture
def books(tmp_path) -> Path:
    return shutil.copytree(packages.INCLUDED / "collections/books", tmp_path / "books")


def _in(folder: Path, content: str, name="de.po") -> Path:
    (folder / "locale").mkdir(exist_ok=True)
    (folder / "locale" / name).write_text(content)
    return folder


@pytest.mark.parametrize(
    ("content", "says"),
    [
        (_po(Shoes="Schuhe"), "“Shoes” isn't in the package"),
        (_po(Books="Bücher") + '\nmsgid "Books"\nmsgstr "Buch"\n', "“Books” is in there twice"),
        (HEADER + 'msgid "{n} book"\nmsgid_plural "{n} books"\nmsgstr[0] "{n} Buch"\n', "needs 2 “msgstr”"),
        (HEADER + 'msgid "{n} book"\nmsgstr "{n} Buch"\n', "isn't in the package"),
        (HEADER.replace("(n != 1)", "n") + 'msgid "{n} book"\nmsgid_plural "{n} books"\nmsgstr[0] ""\n', "counts"),
        ("nothing", "can't be read"),
    ],
)
def test_a_package_with_a_wrong_translation(books, content, says):
    with pytest.raises(checking.Problems, match=re.escape(says)):
        checking.look(_in(books, content), "collections")


# ---- what there is to translate


def test_the_texts_of_pages_are_those_that_django_looks_for():
    """Django asks for a text by exactly what is in a page, so a difference here would never be found."""
    pattern = re.compile(r"""(?:\b(?:n|p)?gettext|(?<!\w)_)\((.*?)\)(?=\s|$)""", re.DOTALL)
    for path in sorted((packages.INCLUDED / "features").glob("*/templates/*.html")):
        source = path.read_text(encoding="utf-8")
        theirs = django_template.templatize(source, origin=path.name)
        for _where, text in texts.in_page(source, path.name):
            for one in filter(None, (text.one, text.many)):
                assert repr(one)[1:-1] in theirs or one in theirs, f"{path}: {one}"
        assert len(texts.in_page(source, path.name)) == len(pattern.findall(theirs)), path


def test_the_texts_of_code_and_scripts():
    code = (
        "from hoardstuff.plugins.features import gettext_lazy as later\n"
        'a = _("One")\nb = later("Two")\nc = ngettext("%(n)s card", "%(n)s cards", 3)\nd = pgettext("month", "May")\n'
        "e = _(word)\n"
    )
    found = texts.in_code(code, "a.py")
    assert [(where, text.one, text.many, text.context) for where, text in found] == [
        ("a.py:2", "One", "", ""), ("a.py:3", "Two", "", ""), ("a.py:4", "%(n)s card", "%(n)s cards", ""),
        ("a.py:5", "May", "", "month"),
    ]  # fmt: skip
    script = "say(gettext('It\\'s here'));\nngettext(\"a\", \"b\", n); pgettext('x', 'y')"
    assert [(text.one, text.many, text.context) for _where, text in texts.in_script(script, "a.js")] == [
        ("It's here", "", ""), ("a", "b", ""), ("y", "", "x"),
    ]  # fmt: skip


def test_every_word_of_a_description_can_be_translated():
    """What a description says to people is marked in checking.py's own way, and nothing else counts as its words."""
    for package in packages.EVERY.values():
        found = texts.of(package.folder, package.spec, checking.SECTIONS[package.section])
        said = {text.one for text, _places in found.values()}
        assert package.words <= said and package.spec["name"] in said


def test_the_file_for_a_translator(books, capsys):
    assert translate([str(books)], ["de"]) == 0
    assert "0 of" in capsys.readouterr().out
    path = books / "locale/de.po"
    content = path.read_text()
    assert "nplurals=2; plural=(n != 1);" in content and "#. In collection.json" in content
    checking.look(books, "collections")  # an empty one does no harm

    content = content.replace('msgid "Books"\nmsgstr ""', 'msgid "Books"\nmsgstr "Bücher"')
    content = content.replace('msgid "a book"\nmsgstr ""', 'msgid "a book"\nmsgstr "ein Buch"')
    path.write_text("# By Sam\n" + content)
    spec = json.loads((books / "collection.json").read_text())
    (books / "collection.json").write_text(json.dumps(spec | {"one": "a book too"}))
    assert translate([str(books)], []) == 0  # those that are there
    found = {entry.one: entry for entry in po.read(path).entries}
    assert found["Books"].said == ["Bücher"] and not found["Books"].unsure
    assert found["a book too"].said == ["ein Buch"] and found["a book too"].unsure
    catalog = checking.look(books, "collections")[1]["de"]
    assert catalog.get("Books") == "Bücher" and catalog.get("a book too") == ""

    again = path.read_text()
    assert translate([str(books)], ["de"]) == 0 and path.read_text() == again
    path.write_text("nothing")
    assert translate([str(books)], ["de"]) == 1 and path.read_text() == "nothing"  # never written over


def test_the_command_in_the_guide(books):
    """With the code before the folder, and without one behind it."""
    command = [sys.executable, "-m", "hoardstuff.packages"]
    for given in (["--language", "pt-br", books], [books, "--language"], [books]):
        subprocess.run([*command, *given], cwd=ROOT, check=True, capture_output=True)
    assert "(n > 1)" in (books / "locale/pt-br.po").read_text()
    wrong = subprocess.run([*command, "--language", books, books], cwd=ROOT, capture_output=True, text=True)
    assert wrong.returncode and "isn't another language" in wrong.stderr


# ---- what people see


@pytest.fixture
def german(settings, monkeypatch):
    """A server with German."""
    settings.LANGUAGES = [("de", "Deutsch"), ("en", "English")]
    for kept in (wording._translated, wording._of_noun, wording._of_slug, wording._words):
        kept.cache_clear()
    yield
    for kept in (wording._translated, wording._of_noun, wording._of_slug, wording._words):
        kept.cache_clear()


def _package(folder: Path, section: str) -> packages.Package:
    return packages.Package(*checking.look(folder, section), folder)


def test_a_type_speaks_for_itself(books, db, monkeypatch, german):
    content = _po(Books="Bücher", Author="Autor")
    content += '\nmsgid "a book"\nmsgstr "ein Buch"\n'
    content += '\nmsgid "{n} book"\nmsgid_plural "{n} books"\nmsgstr[0] "{n} Buch"\nmsgstr[1] "{n} Bücher"\n'
    _in(books, content)
    monkeypatch.setattr(wording, "COLLECTIONS", [_package(books, "collections")])
    kind = CollectionType.objects.get(slug="books")
    with translation.override("de"):
        assert wording.said("Books", kind) == wording.said("Books") == "Bücher"
        assert wording.said("Pages", kind) == "Pages"
        assert [wording.counted(kind, total) for total in (0, 1)] == ["0 Bücher", "1 Buch"]
        assert wording.one(kind) == "ein Buch"
    with translation.override("de-at"):  # a kind of German uses German
        assert wording.said("Books", kind) == "Bücher"
    assert wording.said("Books", kind) == "Books" and wording.counted(kind, 2) == "2 books"


def test_the_same_word_differs_between_types(tmp_path, books, db, monkeypatch, german):
    stamps = shutil.copytree(packages.INCLUDED / "collections/stamps", tmp_path / "stamps")
    same = "Format"
    _in(books, _po(**{same: "von Büchern"})), _in(stamps, _po(**{same: "von Marken"}))
    monkeypatch.setattr(wording, "COLLECTIONS", [_package(books, "collections"), _package(stamps, "collections")])
    with translation.override("de"):
        for slug, said in (("books", "von Büchern"), ("stamps", "von Marken")):
            assert wording.said(same, CollectionType.objects.get(slug=slug)) == wording.said(same, slug) == said


SPEC = {
    "format": 1, "package": "shelfie", "version": "1.0.0", "name": "Shelfie", "about": "Notes about books.",
    "permissions": {"things": "read"}, "keeps": {"note": {"says": {"text": {"text": 20}}}},
}  # fmt: skip
CODE = """
from hoardstuff.plugins.features import Feature, Shown, _, gettext_lazy, ngettext, page


class {name}(Feature):
    views = {{"{key}": gettext_lazy("Notes")}}

    def view(self, here, key):
        return Shown("notes.html", {{"said": _("Save"), "many": ngettext("%(n)s note", "%(n)s notes", 2) % {{"n": 2}}}})
"""
NOTES = (
    "{{ said }}|{{ many }}|{% translate 'Save' %}|{% translate 'Cancel' %}|"
    "{% blocktranslate count n=3 %}{{ n }} note{% plural %}{{ n }} notes{% endblocktranslate %}"
)
SAYS = _po(Notes="Notizen", Save="Merken", Shelfie="Regalchen", Keep="Behalten") + (
    '\nmsgid "Notes about books."\nmsgstr "Notizen zu Büchern."\n'
    '\nmsgid "%(n)s note"\nmsgid_plural "%(n)s notes"\nmsgstr[0] "%(n)s Notiz"\nmsgstr[1] "%(n)s Notizen"\n'
)


def _plugin(folder: Path, name: str, says: str) -> packages.Package:
    folder = folder / name
    (folder / "templates").mkdir(parents=True)
    (folder / "files").mkdir()
    (folder / "plugin.json").write_text(json.dumps(SPEC | {"package": name, "name": name.title()}))
    (folder / "__init__.py").write_text(CODE.format(name=name.title(), key=name))
    (folder / "templates/notes.html").write_text(NOTES)
    (folder / "files/notes.js").write_text('say(gettext("Keep"));')
    return _package(_in(folder, says) if says else folder, "features")


@pytest.fixture
def two(tmp_path, monkeypatch, german):
    """Two plugins with the same words: one of them in German too."""
    for package in (_plugin(tmp_path, "shelfie", SAYS), _plugin(tmp_path, "other", "")):
        monkeypatch.setitem(packages.PLUGINS, package.key, package)
        monkeypatch.setitem(packages.about("books"), "plugins", {"shelfie": {}, "other": {}})
    monkeypatch.setattr(running, "loaded", cache(running.loaded.__wrapped__))
    monkeypatch.setattr(running, "_script_texts", cache(running._script_texts.__wrapped__))


def test_a_plugin_speaks_for_itself(client, people, two, monkeypatch):
    shelf = Collection.objects.create(
        owner=people["robin"], name="Study", type=CollectionType.objects.get(slug="books"), wall="plum"
    )
    Item.objects.create(collection=shelf, title="Dune")
    people["robin"].language = "de"
    people["robin"].save()
    client.force_login(people["robin"])
    page = client.get(reverse("collection", args=[shelf.pk]), {"view": "shelfie"}).text
    hoard = translation.trans_real.translation("de").gettext("Cancel")
    assert f"Merken|2 Notizen|Merken|{hoard}|3 Notizen" in page
    page = client.get(reverse("collection", args=[shelf.pk]), {"view": "other"}).text
    assert "Merken" not in page and "2 notes" in page
    assert str(running.loaded()["shelfie"].feature.views["shelfie"]) == "Notes"  # in English, outside that page
    people["robin"].language = "en"
    people["robin"].save()
    page = client.get(reverse("collection", args=[shelf.pk]), {"view": "shelfie"}).text
    assert "Save|2 notes|Save|Cancel|3 notes" in page


def test_the_scripts_of_a_plugin_too(client, people, two):
    assert '"Keep": "Behalten"' in client.get("/words/de.js").text
    assert "Behalten" not in client.get("/words/en.js").text


def test_a_page_inside_a_plugins_is_hoardstuffs(two):
    words = running.loaded()["shelfie"].words
    with translation.override("de"), words.first():
        assert translation.gettext("Save") == "Merken"
        with speaking.ours():
            assert translation.gettext("Save") != "Merken"
        assert translation.gettext("Save") == "Merken"
        assert translation.get_language() == "de"
    assert translation.gettext("Save") == "Save"


def test_a_service_speaks_for_itself(tmp_path, german):
    """A service's own text is its package's, and the same text in HoardStuff's catalogue never is."""
    folder = shutil.copytree(packages.INCLUDED / "services/tmdb", tmp_path / "tmdb")
    words = [
        text.one for _where, text in texts.in_code((folder / "__init__.py").read_text(), "") if "%" not in text.one
    ]
    _in(folder, HEADER + po.written(po.Entry(words[0], said=["Auf Deutsch"])))
    package = _package(folder, "services")
    with speaking.loading(package):
        mark = speaking.mark("gettext_lazy")
    later = mark(words[0])
    with translation.override("de"):
        assert str(later) == "Auf Deutsch" and translation.gettext(words[0]) != "Auf Deutsch"
    assert str(later) == words[0]
    assert loading.in_module(loading.load(folder, "trial", package))


def test_numbers_in_scripts_go_by_the_languages_rule():
    assert languages._numbers("(n != 1)") == [1, 0]
    assert languages._numbers(None) == [1, 0]
    assert languages._numbers(POLISH.partition("plural=")[2].rstrip(";")) == [1, 2, 0]


# ---- trying it


def test_the_made_up_language(tmp_path, monkeypatch):
    import made_up_language

    assert made_up_language._marked("Books", "⟦⟧") == "⟦Books⟧"
    monkeypatch.setattr(made_up_language, "LOCALE", tmp_path / "xx")
    made_up_language._ours()
    found = translation.trans_real.gettext_module.GNUTranslations((tmp_path / "xx/LC_MESSAGES/django.mo").open("rb"))
    assert found.gettext("Save") == "⟦Save⟧"


def test_words_of_a_package_that_are_not_marked(tmp_path):
    folder = _plugin(tmp_path, "shelfie", "").folder
    assert check_words.check(folder) == []
    (folder / "templates/notes.html").write_text("<p>Your notes</p>")
    assert len(check_words.check(folder)) == 1
