import re

import pytest
from django.urls import reverse

from hoardstuff import siteconfig
from hoardstuff.accounts.models import User

ACCOUNT = {"name": "Alex", "username": "Alex", "password": "a-long-secret"}


@pytest.mark.django_db
def test_first_visit_makes_the_account_that_runs_the_server(client):
    assert client.get("/").url == reverse("setup")
    assert client.post(reverse("setup"), ACCOUNT).url == "/"
    user = User.objects.get()
    assert user.is_staff and user.username == "alex"
    assert client.get("/").status_code == 200


def test_setup_is_closed_once_someone_has_an_account(client, people):
    assert client.post(reverse("setup"), {**ACCOUNT, "username": "mallory"}).url == "/"
    assert not User.objects.filter(username="mallory").exists()


@pytest.mark.django_db
def test_weak_first_password_is_refused(client):
    assert "too short" in client.post(reverse("setup"), {**ACCOUNT, "password": "short"}).text
    assert not User.objects.exists()


@pytest.mark.parametrize("name", ["home", "types", "people", "settings", "account", "search"])
def test_pages_need_an_account(client, people, name):
    assert client.get(reverse(name)).url.startswith(reverse("login"))


def test_username_works_in_any_case(client, people):
    client.post(reverse("login"), {"username": "ROBIN", "password": "a-long-secret"})
    assert client.get("/").status_code == 200


def test_many_wrong_passwords_lock_the_name_for_a_while(client, people):
    for _ in range(10):
        client.post(reverse("login"), {"username": "robin", "password": "wrong"})
    answer = client.post(reverse("login"), {"username": "robin", "password": "a-long-secret"})
    assert "Too many wrong passwords" in answer.text


def test_only_people_who_run_the_server_reach_its_pages(client, people):
    client.force_login(people["robin"])
    for name in ("people", "settings"):
        assert client.get(reverse(name)).status_code == 403
    assert client.post(reverse("person_action", args=[people["sam"].pk]), {"action": "admin"}).status_code == 403


def test_new_person_picks_a_password_with_a_link_that_works_once(client, people):
    client.force_login(people["alex"])
    page = client.post(reverse("people"), {"name": "Kim", "username": "kim"}).text
    link = re.search(r"http://testserver(/welcome/[^\"]+)", page)[1]
    client.logout()
    new = {"new_password1": "another-long-one", "new_password2": "another-long-one"}
    assert client.post(link, new).url == "/"
    assert client.get("/").wsgi_request.user.username == "kim"
    client.logout()
    assert client.get(link).status_code == 410


def test_blocked_person_cannot_sign_in(client, people):
    client.force_login(people["alex"])
    client.post(reverse("person_action", args=[people["robin"].pk]), {"action": "disable"})
    client.logout()
    client.post(reverse("login"), {"username": "robin", "password": "a-long-secret"})
    assert client.get("/").status_code == 302


def test_nobody_can_lock_themselves_out(client, people):
    client.force_login(people["alex"])
    client.post(reverse("person_action", args=[people["alex"].pk]), {"action": "disable"})
    people["alex"].refresh_from_db()
    assert people["alex"].is_active


def test_signup_is_closed_until_the_setting_opens_it(client, people):
    form = {**ACCOUNT, "username": "kim"}
    assert client.post(reverse("signup"), form).status_code == 404
    siteconfig.save("open_signup", "true")
    assert client.post(reverse("signup"), form).status_code == 302
    assert not User.objects.get(username="kim").is_staff


def test_changing_name_colours_and_password(client, people):
    client.force_login(people["robin"])
    client.post(reverse("account"), {"name": "Rob", "theme": "dark"})
    assert 'data-theme="dark"' in client.get("/").text
    new = {"old_password": "a-long-secret", "new_password1": "another-long-one", "new_password2": "another-long-one"}
    client.post(reverse("account"), {"form": "password", **new})
    people["robin"].refresh_from_db()
    assert people["robin"].check_password("another-long-one") and people["robin"].name == "Rob"
    assert client.get("/").status_code == 200  # still signed in
