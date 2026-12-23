import dataclasses
import sys
from pathlib import Path

import pytest
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.formats import date_format
from django.utils.translation import gettext_lazy

from hoardstuff import languages, mail, siteconfig
from hoardstuff.accounts import addresses
from hoardstuff.inventory import wording
from hoardstuff.inventory.models import CollectionType

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_words  # noqa: E402

NAMES = [("de", "Deutsch"), ("en", "English"), ("he", "עברית")]


@pytest.fixture
def translated(settings, monkeypatch):
    """A server with German and Hebrew, for which Django's own words have to do."""
    settings.LANGUAGES = NAMES
    option = dataclasses.replace(siteconfig.OPTIONS["language"], choices=tuple(NAMES))
    monkeypatch.setitem(siteconfig.OPTIONS, "language", option)


def _language(client, page="login") -> str:
    answer = client.get(reverse(page))
    assert f'<html lang="{answer.headers["Content-Language"]}"' in answer.text
    return answer.headers["Content-Language"]


def test_a_folder_with_a_translation_is_a_language(tmp_path):
    assert languages.found(tmp_path) == [("en", "English")]
    for name in ("de", "pt_BR", "xx"):
        (tmp_path / name / "LC_MESSAGES").mkdir(parents=True)
        (tmp_path / name / "LC_MESSAGES" / "django.mo").touch()
    (tmp_path / "fr" / "LC_MESSAGES").mkdir(parents=True)
    assert languages.found(tmp_path) == [
        ("de", "Deutsch"),
        ("en", "English"),
        ("pt-br", "Português Brasileiro"),
        ("xx", "Xx"),
    ]


def test_people_see_their_own_language_and_everyone_else_the_servers(client, people, translated):
    assert _language(client) == "en"
    client.force_login(people["alex"])
    client.post(reverse("settings"), {"language": "de"})
    assert siteconfig.get("language") == "de"
    assert _language(client, "account") == "de"
    assert "Same as this server (Deutsch)" in client.get(reverse("account")).text

    client.post(reverse("account"), {"name": "Alex", "language": "he", "theme": "library", "mode": "auto"})
    people["alex"].refresh_from_db()
    assert people["alex"].language == "he"
    assert _language(client, "account") == "he"
    assert 'dir="rtl"' in client.get(reverse("account")).text
    client.logout()
    assert _language(client) == "de"
    assert translation.get_language() == "en"  # nothing is left behind for the next request


def test_only_a_language_that_is_there_can_be_picked(client, people, translated):
    client.force_login(people["alex"])
    client.post(reverse("settings"), {"language": "xx"})
    assert siteconfig.get("language") == "en"
    answer = client.post(reverse("account"), {"name": "Alex", "language": "xx", "theme": "library", "mode": "auto"})
    assert answer.status_code == 200
    people["alex"].refresh_from_db()
    assert people["alex"].language == ""


def test_a_language_that_is_gone_falls_back(client, people, translated, monkeypatch):
    people["robin"].language = "fr"
    assert languages.of(people["robin"]) == "en"
    monkeypatch.setenv("HOARDSTUFF_LANGUAGE", "german")
    assert _language(client) == "en"
    client.force_login(people["alex"])
    assert client.get(reverse("account")).status_code == 200


def test_an_email_is_in_the_language_of_whoever_gets_it(outbox, people, translated, monkeypatch):
    used = []
    render = mail.render_to_string
    monkeypatch.setattr(
        mail, "render_to_string", lambda *given: used.append(translation.get_language()) or render(*given)
    )
    robin = people["robin"]
    robin.email, robin.new_email, robin.language = "robin@example.org", "new@example.org", "de"
    robin.save()
    with translation.override("he"):
        addresses.recover("robin", "192.0.2.1")
        addresses.ask(robin)
    mail.send("sam@example.org", "invite", person=people["sam"], link="https://hoard.example.org")
    assert used == ["de", "de", "en"]


def test_scripts_get_their_words(client, people, translated):
    page = client.get(reverse("login")).text
    assert "/words/" not in page
    siteconfig.save("language", "de")
    assert '<script src="/words/de.js" defer>' in client.get(reverse("login")).text
    words = client.get("/words/de.js")
    assert words.headers["Content-Type"].startswith("text/javascript") and "gettext" in words.text
    assert client.get("/words/xx.js").status_code == 404


def test_the_offline_copy_keeps_the_words_of_its_scripts(client, people, translated):
    client.force_login(people["alex"])
    assert not any("/words/" in name for name in client.get(reverse("offline_copy")).json()["files"])
    siteconfig.save("language", "de")
    assert "/words/de.js" in client.get(reverse("offline_copy")).json()["files"]


def test_scripts_get_their_words_before_there_is_an_account(client, db, translated):
    assert client.get("/words/de.js").status_code == 200


def test_text_is_marked_for_translation():
    assert check_words.check() == []


@pytest.mark.parametrize(
    ("page", "found"),
    [
        ('<p>{% translate "Your things" %} · {{ name }} 3</p>', []),
        ("<p>\n{% if a %}\nYour things{% endif %}</p>", [(3, "Your things")]),
        ('<input placeholder="Find it" class="wide">', [(1, "Find it")]),
        ("{% blocktranslate count n=n %}One thing{% plural %}{{ n }} things{% endblocktranslate %}", []),
        ("{# A note #}{% comment %}Another note{% endcomment %}<style>a { b: c }</style>", []),
        ('{% include "_field.html" with label="Name" %}', [(1, "Name")]),
        ('{% include "_field.html" with label=_("Name") %}', []),
    ],
)
def test_words_in_a_page_that_are_not_marked(page, found):
    assert check_words.in_template(page) == found


@pytest.mark.parametrize(
    ("code", "found"),
    [
        ('"""What this is for."""\nlog.info("Someone was here")', []),
        ('messages.success(request, "Saved.")', ["Saved."]),
        ('messages.success(request, _("Saved."))', []),
        ('Field(label="Name", key="name")', ["Name"]),
        ('x = "Pick one of these"', ["Pick one of these"]),
        ('x = "Pick one of these"  # not shown', []),
        ('_(f"Hello {name}")', ["f'Hello {name}': put values in after translating"]),
    ],
)
def test_words_in_code_that_are_not_marked(code, found):
    assert [words for _line, words in check_words.in_code(code)] == found


def test_words_in_a_script_that_are_not_marked():
    script = '// A note\na = gettext("Hold it still");\nb = "Hold it still";\n$("a b");'
    assert check_words.in_script(script) == [(3, "Hold it still")]


def test_words_of_a_type_are_translated_and_peoples_own_are_not(db, monkeypatch):
    monkeypatch.setattr(wording, "gettext", str.upper)
    books = CollectionType.objects.get(slug="books")
    assert wording.said(books.name) == "BOOKS" and wording.said("Paperback") == "PAPERBACK"
    assert wording.said("Fountain pens") == "Fountain pens" and wording.said("Save") == "Save"
    assert wording.said("") == wording.said(None) == ""


def test_things_are_counted_in_words(db):
    books = CollectionType.objects.get(slug="books")
    pens = CollectionType(name="Pens", noun="pen")
    assert [wording.counted(books, total) for total in (1, 2)] == ["1 book", "2 books"]
    assert [wording.counted(pens, total) for total in (0, 1)] == ["0 pens", "1 pen"]
    assert wording.one(books) == "a book" and wording.one(pens) == "a pen"


def test_a_warning_is_in_the_language_of_who_gets_it(client, people, translated, rf, monkeypatch):
    sent = {}
    monkeypatch.setattr(mail, "ready", lambda: True)
    monkeypatch.setattr(mail, "later", lambda send, to, template, **about: sent.update(about))
    request = rf.get("/")
    request.user = people["alex"]
    addresses.tell(request, people["robin"], gettext_lazy("%(name)s was added."), to="r@example.org", name="A key")
    with translation.override("de"):
        assert date_format(timezone.now(), "F") in str(sent["when"])
    assert str(sent["what"]) == "A key was added."
