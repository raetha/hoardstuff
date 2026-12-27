"""What someone hears who uses HoardStuff with a screen reader. scripts/check_pages.js looks at the finished pages."""

import re
from pathlib import Path

import pytest
from django.conf import settings
from django.test import Client
from django.urls import reverse

from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.lending.models import Loan

TEMPLATES = sorted(Path(settings.BASE_DIR, "hoardstuff").rglob("templates/**/*.html"))


def _tags(text: str, name: str) -> list[str]:
    """The opening tags of a kind, without what the template language puts between them."""
    return re.findall(rf"<{name}\b(?:\{{%.*?%\}}|\{{\{{.*?\}}\}}|[^>])*>", text, re.DOTALL)


@pytest.fixture
def games(people):
    kind = CollectionType.objects.get(slug="video-games")
    return Collection.objects.create(owner=people["robin"], name="Games", type=kind)


def test_a_spine_says_what_tells_it_from_others(robin, shelf, book):
    book.title, book.maker, book.published_on, book.data = "Dune", "Frank Herbert", None, {"format": "Paperback"}
    book.year = 1965
    book.save()
    page = robin.get(reverse("collection", args=[shelf.pk]), {"view": "shelf"}).text
    assert 'aria-label="Dune, Frank Herbert, Paperback, 1965"' in page
    assert re.search(r'<ul class="shelf">\s*<li><a class="spine', page)


def test_a_game_says_what_it_is_played_on(robin, games):
    game = Item.objects.create(collection=games, title="Hades", maker="Supergiant", data={"platform": "PlayStation 3"})
    address = reverse("collection", args=[games.pk])
    # In the order of the words that are seen, for people who say them.
    assert 'aria-label="Hades, PS3, Supergiant"' in robin.get(address, {"view": "shelf"}).text
    assert game.cover_words == "Hades, Supergiant, PS3"


def test_only_who_may_know_hears_that_it_is_lent(robin, shelf, book):
    Collection.objects.filter(pk=shelf.pk).update(public_token="a-link-to-look")
    Loan.objects.create(item=book, name="Jo")
    assert "Lent to Jo" in robin.get(reverse("collection", args=[shelf.pk]), {"view": "shelf"}).text
    seen = Client().get(reverse("public", args=["a-link-to-look"]), {"view": "shelf"}).text
    assert f'aria-label="{book.title}' in seen and "Lent" not in seen


@pytest.mark.parametrize("path", TEMPLATES, ids=lambda path: path.stem)
def test_templates(path):
    text = path.read_text()
    for table in _tags(text, "table"):
        assert "aria-label" in table, f"a table needs a name: {table}"
    # What is said in a place that was hidden until then isn't noticed.
    for tag in re.findall(r"<\w+[^>]*role=\"status\"[^>]*>", text):
        assert " hidden" not in tag, f"use speak() in app.js, or a place that is always there: {tag}"
    # A page that loads itself again makes a screen reader start over. app.js looks instead (data-fresh).
    for refresh in re.finditer(r'http-equiv="refresh"', text):
        before = text[: refresh.start()]
        assert before.count("<noscript>") > before.count("</noscript>"), "put the refresh in <noscript>"
