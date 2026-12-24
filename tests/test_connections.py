from datetime import timedelta

import pytest
from django.contrib.auth.models import AnonymousUser
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from hoardstuff import connections, jobs, siteconfig
from hoardstuff.connections.models import Connection
from hoardstuff.jobs.models import Job

pytestmark = pytest.mark.django_db


def test_the_nearest_key_counts(people, family):
    siteconfig.save("tmdb_key", "server")
    Connection.objects.create(service="tmdb", family=family, secret="family")
    Connection.objects.create(service="tmdb", user=people["alex"], secret="alex")

    def used(person):
        with connections.asking_as(person):
            return connections.key("tmdb")

    assert [used(people[name]) for name in ("alex", "sam", "robin")] == ["alex", "family", "server"]
    assert used(AnonymousUser()) == used(None) == connections.key("tmdb") == "server"
    family.kind = "friends"
    family.save()
    assert used(people["sam"]) == "server"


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


def test_people_keep_their_own_keys_and_managers_the_familys(client, people, family):
    url, key = reverse("keys"), "a-long-secret-key-1234"
    client.force_login(people["sam"])  # in the family, but doesn't manage it
    client.post(url, {"holder": "me", "service": "tmdb", "secret": key})
    assert Connection.objects.get().user == people["sam"]
    page = client.get(url).text
    assert key not in page and "ends in 1234" in page
    assert client.post(url, {"holder": family.pk, "service": "tmdb", "secret": key}).status_code == 404
    assert client.post(url, {"holder": "me", "service": "nonsense", "secret": key}).status_code == 404
    client.post(url, {"holder": "me", "service": "tmdb", "secret": ""})
    assert Connection.objects.get().secret == key
    client.post(url, {"holder": "me", "service": "tmdb", "forget": "1"})
    assert not Connection.objects.exists()

    client.force_login(people["alex"])
    client.post(url, {"holder": family.pk, "service": "bgg", "secret": key})
    assert Connection.objects.get().family == family
    client.force_login(people["sam"])
    assert "The family has one" in client.get(url).text


def test_saving_an_empty_box_says_so(client, people):
    client.force_login(people["alex"])
    page = client.post(reverse("keys"), {"holder": "me", "service": "tmdb", "secret": " "}, follow=True).text
    assert "Fill in the" in page and not Connection.objects.exists()


def test_a_familys_keys_go_with_it(client, people, family):
    Connection.objects.create(service="tmdb", family=family, secret="family")
    client.force_login(people["alex"])
    client.post(reverse("group_delete", args=[family.pk]))
    assert not type(family).objects.exists() and not Connection.objects.exists()
