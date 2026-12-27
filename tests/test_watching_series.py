"""Series at Trakt and Simkl: one thing there, and here as many as there are sets of its seasons."""

from datetime import date

import hoardstuff_service_simkl as simkl
import hoardstuff_service_trakt as trakt
import pytest
from django.utils import timezone

from hoardstuff.connections.models import Connection
from hoardstuff.inventory import removing
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.plugins import ServiceError
from hoardstuff.tracking import syncing
from hoardstuff.tracking.models import Link, Personal

BUFFY = {"title": "Buffy the Vampire Slayer", "year": 1997, "ids": {"trakt": 5, "tmdb": 95, "imdb": "tt0118276"}}
HEAT = {"title": "Heat", "year": 1995, "ids": {"trakt": 5, "tmdb": 95}}  # a film may well have the same numbers


@pytest.fixture
def films(people):
    return Collection.objects.create(owner=people["robin"], name="Films", type=CollectionType.objects.get(slug="dvds"))


def a_set(films, *numbers, **more):
    made = {"source": "tmdb", "source_id": "tv/95", "title": BUFFY["title"], "added_by": films.owner} | more
    return Item.objects.create(
        collection=films, data={"seasons": [*map(str, numbers)], "season_count": 3, "format": "DVD"}, **made
    )


@pytest.fixture
def on_trakt(monkeypatch):
    monkeypatch.setattr(trakt, "PAUSE", 0)
    kept = {"sent": [], "asked": [], "not_found": [], "progress": {"seasons": []}}

    def ask(name, url, *, json=None, headers, params=None, statuses):
        what = url.removeprefix("https://api.trakt.tv/")
        kept["asked"].append(what)
        if json:
            kept["sent"] += json.get("shows", [])
            return {"not_found": {"shows": kept["not_found"]}}
        if what == "shows/5/progress/watched":
            return kept["progress"]
        if isinstance(rows := kept.get(what, []), Exception):
            raise rows
        return rows if params["page"] == 1 else []

    monkeypatch.setattr(trakt, "ask", ask)
    return kept


def watched(on_trakt, *seasons, at="2024-03-04T20:00:00.000Z", plays=1):
    """Each season as its number, how many episodes it has and how many of those someone saw."""
    on_trakt["sync/watched/shows"] = [{"plays": plays, "last_watched_at": at, "show": BUFFY}]
    on_trakt["progress"] = {
        "seasons": [
            {
                "number": number, "aired": aired, "completed": seen,
                "episodes": [{"number": n + 1, "last_watched_at": at if n < seen else None} for n in range(aired)],
            }
            for number, aired, seen in seasons
        ]
    }  # fmt: skip


def linked(service, films, **more):
    held = Connection.objects.create(service=service, user=films.owner, secret="token")
    link = Link.objects.create(connection=held, name="robin", next_at=timezone.now())
    link.synced.create(collection=films, **more)
    return link


def sync(link, times=1):
    for _ in range(times):
        syncing.sync(link)
        assert not link.problem


def status(item):
    mine = item.personal.first()
    return mine and mine.status


def test_a_set_is_watched_once_all_its_seasons_are(on_trakt, films):
    first, second, rest = a_set(films, 1), a_set(films, 2, 3), a_set(films, 3)
    watched(on_trakt, (1, 12, 12), (2, 22, 22), (3, 22, 5))
    link = linked("trakt", films, send=False)
    sync(link)
    assert [status(item) for item in (first, second, rest)] == ["read", "reading", "reading"]
    assert first.personal.get().reads == [{"finished": "2024-03-04"}] and not second.personal.get().reads
    watched(on_trakt, (1, 12, 12), (2, 22, 22), (3, 22, 22), at="2024-05-06T20:00:00.000Z", plays=2)
    sync(link)
    assert [status(item) for item in (first, second, rest)] == ["read", "read", "read"]
    # The first was finished before. An episode seen again doesn't make it watched twice.
    assert first.personal.get().reads == [{"finished": "2024-03-04"}]
    assert second.personal.get().reads == [{"finished": "2024-05-06"}]


def test_a_series_is_only_asked_about_when_more_was_watched(on_trakt, films):
    held = [a_set(films, 1), a_set(films, 2)]
    watched(on_trakt, (1, 12, 12), (2, 22, 0))
    link = linked("trakt", films, send=False)
    sync(link, 3)
    assert on_trakt["asked"].count("shows/5/progress/watched") == 1
    held[0].data["seasons"] = ["1", "2"]
    held[0].save()
    watched(on_trakt, (1, 12, 12), (2, 22, 22), plays=2)
    sync(link, 2)
    assert on_trakt["asked"].count("shows/5/progress/watched") == 2


def test_a_series_nobody_has_here_is_not_asked_about_or_added(on_trakt, films):
    watched(on_trakt, (1, 12, 12))
    sync(linked("trakt", films, add="owned"))
    assert not Item.objects.exists() and "shows/5/progress/watched" not in on_trakt["asked"]


def test_half_watched_there_does_not_undo_what_someone_said_here(on_trakt, films):
    held = a_set(films, 1)
    Personal.objects.create(item=held, user=films.owner, status="read", reads=[{"finished": "2001-01-01"}])
    watched(on_trakt, (1, 12, 3))
    sync(linked("trakt", films, send=False), 2)
    mine = held.personal.get()
    assert (mine.status, mine.reads) == ("read", [{"finished": "2001-01-01"}])


def test_owned_seasons_go_to_trakt_once(on_trakt, films):
    a_set(films, 1, 2, acquired_on=date(2020, 1, 2))
    a_set(films, 3)
    Item.objects.create(collection=films, title="No seasons", source="tmdb", source_id="tv/96")
    link = linked("trakt", films)
    sync(link, 2)
    about = {"media_type": "dvd"}
    got = {"collected_at": "2020-01-02T12:00:00.000Z"}
    assert on_trakt["sent"] == [
        {"ids": {"tmdb": 95}, "seasons": [{"number": 1, **got, **about}, {"number": 2, **got, **about}]},
        {"ids": {"tmdb": 95}, "seasons": [{"number": 3, **about}]},
    ]
    # Also once it is on the list there, and only partly.
    on_trakt["sync/collection/shows"] = [{"show": BUFFY, "seasons": [{"number": 1, "episodes": [{"number": 1}]}]}]
    sync(link, 2)
    assert len(on_trakt["sent"]) == 2
    another = a_set(films, 2)
    sync(link, 2)
    assert [season["number"] for season in on_trakt["sent"][2]["seasons"]] == [2]
    another.data["seasons"] = ["2", "3"]
    another.save()
    sync(link, 2)
    assert len(on_trakt["sent"]) == 4


def test_seasons_someone_has_only_there_are_added_as_one_set(on_trakt, films):
    a_set(films, 1)
    on_trakt["sync/collection/shows"] = [
        {"show": BUFFY, "seasons": [{"number": n, "episodes": [{"number": 1}]} for n in (1, 2, 3)]}
    ]
    watched(on_trakt, (1, 12, 0), (2, 22, 22), (3, 22, 22))
    link = linked("trakt", films, add="owned")
    sync(link, 3)
    assert not on_trakt["sent"]
    new = films.items.exclude(source="tmdb").get()
    assert (new.title, new.data["seasons"], new.year, status(new)) == (BUFFY["title"], ["2", "3"], None, "read")
    # Thrown away here, it stays away, also when the bin is emptied.
    removing.put_in_bin(new, by=films.owner)
    sync(link, 2)
    assert films.items.count() == 1


def test_seasons_in_the_bin_are_not_added(on_trakt, films):
    held = a_set(films, 1)
    Item.objects.filter(pk=held.pk).update(binned_at=timezone.now())
    on_trakt["sync/collection/shows"] = [{"show": BUFFY, "seasons": [{"number": 1, "episodes": [{"number": 1}]}]}]
    link = linked("trakt", films, add="owned")
    sync(link)
    Item.everything.all().delete()
    sync(link, 2)
    assert not Item.objects.exists()


def test_ratings_of_a_season_and_of_the_series(on_trakt, films):
    first, some, whole = a_set(films, 1), a_set(films, 1, 2), a_set(films, 1, 2, 3)
    on_trakt["sync/ratings/shows"] = [{"rating": 8, "show": BUFFY}]
    on_trakt["sync/ratings/seasons"] = [{"rating": 10, "season": {"number": 1}, "show": BUFFY}]
    sync(linked("trakt", films, send=False))
    assert first.personal.get().rating == 5 and whole.personal.get().rating == 4 and not some.personal.exists()


def test_a_film_is_not_taken_for_a_series_with_its_number(on_trakt, films):
    series = a_set(films, 1)
    film = Item.objects.create(collection=films, title="Heat", source="tmdb", source_id="movie/95", year=1995)
    on_trakt["sync/watched/movies"] = [{"plays": 1, "movie": HEAT}]
    link = linked("trakt", films, send=False)
    sync(link)
    assert (status(film), status(series)) == ("read", None)
    on_trakt["sync/watched/movies"] = []
    film.personal.all().delete()
    watched(on_trakt, (1, 12, 12))
    sync(link)
    assert (status(film), status(series)) == (None, "read")


@pytest.mark.parametrize(("year", "found"), [(1997, True), (2006, True), (None, True), (1992, False)])
def test_a_set_without_a_number_is_known_by_its_title(on_trakt, films, year, found):
    held = a_set(films, 1, source="", source_id="", year=year)
    watched(on_trakt, (1, 12, 12))
    sync(linked("trakt", films, send=False))
    assert bool(status(held)) is found


def test_two_series_of_one_name_are_not_mixed_up(on_trakt, films):
    held = a_set(films, 1, source="", source_id="", year=2006)
    watched(on_trakt, (1, 12, 12))
    on_trakt["sync/watched/shows"].append({"plays": 1, "show": {**BUFFY, "year": 1980, "ids": {"trakt": 6}}})
    sync(linked("trakt", films, send=False))
    assert status(held) is None


def test_films_still_sync_when_the_series_can_not_be_read(on_trakt, films):
    film = Item.objects.create(collection=films, title="Heat", source="tmdb", source_id="movie/95", year=1995)
    a_set(films, 1)
    on_trakt["sync/watched/movies"] = [{"plays": 1, "movie": HEAT}]
    on_trakt["sync/watched/shows"] = ServiceError("Trakt answered with an error (500).")
    link = linked("trakt", films)
    syncing.sync(link)
    assert status(film) == "read" and "500" in link.problem and not on_trakt["sent"]


@pytest.fixture
def on_simkl(monkeypatch):
    kept = {"rows": [], "all": 1, "asked": [], "delta": None}
    episodes = [{"season": s, "episode": n, "type": "episode", "aired": True} for s in (1, 2) for n in (1, 2, 3)]
    episodes += [{"season": 2, "episode": 4, "type": "episode", "aired": False}]
    episodes += [{"season": 0, "episode": 1, "type": "special", "aired": True}]

    def ask(name, url, *, headers=None, params):
        what = url.removeprefix("https://api.simkl.com/")
        kept["asked"].append(what)
        if what == "sync/activities":
            return {"all": str(kept["all"]), "tv_shows": {"all": str(kept["all"])}}
        if what == "tv/episodes/7":
            return episodes
        if "shows" not in what:
            return None
        assert params["include_all_episodes"] == "original"
        return {"shows": kept["delta"] if kept["delta"] and "date_from" in params else kept["rows"]}

    monkeypatch.setattr(simkl, "ask", ask)
    return kept


def a_show(status, *seen, rating=None, count=None):
    """*seen* is how many episodes of each season were marked, from the first."""
    seasons = [
        {"number": number, "episodes": [{"number": n + 1, "watched_at": f"2023-0{number}-0{n + 1}T10:00:00Z"}
                                        for n in range(many)]}
        for number, many in enumerate(seen, 1)
    ]  # fmt: skip
    show = {"title": BUFFY["title"], "year": 1997, "ids": {"simkl": 7, "tmdb": "95"}}
    return {
        "status": status, "user_rating": rating, "show": show, "seasons": seasons,
        "watched_episodes_count": sum(seen) if count is None else count,
    }  # fmt: skip


def test_seasons_watched_at_simkl(on_simkl, films):
    first, second = a_set(films, 1), a_set(films, 2)
    on_simkl["rows"] = [a_show("watching", 3, 1, rating=8)]
    link = linked("simkl", films)
    sync(link, 2)
    assert (status(first), status(second)) == ("read", "reading")
    assert first.personal.get().reads == [{"finished": "2023-01-03"}] and first.personal.get().rating is None
    assert on_simkl["asked"].count("tv/episodes/7") == 1
    on_simkl.update(all=2, delta=[a_show("dropped", 3, 1)])
    sync(link)
    assert status(second) == "stopped"
    # Someone can mark a series as completed without going over each episode.
    on_simkl.update(all=3, delta=[a_show("completed", 3, count=6)])
    sync(link)
    assert status(second) == "read" and not second.personal.get().reads


def test_a_change_at_simkl_that_leaves_episodes_out(on_simkl, films):
    held = a_set(films, 1)
    on_simkl["rows"] = [a_show("watching", 2)]
    link = linked("simkl", films)
    sync(link)
    on_simkl.update(all=2, rows=[a_show("watching", 3)], delta=[a_show("watching", 1, count=3)])
    sync(link)
    assert status(held) == "read"


def test_simkl_after_an_update_from_when_it_only_had_films(on_simkl, films):
    held = a_set(films, 1)
    on_simkl["rows"] = [a_show("completed")]
    link = linked("simkl", films)
    link.connection.state = {"plugin": {"activities": {"all": "1"}, "films": {}}}
    link.connection.save()
    sync(link)
    assert status(held) == "read" and "films" not in link.connection.state["plugin"]
