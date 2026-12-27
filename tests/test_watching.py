"""Trakt and Simkl: they are told what someone has, and tell what was watched of it. Never anything else."""

import json
from datetime import date
from decimal import Decimal

import hoardstuff_service_simkl as simkl
import hoardstuff_service_trakt as trakt
import pytest
from django.utils import timezone

from hoardstuff.connections.models import Connection
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.plugins import Account, Full, Record, Status, web
from hoardstuff.plugins.loading import loaded
from hoardstuff.tracking import syncing
from hoardstuff.tracking.accounts import SyncedForm
from hoardstuff.tracking.models import Link, Personal

HEAT = {"title": "Heat", "year": 1995, "ids": {"trakt": 1, "imdb": "tt0113277", "tmdb": 949}}
DUNE = {"title": "Dune", "year": 2021, "ids": {"trakt": 2, "imdb": "tt1160419", "tmdb": 438631}}


@pytest.fixture
def films(people):
    return Collection.objects.create(owner=people["robin"], name="Films", type=CollectionType.objects.get(slug="dvds"))


@pytest.fixture
def heat(films, people):
    return Item.objects.create(
        collection=films, title="Heat", year=1995, source="tmdb", source_id="movie/949", added_by=people["robin"],
        data={"format": "Blu-ray"}, acquired_on=date(2020, 1, 2),
    )  # fmt: skip


@pytest.fixture
def on_trakt(monkeypatch):
    monkeypatch.setattr(trakt, "PAUSE", 0)
    kept = {"collection": [], "watched": [], "ratings": [], "sent": [], "paged": True, "limit": 250, "asked": []}

    def ask(name, url, *, json=None, headers, params=None, statuses):
        what = url.removeprefix("https://api.trakt.tv/")
        kept["asked"].append(what)
        if what.endswith("progress/watched"):
            return kept["progress"]
        if json is None and not what.endswith("movies"):
            return kept.get(what, []) if params["page"] == 1 else []
        if json is None:
            rows, size = kept[what.split("/")[1]], min(params["limit"], kept["limit"])
            return rows[(params["page"] - 1) * size :][:size] if kept["paged"] else list(rows)
        assert what == "sync/collection"
        if "shows" in json:
            kept["sent"] += json["shows"]
            return {"added": {"episodes": 10}, "not_found": {"shows": []}}
        kept["sent"] += json["movies"]
        kept["collection"].append({"movie": HEAT})
        return {"added": {"movies": 1}, "not_found": {"movies": []}}

    monkeypatch.setattr(trakt, "ask", ask)
    return kept


def linked(service, user):
    held = Connection.objects.create(service=service, user=user, secret="token")
    link = Link.objects.create(connection=held, name=user.username, next_at=timezone.now())
    link.synced.create(collection=Collection.objects.get(name="Films"))
    return link


def test_trakt_gets_what_is_owned_and_nothing_else(on_trakt, heat, people):
    on_trakt["watched"] = [{"plays": 2, "last_watched_at": "2024-05-06T20:00:00.000Z", "movie": DUNE}]
    Personal.objects.create(item=heat, user=people["robin"], status="read", rating=5)
    link = linked("trakt", people["robin"])
    for _ in range(3):
        syncing.sync(link)
        assert not link.problem
    assert on_trakt["sent"] == [
        {
            "ids": {"tmdb": 949},
            "collected_at": "2020-01-02T12:00:00.000Z",
            "media_type": "bluray",
            "resolution": "hd_1080p",
        }
    ]
    # Dune was only watched, so it isn't here. What was said about Heat stays, though Trakt knows nothing of it.
    assert [item.title for item in Item.objects.all()] == ["Heat"]
    assert Personal.objects.get().status == "read"
    # Taken out of the collection there, it isn't put back.
    on_trakt["collection"].clear()
    syncing.sync(link)
    assert len(on_trakt["sent"]) == 1


@pytest.mark.parametrize(
    ("form", "barcode", "region", "expected"),
    [
        ("4K Ultra HD", "", "", "uhd_4k"),
        ("Digital", "", "", ""),
        ("DVD", "085391163145", "", "sd_480i"),  # the United States
        ("DVD", "5051892000000", "2", "sd_576i"),  # the United Kingdom
        ("DVD", "4988000000000", "2", "sd_480i"),  # Japan, which is in that region too
        ("DVD", "", "1", "sd_480i"),
        ("DVD", "", "2", ""),
        ("DVD", "not a barcode", "1, 2", ""),
    ],
)
def test_the_resolution_of_a_disc(form, barcode, region, expected):
    record = Record("Heat", identifier=barcode, data={"format": form, "region": region})
    assert trakt.resolution(record) == expected


def test_what_is_filled_in_later_goes_to_trakt_too(on_trakt, heat, people):
    heat.data = {"format": "DVD"}
    heat.save()
    link = linked("trakt", people["robin"])
    for _ in range(2):
        syncing.sync(link)
    heat.identifier = "085391163145"
    heat.save()
    for _ in range(2):
        syncing.sync(link)
    assert [sent.get("resolution") for sent in on_trakt["sent"]] == [None, "sd_480i"]


def test_what_they_put_there_themselves_is_left_alone(on_trakt, heat, people):
    on_trakt["collection"] = [{"movie": HEAT}]
    link = linked("trakt", people["robin"])
    syncing.sync(link)
    heat.data = {"format": "DVD"}
    heat.save()
    syncing.sync(link)
    assert not on_trakt["sent"]


def test_a_full_account_at_trakt(monkeypatch, on_trakt, heat, films, people):
    """It is said, what was watched still comes in, and a limit for discs doesn't stop what is digital."""
    for number, form in ((11, "DVD"), (12, "Digital"), (13, "Blu-ray")):
        Item.objects.create(
            collection=films, title=f"Film {number}", source="tmdb", source_id=f"movie/{number}", data={"format": form}
        )
    on_trakt["watched"] = [{"plays": 1, "last_watched_at": "2024-05-06T20:00:00.000Z", "movie": HEAT}]
    usual, tried, full = trakt.ask, [], True

    def ask(name, url, *, json=None, **more):
        if json and full and json["movies"][0].get("media_type") != "digital":
            tried.append(json)
            raise Full("full")
        return usual(name, url, json=json, **more)

    monkeypatch.setattr(trakt, "ask", ask)
    link = linked("trakt", people["robin"])
    syncing.sync(link)
    link.refresh_from_db()
    assert "3 things from here aren't on it" in link.problem and link.next_at and not link.stopped
    assert heat.personal.get().status == "read" and len(tried) == 1
    assert [sent["media_type"] for sent in on_trakt["sent"]] == ["digital"]
    full = False
    on_trakt["collection"].clear()  # the fixture puts Heat there, whatever was sent
    syncing.sync(link)
    assert not link.problem and len(on_trakt["sent"]) == 4


def test_what_trakt_did_nothing_with_was_not_sent(monkeypatch):
    answer = {"added": {"movies": 0}, "existing": {"movies": 0}, "updated": {"movies": 0}, "not_found": {"movies": []}}
    monkeypatch.setattr(trakt, "PAUSE", 0)
    monkeypatch.setattr(trakt, "ask", lambda *_, **__: answer)
    film = Record("Heat", ids={"tmdb": "949"})
    assert trakt.Trakt().push(Account("x"), film) == ""
    answer["existing"]["movies"] = 1
    assert trakt.Trakt().push(Account("x"), film) == "949"


def test_a_service_that_says_the_account_is_full(monkeypatch):
    monkeypatch.setattr(web, "send", lambda *_, **__: (420, None))
    with pytest.raises(Full, match="Trakt takes no more"):
        web.ask("Trakt", "https://api.trakt.tv/sync/collection", json={})


def test_what_was_watched_comes_back_for_every_copy(on_trakt, heat, films, people):
    Item.objects.create(collection=films, title="Heat", source="tmdb", source_id="movie/949", data={"format": "DVD"})
    series = Item.objects.create(collection=films, title="Heat", source="tmdb", source_id="tv/949", year=1995)
    Personal.objects.create(item=heat, user=people["robin"], status="read", reads=[{"finished": "2001-01-01"}])
    on_trakt["collection"] = [{"movie": HEAT}]
    on_trakt["watched"] = [{"plays": 3, "last_watched_at": "2024-05-06T20:00:00.000Z", "movie": HEAT}]
    on_trakt["ratings"] = [{"rating": 9, "movie": HEAT}]
    link = linked("trakt", people["robin"])
    syncing.sync(link)
    assert not link.problem and not on_trakt["sent"] and not series.personal.exists()
    assert Personal.objects.count() == 2
    mine = heat.personal.get()
    assert (mine.status, mine.rating, mine.times) == ("read", Decimal("4.5"), 3)
    assert [read["finished"] for read in mine.reads] == ["2001-01-01", "2024-05-06"]
    on_trakt["watched"][0]["last_watched_at"] = "2025-01-01T20:00:00.000Z"
    syncing.sync(link)
    mine.refresh_from_db()
    assert [read["finished"] for read in mine.reads] == ["2001-01-01", "2024-05-06", "2025-01-01"]


@pytest.mark.parametrize(("paged", "limit"), [(True, 250), (True, 100), (False, 250)])
def test_trakt_gives_long_lists_in_pages(on_trakt, paged, limit):
    on_trakt |= {"paged": paged, "limit": limit}
    on_trakt["watched"] = [
        {"plays": 1, "movie": {"title": f"Film {n}", "year": 2000, "ids": {"trakt": n}}} for n in range(500)
    ]
    assert len(list(trakt.Trakt().pull(Account("x")))) == 500


def test_someone_elses_film_is_not_sent(on_trakt, heat, films, people):
    films.memberships.create(user=people["sam"], role="member")
    syncing.sync(linked("trakt", people["sam"]))
    assert not on_trakt["sent"]


def test_when_someone_else_got_it_is_not_sent(heat, films, people):
    films.memberships.create(user=people["sam"], role="member")
    said = {"status": "", "rating": None, "reads": [], "pages_read": None, "seconds_heard": None}
    assert syncing._record_of(heat, said, "", people["robin"]).acquired_on == date(2020, 1, 2)
    assert syncing._record_of(heat, said, "", people["sam"]).acquired_on is None


def test_simkl_asks_only_for_what_changed(monkeypatch, heat, people):
    row = {
        "status": "completed", "last_watched_at": "2023-02-03T10:00:00Z", "user_rating": 8,
        "movie": {"title": "Heat", "year": 1995, "ids": {"simkl": 7, "tmdb": "949"}},
    }  # fmt: skip
    asked, times = [], {"all": "1", "movies": {"rated_at": "1"}}

    def ask(name, url, *, headers, params):
        if "shows" not in url:
            asked.append((url.removeprefix("https://api.simkl.com/"), params.get("date_from")))
        if url.endswith("activities"):
            return dict(times)
        return None if "shows" in url else {"movies": [row]}

    monkeypatch.setattr(simkl, "ask", ask)
    link = linked("simkl", people["robin"])
    syncing.sync(link)
    mine = Personal.objects.get()
    assert (mine.status, mine.rating, mine.reads) == ("read", Decimal(4), [{"finished": "2023-02-03"}])
    link = Link.objects.get()
    syncing.sync(link)
    assert asked == [("sync/activities", None), ("sync/all-items/movies/all", None), ("sync/activities", None)]
    times["all"] = "2"
    syncing.sync(link)
    assert asked[-1] == ("sync/all-items/movies/all", "1")
    times.update(all="3", movies={"rated_at": "3"})
    syncing.sync(link)
    assert asked[-1] == ("sync/all-items/movies/all", None)


def test_a_film_simkl_only_wants_is_not_watched(monkeypatch):
    row = {"status": "plantowatch", "last_watched_at": None, "movie": {"title": "Heat", "ids": {"simkl": 7}}}
    monkeypatch.setattr(simkl.Simkl, "_ask", lambda self, account, what, **more: {"movies": [row]}
                        if "all-items" in what else {"all": "1", "movies": {}})  # fmt: skip
    (record,) = simkl.Simkl().pull(Account("x"))
    assert record.status is not Status.READ and not record.reads


def test_what_people_can_choose(client, people, films):
    client.force_login(people["robin"])
    page = client.get(f"/collections/{films.pk}/sync/").text
    assert "Simkl" in page and "Trakt" in page and "Hardcover" not in page
    for service, offered in (("trakt", {"add", "way"}), ("simkl", {"way"})):
        plugin = loaded().plugins[service]
        form = SyncedForm(instance=linked(service, people["robin"]).synced.get(), plugin=plugin)
        assert set(form.fields) == offered
        if "add" in offered:
            assert "lists" not in dict(form.fields["add"].choices)


@pytest.fixture
def on_simkl(monkeypatch):
    rows = []
    monkeypatch.setattr(simkl.Simkl, "_ask", lambda self, account, what, **more: {"movies": list(rows)}
                        if "all-items" in what else {"all": str(len(rows)), "movies": {}})  # fmt: skip
    return rows


def simkl_row(status, seen=None, rating=None):
    film = {"title": "Heat", "year": 1995, "ids": {"simkl": 7, "tmdb": "949"}}
    return {"status": status, "last_watched_at": seen, "user_rating": rating, "movie": film}


def both(people):
    links = [linked("trakt", people["robin"]), linked("simkl", people["robin"])]
    links[0].synced.update(add="owned")
    return links


@pytest.mark.parametrize("first", [0, 1])
def test_one_collection_with_both(on_trakt, on_simkl, heat, films, people, first):
    on_trakt["collection"] = [{"movie": HEAT}, {"movie": DUNE}]
    on_trakt["watched"] = [{"plays": 1, "last_watched_at": "2024-05-06T20:00:00.000Z", "movie": HEAT}]
    on_simkl.append(simkl_row("completed", "2025-02-03T10:00:00Z", 8))
    links = both(people)
    for link in (links[first], links[1 - first]) * 3:
        syncing.sync(link)
        assert not link.problem
    assert sorted(item.title for item in films.items.all()) == ["Dune", "Heat"]
    mine = heat.personal.get()
    assert (mine.status, mine.rating) == ("read", Decimal(4))
    assert [read["finished"] for read in mine.reads] == ["2024-05-06", "2025-02-03"]


@pytest.mark.parametrize("first", [0, 1])
def test_wanting_to_see_it_does_not_undo_that_someone_did(on_trakt, on_simkl, heat, people, first):
    on_trakt["watched"] = [{"plays": 1, "last_watched_at": "2024-05-06T20:00:00.000Z", "movie": HEAT}]
    on_simkl.append(simkl_row("plantowatch"))
    links = both(people)
    for link in (links[first], links[1 - first]) * 3:
        syncing.sync(link)
    assert heat.personal.get().status == "read"


def test_a_collection_for_each_service(on_trakt, on_simkl, heat, films, people):
    """What is in the one for Simkl doesn't keep Trakt from filling its own. One that doesn't sync does."""
    kept = Collection.objects.create(owner=people["robin"], name="From Trakt", type=films.type)
    on_trakt["collection"] = [{"movie": HEAT}]
    linked("simkl", people["robin"])
    link = linked("trakt", people["robin"])
    link.synced.update(collection=kept, add="owned")
    syncing.sync(link)
    assert [item.title for item in kept.items.all()] == ["Heat"] and films.items.count() == 1


class Reply:
    def __init__(self, status, body=None):
        self.status_code, self.headers = status, {}
        self.raw = self
        self.body = b"" if body is None else json.dumps(body).encode()

    def read1(self, *_, **__):
        part, self.body = self.body, b""
        return part

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


TOKENS = {"access_token": "access", "refresh_token": "refresh", "expires_in": 604800}


def trakt_answers(method, url, sent, headers, said_yes):
    """What Trakt documents: JSON with the device code as "code", and a bare 400 for anything else."""
    known = headers.get("trakt-api-key") == trakt.CLIENT_ID and headers.get("trakt-api-version") == "2"
    match method, url:
        case "POST", "https://auth.trakt.tv/oauth/device/code":
            started = {"device_code": "device", "user_code": "ABCD1234", "expires_in": 600, "interval": 5}
            return Reply(200, started | {"verification_url": "https://auth.trakt.tv/activate"})
        case "POST", "https://auth.trakt.tv/oauth/device/token":
            right = known and sent["json"] and sent["json"].get("code") == "device"
            return Reply(200, TOKENS) if right and said_yes else Reply(400)
        case "GET", "https://api.trakt.tv/users/settings":
            return Reply(200, {"user": {"username": "robin-t"}})
        case "GET", _ if known and url.startswith("https://api.trakt.tv/sync/"):
            return Reply(200, [{"plays": 1, "movie": HEAT}] if "watched/movies" in url else [])
    return Reply(405)


def simkl_answers(method, url, sent, headers, said_yes):
    """What Simkl documents: forms for signing in, and reading only with GET."""
    match method, url:
        case "POST", "https://api.simkl.com/oauth2/device":
            started = {"device_code": "device", "user_code": "ABCD-1234", "expires_in": 900, "interval": 5}
            return Reply(200, started | {"verification_uri": "https://simkl.com/pin"})
        case "POST", "https://api.simkl.com/oauth2/token":
            right = said_yes and sent["data"] and sent["data"].get("device_code") == "device"
            return Reply(200, TOKENS) if right else Reply(400, {"error": "authorization_pending"})
        case "GET", "https://api.simkl.com/users/settings":
            return Reply(200, {"user": {"name": "robin-s"}, "account": {"id": 1}})
        case "GET", "https://api.simkl.com/sync/activities":
            return Reply(200, {"all": "2026-05-14T07:12:20Z", "movies": {"all": "2026-05-14T06:50:38Z"}})
        case "GET", "https://api.simkl.com/sync/all-items/movies/all":
            return Reply(200, {"movies": [simkl_row("completed", "2025-02-03T10:00:00Z", 8)]})
        case "GET", "https://api.simkl.com/sync/all-items/shows/all":
            return Reply(200, {})
    return Reply(405)


@pytest.mark.parametrize(("service", "answers"), [("trakt", trakt_answers), ("simkl", simkl_answers)])
def test_linking_from_start_to_finish(client, people, films, heat, monkeypatch, service, answers):
    """Everything but the network, against what each service documents."""
    said_yes = False

    def request(method, url, *, json, data, headers, **_):
        return answers(method, url, {"json": json, "data": data}, headers, said_yes)

    monkeypatch.setattr("hoardstuff.plugins.web.requests.request", request)
    client.force_login(people["robin"])
    name, page = service.title(), f"/collections/{films.pk}/sync/"
    assert "ABCD" in client.post(f"/linked/{service}/", {"for": films.pk}, follow=True).text
    assert "hasn&#x27;t heard from you yet" in client.post("/linked/finish/", follow=True).text
    said_yes = True
    assert f"{name} is linked." in client.post("/linked/finish/", follow=True).text
    client.post(f"{page}{service}/", {f"{service}-add": "none", f"{service}-way": "in"})
    syncing.sync_accounts()
    link = Link.objects.get()
    assert link.name.startswith("robin-") and link.synced_at and not link.problem
    assert heat.personal.get().status == "read"
    assert f"Synced with {name}" in client.get(f"/collections/{films.pk}/").text
