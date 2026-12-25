"""Discogs' answers here follow its documentation, cut down to what is read."""

import json
from decimal import Decimal
from urllib.parse import unquote

import pytest
import requests
from django.utils import timezone

from hoardstuff import connections, lookup, siteconfig
from hoardstuff.connections.models import Connection
from hoardstuff.importing import filling
from hoardstuff.importing.models import Unfilled
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.lookup import Words
from hoardstuff.plugins import web as plugins_web
from hoardstuff.plugins.included import discogs
from hoardstuff.tracking import syncing
from hoardstuff.tracking.models import Link, OutsideId, Personal, Synced

from .conftest import Answer

BARCODE = "5016958011338"
LISTED = {
    "id": 2345, "type": "release", "title": "Björk - Homogenic", "year": "1997", "country": "UK", "catno": "TPLP71",
    "format": ["Vinyl", "LP", "Album", "Reissue"], "label": ["One Little Indian", "Mother"], "barcode": [BARCODE],
    "cover_image": "https://i.discogs.com/signed.jpg", "uri": "/release/2345-Bjork-Homogenic",
}  # fmt: skip
RELEASE = {
    "id": 2345, "title": "Homogenic", "year": 1997, "country": "UK",
    "artists": [{"name": "Björk (2)", "anv": "", "join": "&"}, {"name": "Someone", "anv": "Some One*", "join": ""}],
    "labels": [{"name": "One Little Indian", "catno": "TPLP71"}],
    "formats": [
        {"name": "Box Set", "qty": "1", "descriptions": []},
        {"name": "Vinyl", "qty": "2", "descriptions": ["LP", "Album", "Reissue"], "text": "Red"},
    ],
    "genres": ["Electronic"], "styles": ["Trip Hop"],
    "identifiers": [{"type": "Matrix / Runout", "value": "X"}, {"type": "Barcode", "value": "5 016958 011338"}],
    "tracklist": [
        {"type_": "track", "position": "A1", "title": "Hunter", "duration": "4:15"},
        {"type_": "index", "position": "", "title": "Suite", "duration": "",
         "sub_tracks": [{"position": "A2.a", "title": "Joga", "duration": ""}]},
    ],
    "images": [{"uri": "https://i.discogs.com/signed.jpg"}],
}  # fmt: skip
CREDIT = "Data provided by Discogs."


@pytest.fixture
def records(people):
    return Collection.objects.create(
        owner=people["robin"], name="Records", type=CollectionType.objects.get(slug="music")
    )


@pytest.fixture
def key(db):
    siteconfig.save("discogs_client_id", "app")
    siteconfig.save("discogs_client_secret", "hush")


# ---- looking things up


@pytest.fixture
def source(key, web):
    web.answers["api.discogs.com/database/search"] = {"results": [LISTED]}
    web.answers["api.discogs.com/releases/2345"] = RELEASE
    web.answers["musicbrainz.org/ws/2/url"] = {"relations": [{"type": "discogs", "release": {"id": "mb-1"}}]}
    web.answers["musicbrainz.org/ws/2/release"] = {"releases": []}
    return web


def test_a_barcode_musicbrainz_does_not_have(source):
    result = lookup.find("music", BARCODE)
    assert result.certain
    first = result.candidates[0]
    assert (first.title, first.maker, first.year, first.identifier) == ("Homogenic", "Björk", 1997, BARCODE)
    assert not first.pictures  # Discogs' own may not be kept
    found = lookup.enrich(first)
    assert (found.maker, found.identifier, found.exact) == ("Björk & Some One", BARCODE, True)
    assert found.data == {
        "format": "LP", "edition": "Reissue, Red", "label": "One Little Indian", "catalogue_number": "TPLP71",
        "discs": 2, "country": "UK", "genre": ["Electronic", "Trip Hop"],
        "tracks": "A1. Hunter (4:15)\nSuite\nA2.a. Joga",
    }  # fmt: skip
    assert found.cover_url == "https://coverartarchive.org/release/mb-1/front-500"
    asked = {address.partition("?")[0]: headers for address, headers in source.asked}
    assert asked["https://api.discogs.com/releases/2345"]["Authorization"] == "Discogs key=app, secret=hush"


def test_without_a_key_it_is_not_asked(db, web):
    assert not lookup.find("music", Words("homogenic")).others and not lookup.ready("discogs")
    with pytest.raises(lookup.SourceError, match="needs a key"):
        lookup.again("discogs", "2345", "music")
    assert not any("discogs" in url for url, _ in web.asked)


def test_a_linked_token_looks_things_up_for_its_own_person(people, web):
    web.answers["api.discogs.com/releases/2345"] = RELEASE
    Connection.objects.create(service="discogs-collection", user=people["robin"], secret="tok")
    with connections.asking_as(people["sam"]):
        assert not lookup.ready("discogs")
    with connections.asking_as(people["robin"]):
        assert lookup.again("discogs", "2345", "music").title == "Homogenic"
    assert web.asked[0][1]["Authorization"] == "Discogs token=tok"


def test_a_search_offers_discogs_beside_musicbrainz(client, people, records, source):
    source.answers["musicbrainz.org/ws/2/release"] = {"releases": [{"id": "mb-2", "title": "Homogenic Live"}]}
    client.force_login(people["robin"])
    page = f"/collections/{records.pk}/add/"
    seen = client.get(page, {"q": "homogenic", "page": "1"}).text
    assert "Homogenic Live" in seen and "Search Discogs too" in seen and "from=discogs" in seen
    seen = client.get(page, {"q": "homogenic", "from": "discogs"}).text
    assert "Homogenic Live" not in seen and "Search Discogs too" not in seen
    assert f'<a target="_blank" href="https://www.discogs.com/release/2345" rel="noreferrer">{CREDIT}</a>' in seen


def test_an_answer_is_not_kept_longer_than_its_terms_allow(source, monkeypatch):
    kept = []
    monkeypatch.setattr("hoardstuff.lookup.http.cache.set", lambda key, value, seconds: kept.append(seconds))
    lookup.find("music", Words(maker="björk", title="homogenic"), source="discogs")
    assert kept == [6 * 60 * 60]


# ---- someone's collection


class There:
    """A collection at Discogs."""

    def __init__(self):
        self.copies, self.sent, self.auth, self.gone = [], [], set(), set()
        self.search = [LISTED]

    def have(self, release, folder=1, rating=0, title="Homogenic", notes=()):
        self.copies.append({
            "id": release, "instance_id": 900 + len(self.copies), "folder_id": folder, "rating": rating,
            "notes": [{"field_id": number, "value": value} for number, value in notes],
            "basic_information": {**RELEASE, "id": release, "title": title},
        })  # fmt: skip

    def request(self, method, url, json=None, params=None, headers=None, **_):
        assert url.startswith("https://api.discogs.com/")
        self.auth.add(headers["Authorization"].partition(",")[0])
        what = url.removeprefix("https://api.discogs.com/")
        if what == "oauth/identity":
            return Answer({"id": 1, "username": "robin-d"})
        if what == "database/search":
            return Answer({"results": self.search})
        what = what.removeprefix("users/robin-d/collection/").split("/")
        if method == "POST":
            self.sent.append(("/".join(what), json))
            if "instances" in what:
                next(one for one in self.copies if one["instance_id"] == int(what[-1]))["rating"] = json["rating"]
                return Answer(b"", 204)
            if int(what[-1]) in self.gone:
                return Answer({"message": "Release not found."}, 404)
            self.have(int(what[-1]), int(what[1]))
            return Answer({"instance_id": self.copies[-1]["instance_id"]}, 201)
        match what:
            case ["folders"]:
                names = {0: "All", 1: "Uncategorized", 5: "Jazz", 7: "Attic"}
                return Answer({"folders": [{"id": number, "name": name} for number, name in names.items()]})
            case ["fields"]:
                names = {1: "Media Condition", 2: "Sleeve Condition", 3: "Notes"}
                return Answer({"fields": [{"id": number, "name": name} for number, name in names.items()]})
            case ["releases", number]:
                return Answer({"releases": [one for one in self.copies if one["id"] == int(number)]})
        size, page = 2, params["page"]
        pages = {"pages": max(1, -(-len(self.copies) // size)), "page": page}
        return Answer({"pagination": pages, "releases": self.copies[(page - 1) * size : page * size]})


@pytest.fixture
def there(monkeypatch):
    found = There()
    monkeypatch.setattr(requests, "request", found.request)
    monkeypatch.setattr(discogs.time, "sleep", lambda seconds: None)
    return found


@pytest.fixture
def link(there, people):
    held = Connection.objects.create(service="discogs-collection", user=people["robin"], secret="tok")
    return Link.objects.create(connection=held, next_at=timezone.now())


def _sync(link):
    link.refresh_from_db()
    syncing.sync(link)
    link.refresh_from_db()
    assert not link.problem


def test_what_is_there_is_added_once(there, link, records, web):
    for _ in range(2):
        there.have(2345, rating=4, notes=[(1, "Very Good Plus (VG+)"), (2, "Good (G)"), (3, "From Ann")])
    there.have(99, title="Post")
    link.synced.create(collection=records, add="owned")
    for _ in range(2):
        _sync(link)
    assert {(item.title, item.copies) for item in records.items.all()} == {("Homogenic", 2), ("Post", 1)}
    item = records.items.get(title="Homogenic")
    assert (item.maker, item.condition, item.notes) == ("Björk & Some One", "good", "From Ann\nSleeve: Good (G)")
    assert item.personal.get().rating == 4 and link.name == "robin-d"
    assert there.auth == {"Discogs token=tok"} and not there.sent
    # Its number there says which release it is, so nothing has to be searched for.
    web.answers["api.discogs.com/releases/2345"] = RELEASE
    Unfilled.objects.exclude(item=item).delete()
    filling.fill_in()
    item.refresh_from_db()
    assert (item.source, item.source_id) == ("discogs", "2345") and "Hunter" in item.data["tracks"]
    _sync(link)
    item.delete()
    _sync(link)
    assert [item.title for item in records.items.all()] == ["Post"]


def test_what_is_here_goes_there_once_with_its_rating(there, link, records, people):
    link.synced.create(collection=records, folder="5")
    item = Item.objects.create(
        collection=records, title="Homogenic", identifier=BARCODE, copies=2, notes="secret", added_by=people["robin"]
    )
    mine = Personal.objects.create(item=item, user=people["robin"], rating=Decimal("4.5"))
    for _ in range(3):
        _sync(link)
    assert there.sent == [
        ("folders/5/releases/2345", None), ("folders/5/releases/2345", None),
        ("folders/5/releases/2345/instances/900", {"rating": 4}),
        ("folders/5/releases/2345/instances/901", {"rating": 4}),
    ]  # fmt: skip
    mine.refresh_from_db()
    assert mine.rating == Decimal("4.5") and OutsideId.objects.get().remote_id == "2345"
    for one in there.copies:
        one["rating"] = 2
    _sync(link)
    mine.refresh_from_db()
    assert mine.rating == 2 and len(there.sent) == 4
    there.copies.clear()  # taken away there, so it stays away
    _sync(link)
    assert len(there.sent) == 4


@pytest.mark.parametrize(("year", "sent"), [(2010, 1), (1980, 0)])
def test_one_barcode_with_several_pressings(there, link, records, people, year, sent):
    there.search = [LISTED | {"id": 1, "year": "2010"}, LISTED | {"id": 2, "year": "2011"}]
    link.synced.create(collection=records)
    Item.objects.create(
        collection=records, title="Homogenic", identifier=BARCODE, year=year, added_by=people["robin"],
        data={"format": "LP"},
    )  # fmt: skip
    _sync(link)
    assert len(there.sent) == sent


def test_a_release_that_is_gone_does_not_stop_the_rest(there, link, records, people):
    there.gone = {2345}
    link.synced.create(collection=records)
    for title in ("One", "Two"):
        Item.objects.create(collection=records, title=title, identifier=BARCODE, added_by=people["robin"])
    _sync(link)
    assert len(there.sent) == 2 and {found.remote_id for found in OutsideId.objects.all()} == {""}


def test_a_folder_for_each_collection(there, link, records, people):
    jazz = Collection.objects.create(owner=people["robin"], name="Jazz", type=records.type)
    link.synced.create(collection=records, add="owned")
    link.synced.create(collection=jazz, add="owned", folder="5")
    there.have(1, folder=7, title="Attic")
    there.have(2, folder=5, title="Blue Train")
    # The same release in two folders, whichever comes first.
    there.have(3, folder=7, title="Both")
    there.have(3, folder=5, title="Both")
    for _ in range(3):
        _sync(link)
        assert sorted(item.title for item in jazz.items.all()) == ["Blue Train", "Both"]
        assert sorted(item.title for item in records.items.all()) == ["Attic", "Both"]
        there.copies.reverse()
    there.copies[0]["folder_id"] = 1  # moving something there moves nothing here
    _sync(link)
    assert jazz.items.count() == 2 and records.items.count() == 2


def test_choosing_a_folder(client, people, records, there, link):
    client.force_login(people["robin"])
    other = Collection.objects.create(owner=people["robin"], name="Jazz records", type=records.type)
    link.synced.create(collection=records, add="owned")
    _sync(link)
    page = f"/collections/{other.pk}/sync/"
    said = {"discogs-collection-add": "owned", "discogs-collection-way": "both"}
    seen = client.get(page).text
    assert "Every folder" in seen and "Attic" in seen and "Now added to Records" in seen
    client.post(f"{page}discogs-collection/", {"discogs-collection-folder": "5", **said})
    assert {(one.collection, one.folder, one.add) for one in Synced.objects.all()} == {
        (records, "", "owned"), (other, "5", "owned")
    }  # fmt: skip
    client.post(f"{page}discogs-collection/", {"discogs-collection-folder": "", **said})
    assert {one.collection: one.add for one in Synced.objects.all()} == {records: "none", other: "owned"}
    client.post(f"{page}discogs-collection/", {"discogs-collection-folder": "66", **said})
    assert not Synced.objects.filter(folder="66").exists()


# ---- signing in


def test_linking_with_a_token(client, people, records, there):
    client.force_login(people["robin"])
    page = f"/collections/{records.pk}/sync/"
    assert "personal access token" in client.get(page).text
    seen = client.post("/linked/discogs-collection/", {"secret": "tok", "for": records.pk}, follow=True).text
    assert "robin-d" in seen and "Jazz" in seen and there.auth == {"Discogs token=tok"}
    assert 'id="id_discogs-collection-way-label"' in seen


def test_a_token_that_was_typed_wrong(client, people, records, monkeypatch):
    refused = Answer({"message": "You must authenticate to access this resource."}, 401)
    monkeypatch.setattr(plugins_web.requests, "request", lambda *args, **more: refused)
    client.force_login(people["robin"])
    seen = client.post("/linked/discogs-collection/", {"secret": "tko", "for": records.pk}, follow=True).text
    assert "Check what you filled in" in seen and "no longer" not in seen and not Connection.objects.exists()


def _oauth(headers) -> dict:
    kind, _, rest = headers["Authorization"].partition(" ")
    assert kind == "OAuth"
    pairs = (part.split("=", 1) for part in rest.split(", "))
    return {name.removeprefix("oauth_"): unquote(value.strip('"')) for name, value in pairs}


def test_linking_by_saying_yes_there(client, people, records, there, key, monkeypatch, caplog):
    """Everything but the network, against what Discogs documents."""

    def request(method, url, headers=None, **more):
        said = _oauth(headers)
        assert (said["consumer_key"], said["signature_method"]) == ("app", "PLAINTEXT") and said["nonce"]
        match method, url:
            case "GET", "https://api.discogs.com/oauth/request_token":
                right = said["signature"] == "hush&" and "callback" not in said  # it doesn't want ours
                body = b"oauth_token=ask&oauth_token_secret=ask-secret&oauth_callback_confirmed=true"
            case "POST", "https://api.discogs.com/oauth/access_token":
                right = (said["signature"], said["token"], said["verifier"]) == ("hush&ask-secret", "ask", "WXYZ")
                body = b"oauth_token=yes&oauth_token_secret=yes-secret"
            case _:
                assert (said["signature"], said["token"]) == ("hush&yes-secret", "yes")
                return there.request(method, url, headers=headers, **more)
        return Answer(body) if right else Answer({"message": "Invalid verifier."}, 401)

    monkeypatch.setattr(plugins_web.requests, "request", request)
    client.force_login(people["robin"])
    seen = client.post("/linked/discogs-collection/", {"for": records.pk}, follow=True).text
    assert "https://www.discogs.com/oauth/authorize?oauth_token=ask" in seen and "ask-secret" not in seen
    assert "Enter the code that Discogs shows you" in client.post("/linked/finish/", follow=True).text
    assert "take that code" in client.post("/linked/finish/", {"code": "nope"}, follow=True).text
    assert "Invalid verifier." in caplog.text
    seen = client.post("/linked/finish/", {"code": " WXYZ "}, follow=True).text
    assert "Discogs is linked." in seen and "robin-d" in seen and "Jazz" in seen
    assert Connection.objects.get().secret == "yes yes-secret"
    for secret in ("ask-secret", "yes-secret", "hush", "WXYZ"):
        assert secret not in caplog.text
    link = Link.objects.get()
    link.synced.create(collection=records, add="owned")
    there.have(2345)
    _sync(link)
    assert records.items.count() == 1
    # A server that lost its key can't use what came of it.
    siteconfig.save("discogs_client_secret", "")
    syncing.sync(link)
    link.refresh_from_db()
    assert link.stopped and "Link your account again" in link.problem


@pytest.fixture
def sends_back(client, people, records, there, key, monkeypatch):
    """Discogs as it documents a callback. It keeps what it was asked."""
    asked = []

    def request(method, url, headers=None, **more):
        said = _oauth(headers)
        if url.endswith("/request_token"):
            asked.append(said.get("callback"))
            return Answer(b"oauth_token=ask&oauth_token_secret=ask-secret&oauth_callback_confirmed=true")
        if url.endswith("/access_token"):
            assert (said["token"], said["verifier"]) == ("ask", "WXYZ")
            return Answer(b"oauth_token=yes&oauth_token_secret=yes-secret")
        return there.request(method, url, headers=headers, **more)

    monkeypatch.setattr(plugins_web.requests, "request", request)
    client.force_login(people["robin"])
    return asked


def test_discogs_sends_people_back(client, records, sends_back):
    seen = client.post("/linked/discogs-collection/", {"for": records.pk}, follow=True).text
    assert sends_back == ["http://testserver/linked/back/"]
    assert 'href="https://www.discogs.com/oauth/authorize?oauth_token=ask">Go to Discogs' in seen
    assert 'name="code"' not in seen
    # What someone else started isn't finished here.
    for wrong in ("", "?oauth_token=other&oauth_verifier=WXYZ", "?denied=other", "?oauth_token=é"):
        assert "no longer going on" in client.get(f"/linked/back/{wrong}", follow=True).text
    assert not Connection.objects.exists()
    seen = client.get("/linked/back/?oauth_token=ask&oauth_verifier=WXYZ", follow=True)
    assert "Discogs is linked." in seen.text and seen.redirect_chain[-1][0] == f"/collections/{records.pk}/sync/"
    assert Connection.objects.get().secret == "yes yes-secret"
    assert "no longer going on" in client.get("/linked/back/?oauth_token=ask&oauth_verifier=WXYZ", follow=True).text


def test_saying_no_at_discogs(client, records, sends_back):
    client.post("/linked/discogs-collection/", {"for": records.pk})
    seen = client.get("/linked/back/?denied=ask", follow=True).text
    assert "You said no at Discogs" in seen and "Go to Discogs" not in seen and not Connection.objects.exists()


def test_who_can_set_discogs_up(client, people, records):
    page = f"/collections/{records.pk}/sync/"
    client.force_login(people["robin"])
    seen = client.get(page).text
    assert "Whoever runs this server can set Discogs up once" in seen and "Choose Generate new token." in seen
    people["robin"].is_staff = True
    people["robin"].save()
    assert '#discogs">Enter a key for Discogs once</a>' in client.get(page).text


def test_a_key_that_discogs_does_not_know(client, people, records, key, monkeypatch):
    refused = Answer({"message": "Invalid consumer."}, 401)
    monkeypatch.setattr(plugins_web.requests, "request", lambda *args, **more: refused)
    client.force_login(people["robin"])
    seen = client.post("/linked/discogs-collection/", {"for": records.pk}, follow=True).text
    assert "Its owner has to check the key" in seen and json.loads(refused.body)["message"] not in seen
