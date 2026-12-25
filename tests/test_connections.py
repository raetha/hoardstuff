from datetime import timedelta
from importlib import import_module
from types import SimpleNamespace

import pytest
from django.apps import apps
from django.contrib.auth.models import AnonymousUser
from django.db import IntegrityError, connection, transaction
from django.urls import reverse, reverse_lazy
from django.utils import timezone

from hoardstuff import connections, jobs, siteconfig
from hoardstuff.connections.models import Connection
from hoardstuff.jobs.models import Job
from hoardstuff.siteconfig.models import Setting

pytestmark = pytest.mark.django_db
SOURCES = reverse_lazy("sources")


def _used(person, service="tmdb"):
    with connections.asking_as(person):
        return connections.login(service)


def test_the_servers_key_is_everyones_and_older_ones_only_fill_in(people, family):
    Connection.objects.create(service="tmdb", family=family, secret="family")
    Connection.objects.create(service="tmdb", user=people["alex"], secret="alex")
    assert [_used(people[name])[1] for name in ("alex", "sam", "robin")] == ["alex", "family", ""]
    assert _used(AnonymousUser())[1] == _used(None)[1] == ""
    siteconfig.save("tmdb_key", "server")
    assert {_used(people[name])[1] for name in people} == {_used(None)[1]} == {"server"}
    siteconfig.save("tmdb_key", "")
    family.kind = "friends"
    family.save()
    assert _used(people["sam"])[1] == ""


def test_half_a_server_key_does_not_hide_an_older_one(people):
    Connection.objects.create(service="igdb", user=people["sam"], secret="hush", settings={"id": "sams"})
    siteconfig.save("igdb_client_id", "servers")
    assert _used(people["sam"], "igdb") == ("sams", "hush")
    siteconfig.save("igdb_client_secret", "servers-secret")
    assert _used(people["sam"], "igdb") == ("servers", "servers-secret")


def test_a_connection_has_one_holder(people, family):
    for holder in ({}, {"user": people["sam"], "family": family}):
        with pytest.raises(IntegrityError), transaction.atomic():
            Connection.objects.create(service="tmdb", **holder)


def test_jobs_run_when_due_and_once(monkeypatch):
    ran = []

    def fails():
        ran.append(1)
        raise ValueError

    monkeypatch.setattr(jobs, "JOBS", {"fails": (timedelta(minutes=5), fails)})
    jobs.run_due()
    jobs.run_due()
    job = Job.objects.get()
    assert len(ran) == 1 and job.problem == "ValueError" and job.due_at > timezone.now()
    assert not jobs._claim("fails", timezone.now())
    Job.objects.update(due_at=timezone.now())
    assert jobs._claim("fails", timezone.now())
    assert not jobs._claim("fails", timezone.now())  # another worker has it


def _part(page, service):
    """What the page says about one source."""
    return page.split(f'id="{service}"')[1].split("<h3")[0]


def test_everyone_sees_what_is_on_and_only_administrators_a_box(client, people):
    client.force_login(people["robin"])
    page = client.get(SOURCES).text
    assert ">Off<" in _part(page, "tmdb") and "Whoever runs this server can turn it on" in _part(page, "tmdb")
    assert ">On<" in _part(page, "musicbrainz") and 'name="tmdb_key"' not in page and "refresh_days" not in page
    client.post(SOURCES, {"tmdb_key": "mine", "refresh_days": "1"})
    assert not siteconfig.get("tmdb_key") and siteconfig.get("refresh_days") != "1"

    client.force_login(people["alex"])
    client.post(SOURCES, {"tmdb_key": "a-long-secret-key-1234"})
    assert "ends in 1234" in _part(client.get(SOURCES).text, "tmdb")
    client.force_login(people["robin"])
    page = client.get(SOURCES).text
    assert ">On<" in _part(page, "tmdb") and "This server has a key" in _part(page, "tmdb") and "1234" not in page


def test_a_personal_key_is_ones_own(client, people):
    client.force_login(people["sam"])
    client.post(SOURCES, {"own-numista": "a-long-secret-key-1234", "own-tmdb": "not taken"})
    assert Connection.objects.get().user == people["sam"]
    page = client.get(SOURCES).text
    assert "a-long-secret" not in page and "ends in 1234" in _part(page, "numista")
    client.post(SOURCES, {"own-numista": " "})
    assert Connection.objects.get().secret == "a-long-secret-key-1234"
    client.force_login(people["alex"])  # runs the server, and still has none
    assert "Needs a key of your own" in _part(client.get(SOURCES).text, "numista")
    client.post(SOURCES, {"own-numista_clear": "on"})
    assert Connection.objects.exists()
    client.force_login(people["sam"])
    client.post(SOURCES, {"own-numista_clear": "on"})
    assert not Connection.objects.exists()


def test_an_older_key_is_removed_or_given_to_everyone_by_whose_it_is(client, people, family):
    sams = Connection.objects.create(service="igdb", user=people["sam"], secret="hush", settings={"id": "sams"})
    alexs = Connection.objects.create(service="igdb", user=people["alex"], secret="tell", settings={"id": "alexs"})
    shared = Connection.objects.create(service="tmdb", family=family, secret="family")
    client.force_login(people["sam"])  # in the family, but doesn't manage it
    page = client.get(SOURCES).text
    assert "With a key from The family" in _part(page, "tmdb") and f"remove-{shared.pk}" not in page
    assert f"remove-{sams.pk}" in page and "share-" not in page
    client.post(SOURCES, {f"share-{sams.pk}": "on", f"remove-{shared.pk}": "on", f"remove-{alexs.pk}": "on"})
    assert Connection.objects.count() == 3 and not siteconfig.get("igdb_client_secret")

    client.force_login(people["alex"])
    page = client.get(SOURCES).text
    assert f"share-{alexs.pk}" in page and f"share-{shared.pk}" in page and f"remove-{sams.pk}" not in page
    client.post(SOURCES, {f"share-{alexs.pk}": "on"})
    assert connections.of_server("igdb") == ("alexs", "tell")
    assert set(Connection.objects.all()) == {sams, shared}
    client.force_login(people["sam"])
    assert "It isn't used any more" in client.get(SOURCES).text.replace("&#x27;", "'")
    client.post(SOURCES, {f"remove-{sams.pk}": "on"})
    assert Connection.objects.get() == shared


def test_a_family_key_with_two_managers_is_not_ones_to_give_away(client, people, family):
    shared = Connection.objects.create(service="tmdb", family=family, secret="family")
    family.people.create(user=people["robin"], manager=True)
    client.force_login(people["alex"])
    page = client.get(SOURCES).text
    assert f"remove-{shared.pk}" in page and f"share-{shared.pk}" not in page


def test_metron_is_only_asked_with_ones_own_token(client, people):
    client.force_login(people["alex"])
    client.post(SOURCES, {"metron_token": "servers", "own-metron": "alexs"})
    assert "With your own key" in _part(client.get(SOURCES).text, "metron")
    client.force_login(people["robin"])
    page = _part(client.get(SOURCES).text, "metron")
    assert "Needs a key of your own" in page and "own-metron" in page
    assert [_used(people[name], "metron")[1] for name in ("alex", "robin")] == ["alexs", ""]
    assert _used(None, "metron")[1] == ""


def _give_metron_tokens():
    give = import_module("hoardstuff.connections.migrations.0003_own_metron_tokens").give_metron_tokens_to_their_people
    give(apps, SimpleNamespace(connection=connection))
    assert not Setting.objects.filter(key="metron_token").exists()
    return dict(Connection.objects.filter(service="metron").values_list("user__username", "secret"))


def test_metron_tokens_from_before_go_to_the_one_person_they_can_be_of(people, family):
    Setting.objects.create(key="metron_token", value="servers")
    Connection.objects.create(service="tmdb", family=family, secret="stays")
    assert _give_metron_tokens() == {"alex": "servers"}
    Setting.objects.create(key="metron_token", value="another")
    Connection.objects.create(service="metron", family=family, secret="familys")
    assert _give_metron_tokens() == {"alex": "servers"}  # they have one
    assert Connection.objects.filter(service="tmdb").exists()


def test_a_metron_token_that_can_be_of_two_people_is_removed(people, family):
    people["robin"].is_staff = True
    people["robin"].save()
    family.people.create(user=people["robin"], manager=True)
    Setting.objects.create(key="metron_token", value="servers")
    Connection.objects.create(service="metron", family=family, secret="familys")
    assert _give_metron_tokens() == {}


def test_a_familys_keys_go_with_it(client, people, family):
    Connection.objects.create(service="tmdb", family=family, secret="family")
    client.force_login(people["alex"])
    client.post(reverse("group_delete", args=[family.pk]))
    assert not type(family).objects.exists() and not Connection.objects.exists()
