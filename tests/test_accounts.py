import re

import pytest
from django.urls import reverse

from hoardstuff import siteconfig
from hoardstuff.accounts import guesses, middleware
from hoardstuff.accounts.models import User

ACCOUNT = {"name": "Alex", "username": "Alex", "password": "a-long-secret", "address": "Alex@Example.org"}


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


def _sign_in(client, username, address, password="wrong", **more):
    return client.post(reverse("login"), {"username": username, "password": password}, REMOTE_ADDR=address, **more)


def _refused(answer) -> bool:
    return "Too many wrong passwords" in answer.text


@pytest.fixture
def no_hashing(monkeypatch):
    """Checking a password is slow on purpose, and these tests try many."""
    monkeypatch.setattr("django.contrib.auth.forms.authenticate", lambda request, **given: None)


def test_one_address_cannot_try_many_names(client, people, no_hashing):
    for number in range(guesses.HERE):
        assert not _refused(_sign_in(client, f"name{number}", "203.0.113.5"))
    assert _refused(_sign_in(client, "another", "203.0.113.5"))
    assert not _refused(_sign_in(client, "another", "203.0.113.6"))


def test_another_address_of_the_same_connection_does_not_help(client, people, no_hashing):
    for number in range(guesses.HERE_AT_NAME):
        assert not _refused(_sign_in(client, "robin", f"2001:db8:1:2::{number + 1}"))
    assert _refused(_sign_in(client, "robin", "2001:db8:1:2:ffff::1"))


def test_guessing_from_everywhere_stops_but_the_person_still_gets_in(client, people):
    _sign_in(client, "robin", "198.51.100.7", "a-long-secret")
    client.logout()
    home = "198.51.100.8"
    _sign_in(client, "robin", home, "a-long-secret")
    client.cookies.clear()  # still signed in there, in another browser
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("django.contrib.auth.forms.authenticate", lambda request, **given: None)
        for number in range(guesses.AT_NAME):
            _sign_in(client, "robin", f"203.0.113.{number}")
    assert _refused(_sign_in(client, "robin", "192.0.2.1", "a-long-secret"))
    assert _sign_in(client, "Robin", home, "a-long-secret").status_code == 302


def test_an_unknown_proxy_does_not_lock_everyone_out(client, people, no_hashing):
    for number in range(guesses.HERE + 5):
        answer = _sign_in(client, f"name{number}", "172.18.0.5", HTTP_X_FORWARDED_FOR="203.0.113.5")
        assert not _refused(answer)


def test_signing_in_gives_the_tries_back(client, people):
    for _ in range(guesses.HERE + 5):
        client.cookies.clear()
        assert _sign_in(client, "robin", "203.0.113.5", "a-long-secret").status_code == 302


def test_what_strangers_send_is_limited(client, people):
    too_much = {"username": "robin", "password": "x" * middleware.BodyLimitMiddleware.STRANGER}
    assert client.post(reverse("login"), too_much).status_code == 413
    client.force_login(people["robin"])
    assert client.post(reverse("account"), too_much).status_code == 200


def test_strangers_do_not_see_the_version(client, people):
    from hoardstuff import BUILD

    siteconfig.save("open_signup", "true")
    shown = [client.get(reverse(name)).text for name in ("login", "signup")]
    assert not any(BUILD in page for page in shown)


def test_only_people_who_run_the_server_reach_its_pages(client, people):
    client.force_login(people["robin"])
    for name in ("people", "settings"):
        assert client.get(reverse(name)).status_code == 403
    assert client.post(reverse("person_action", args=[people["sam"].pk]), {"action": "admin"}).status_code == 403


def test_new_person_picks_a_password_with_a_link_that_works_once(client, people):
    client.force_login(people["alex"])
    page = client.post(reverse("people"), {"name": "Kim", "username": "kim", "address": "kim@example.org"}).text
    link = re.search(r"http://testserver(/welcome/[^\"]+)", page)[1]
    client.logout()
    new = {"new_password1": "another-long-one", "new_password2": "another-long-one"}
    assert client.post(link, new).url == "/"
    assert client.get("/").wsgi_request.user.username == "kim"
    client.logout()
    assert client.get(link).status_code == 410


def test_blocked_person_cannot_sign_in(client, people):
    client.force_login(people["alex"])
    said = client.post(reverse("person_action", args=[people["robin"].pk]), {"action": "disable"}, follow=True).text
    assert "sign in any more. Their collections are kept." in said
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
    client.post(reverse("account"), {"name": "Rob", "theme": "library", "mode": "dark"})
    assert 'data-mode="dark"' in client.get("/").text
    new = {"old_password": "a-long-secret", "new_password1": "another-long-one", "new_password2": "another-long-one"}
    client.post(reverse("account"), {"form": "password", **new})
    people["robin"].refresh_from_db()
    assert people["robin"].check_password("another-long-one") and people["robin"].name == "Rob"
    assert client.get("/").status_code == 200  # still signed in


def test_a_form_sent_after_being_signed_out_says_so_and_leads_back(client, people, book):
    page, move = f"http://testserver{reverse('item', args=[book.pk])}", reverse("item_move", args=[book.pk])
    answer = client.post(move, headers={"referer": page})
    assert answer.url == f"{reverse('login')}?next={reverse('item', args=[book.pk])}"
    assert "You were signed out, so nothing is changed" in client.get(answer.url).text
    for elsewhere in ("https://evil.example/x", "http://testserver//evil.example", ""):
        assert client.post(move, headers={"referer": elsewhere}).url == f"{reverse('login')}?next=/"
