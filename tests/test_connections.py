from datetime import timedelta

import pytest
from django.contrib.auth.models import AnonymousUser
from django.db import IntegrityError, transaction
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
