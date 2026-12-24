"""The pages that list where details come from, the steps to get a key, and the marks of services."""

import re
from pathlib import Path

import pytest
from django.urls import reverse
from markdown.extensions.toc import slugify

from hoardstuff import siteconfig
from hoardstuff.connections import sources
from hoardstuff.connections.models import Connection
from hoardstuff.plugins.loading import find, loaded
from hoardstuff.plugins.marks import service_mark

GUIDE = Path(__file__).resolve().parent.parent / "docs/guide/keys.md"


def _listed(kind=""):
    return {name: [source.plugin.key for source in found] for name, found in sources.sections(kind)}


def test_sources_are_under_the_type_they_are_for():
    parts = _listed()
    assert parts["Music"][0] == "musicbrainz" and "tmdb" in parts["DVDs & Blu-rays"]
    assert {"openlibrary", "wikidata", "upcitemdb"} <= set(parts["Several types"])
    assert list(parts)[-1] == "Several types"
    every = [key for keys in parts.values() for key in keys]
    assert len(every) == len(set(every))
    assert "goodreads" not in every  # it only reads a file


def test_one_type_has_its_own_sources_and_those_for_several():
    assert _listed("videogames") == {
        "Video games": ["igdb", "pricecharting"],
        "Several types": ["upcitemdb", "wikidata"],
    }
    assert _listed("coins") == {"Coins & banknotes": ["numista"]}
    chosen, kinds = sources.choices("nonsense")
    assert chosen == "" and "stamps" not in dict(kinds)


def test_every_key_has_steps_in_the_guide():
    headings = {slugify(name, "-") for name in re.findall(r"^## (.+)$", GUIDE.read_text(), re.MULTILINE)}
    links = [p.lookup_key.link for p in loaded().plugins.values() if p.lookup_key]
    links += [p.key_link for p in loaded().plugins.values() if p.key_link]
    assert links
    for link in links:
        page, _, part = link.partition("#")
        assert page == "https://raetha.github.io/hoardstuff/guide/keys.html" and part in headings, link


@pytest.mark.django_db
def test_saving_one_type_leaves_the_other_keys_alone(client, people):
    client.force_login(people["alex"])
    siteconfig.save("igdb_client_id", "twitch")
    siteconfig.save("refresh_days", "9")
    address = reverse("sources") + "?type=lego"
    page = client.get(address).text
    assert "Brickset" in page and "Rebrickable" in page and "No key needed" in page and "igdb_client_id" not in page
    assert "a key of their own" in page  # for BrickEconomy, which only takes a person's
    answer = client.post(address, {"brickset_key": "bricks", "igdb_client_id": "other", "refresh_days": "5"})
    assert answer["Location"] == address
    saved = siteconfig.values()
    assert (saved["brickset_key"], saved["igdb_client_id"], saved["refresh_days"]) == ("bricks", "twitch", "5")


@pytest.mark.django_db
def test_only_who_runs_the_server_sees_its_sources(client, people):
    client.force_login(people["robin"])
    assert client.get(reverse("sources")).status_code == 403


@pytest.mark.django_db
def test_a_person_sees_every_source_and_a_box_for_each_key(client, people, family):
    client.force_login(people["alex"])
    page = client.get(reverse("keys")).text
    assert "MusicBrainz" in page and 'id="me-tmdb"' in page and f'id="{family.pk}-tmdb"' in page
    assert 'id="me-numista"' in page and f'id="{family.pk}-numista"' not in page
    address = reverse("keys") + "?type=screen"
    answer = client.post(address, {"holder": "me", "service": "tmdb", "secret": "a key"})
    assert answer["Location"] == f"{address}#tmdb" and Connection.objects.get().secret == "a key"


PLUGIN = """
from hoardstuff.plugins import LookupKey, Plugin

class Shelfie(Plugin):
    key, name, about, kinds = "shelf-ie", "Shelfie", "Old books.", ("books",)
    lookup_key = LookupKey("Rare ones.", "https://shelfie.example/how")

    def search(self, words, kind, page=1):
        return []
"""


@pytest.mark.django_db
def test_a_plugin_that_someone_added_is_there_too(client, people, tmp_path, monkeypatch):
    (tmp_path / "shelfie.py").write_text(PLUGIN)
    found = find(tmp_path)
    monkeypatch.setattr("hoardstuff.plugins.loading.loaded", lambda: found)
    client.force_login(people["alex"])
    page = client.get(reverse("sources") + "?type=books").text
    assert "Shelfie" in page and "HOARDSTUFF_PLUGIN_SHELF_IE_KEY" in page and "https://shelfie.example/how" in page


def test_a_service_shows_its_icon_or_its_first_letter():
    assert 'fill="currentColor"' in service_mark("tmdb") and 'fill="#ba478f"' in service_mark("musicbrainz")
    assert service_mark("scryfall") == '<b class="mark" aria-hidden="true">S</b>'
