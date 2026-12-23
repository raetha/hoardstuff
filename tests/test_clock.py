from datetime import UTC, datetime

import pytest
from django.urls import reverse
from django.utils import timezone

from hoardstuff import clock, jobs, siteconfig

LATE = datetime(2026, 12, 23, 22, 5, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _as_it_was():
    yield
    timezone.deactivate()


def test_times_are_the_servers_until_someone_picks_their_own(people, client):
    siteconfig.save("time_zone", "Asia/Tokyo")
    alex = people["alex"]
    clock.set_for(alex)
    assert clock.moment(LATE) == "24 December 2026, 07:05"
    client.force_login(alex)
    page = client.get(reverse("account")).text
    assert "Same as this server (Asia/Tokyo)" in page
    client.post(
        reverse("account"),
        {"name": "Alex", "theme": "library", "mode": "auto", "time_zone": "America/New_York", "hours": "12"},
    )
    alex.refresh_from_db()
    clock.set_for(alex)
    assert clock.moment(LATE) == "23 December 2026, 5:05 PM"
    # An email to someone goes by their clock, whoever caused it.
    assert clock.moment(LATE, people["robin"]) == "24 December 2026, 07:05"
    assert clock.moment(None) == ""


def test_the_day_is_the_one_where_you_are(people, client, monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: LATE)
    siteconfig.save("time_zone", "Asia/Tokyo")
    client.force_login(people["alex"])
    assert client.get(reverse("report")).context["today"].isoformat() == "2026-12-24"


def test_work_that_happens_by_itself_goes_by_the_servers_clock(db, monkeypatch):
    siteconfig.save("time_zone", "Asia/Tokyo")
    seen = []
    monkeypatch.setattr(jobs, "JOBS", {})
    jobs.every(minutes=5)(lambda: seen.append(timezone.get_current_timezone_name()))
    jobs.run_due()
    assert seen == ["Asia/Tokyo"]


def test_a_time_zone_nobody_knows_is_ignored(db, monkeypatch):
    monkeypatch.setenv("HOARDSTUFF_TIME_ZONE", "Mars/Olympus")
    clock.set_for(None)
    assert timezone.get_current_timezone_name() == clock.DEFAULT_ZONE


def test_zones_are_grouped_and_none_is_lost():
    areas = dict(clock.by_area(clock.ZONES))
    assert ("America/New_York", "New York") in areas["America"]
    assert ("America/Argentina/Ushuaia", "Argentina/Ushuaia") in areas["America"]
    assert sum(map(len, areas.values())) == len(clock.ZONES) == len(dict(clock.ZONES))
