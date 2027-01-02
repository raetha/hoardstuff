"""Letting in an app that someone signs in to. An app plays its part here as RFC 6749, 7636, 7591, 8414 and 9207 say."""

import base64
import hashlib
import secrets
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.utils import timezone

from hoardstuff.api import oauth, tokens
from hoardstuff.api.models import Grant, Token

pytestmark = pytest.mark.django_db
HOME = "com.example.app:/back"


class App:
    """An app on a phone. *person* is the browser that it opens."""

    def __init__(self, *addresses: str):
        self.client, self.home = Client(), (addresses or (HOME,))[0]
        sent = {"client_name": "Shelf Reader", "redirect_uris": list(addresses or (HOME,))}
        self.about = self.client.get("/.well-known/oauth-authorization-server").json()
        answer = self.client.post(self.about["registration_endpoint"], sent, content_type="application/json")
        assert answer.status_code == 201, answer.content
        self.id = answer.json()["client_id"]
        self.verifier = secrets.token_urlsafe(48)

    def asks(self, **more) -> dict:
        challenge = base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest()).rstrip(b"=").decode()
        sent = {
            "client_id": self.id, "redirect_uri": self.home, "response_type": "code", "scope": "read change",
            "state": "xyz", "code_challenge": challenge, "code_challenge_method": "S256",
        } | more  # fmt: skip
        return {name: value for name, value in sent.items() if value is not None}

    def page(self, person, **more):
        return person.get(self.about["authorization_endpoint"], self.asks(**more))

    def answer(self, person, sent: dict, **more) -> dict:
        """What comes back to the app when someone presses a button."""
        there = person.post(self.about["authorization_endpoint"], sent, query_params=self.asks(**more))
        assert there.status_code == 302, there.content
        return told(there, more.get("redirect_uri", self.home))

    def token(self, status: int = 200, **sent) -> dict:
        answer = self.client.post(self.about["token_endpoint"], {"client_id": self.id} | sent)
        assert answer.status_code == status and answer["Cache-Control"] == "no-store", answer.content
        return answer.json()

    def trades(self, code: str, status: int = 200, **more) -> dict:
        sent = {"code": code, "redirect_uri": self.home, "code_verifier": self.verifier} | more
        return self.token(status, grant_type="authorization_code", **sent)

    def renews(self, refresh: str, status: int = 200) -> dict:
        return self.token(status, grant_type="refresh_token", refresh_token=refresh)

    def gets_in(self, person, changes: str = "yes") -> dict:
        return self.trades(self.answer(person, {"changes": changes})["code"])

    def uses(self, token: dict) -> int:
        headers = {"Authorization": f"Bearer {token['access_token']}"}
        return self.client.get("/api/v1/", headers=headers).status_code


def told(answer, home: str) -> dict:
    assert answer["Location"].startswith(home)
    return {name: values[0] for name, values in parse_qs(urlsplit(answer["Location"]).query).items()}


@pytest.fixture
def person(robin):
    """Robin, who just gave their password."""
    session = robin.session
    session["confirmed_at"] = timezone.now().timestamp()
    session.save()
    return robin


@pytest.fixture
def app(people):
    return App()


# ---- the whole way


def test_the_whole_way(app, person, people, outbox):
    page = app.page(person)
    assert page.status_code == 200 and "com.example.app" in page.content.decode()
    assert "form-action 'self' com.example.app:;" in page["Content-Security-Policy"]
    answer = app.answer(person, {"changes": "yes"})
    assert answer["state"] == "xyz" and answer["iss"] == app.about["issuer"]
    assert not tokens.of(people["robin"]).exists()  # until the app comes for it
    token = app.trades(answer["code"])
    assert (token["token_type"], token["scope"], token["expires_in"]) == ("Bearer", "read change", 3600)
    assert app.uses(token) == 200
    assert "Shelf Reader" in person.get("/account/").content.decode()
    assert "Shelf Reader" in outbox[0].body
    row = Token.objects.get()
    assert row.changes and token["access_token"] not in str(row.__dict__) + str(row.grant.__dict__)


def test_someone_can_say_that_it_only_looks(app, person):
    token = app.gets_in(person, changes="")
    assert token["scope"] == "read" and not Token.objects.get().changes


def test_an_app_gets_no_more_than_it_asks_for(app, person):
    assert "changes" not in app.page(person, scope="read").context["form"].fields
    token = app.trades(app.answer(person, {"changes": "yes"}, scope="read")["code"])
    assert token["scope"] == "read" and not Token.objects.get().changes


def test_saying_no(app, person):
    answer = app.answer(person, {"no": "1"})
    assert answer["error"] == "access_denied" and answer["state"] == "xyz" and not Token.objects.exists()


def test_signing_in_comes_first(app, client, people):
    answer = app.page(client)
    assert answer.status_code == 302 and answer["Location"].startswith("/login/?next=/account/programs/allow/")
    client.force_login(people["robin"])
    session = client.session
    session["confirmed_at"] = 0
    session.save()
    assert app.page(client)["Location"] == "/account/confirm/"
    assert client.session["confirming"].endswith("code_challenge_method=S256")  # with all that it asked


# ---- where answers go


@pytest.mark.parametrize(
    "address",
    ["https://my.home-assistant.io/redirect/oauth", "http://127.0.0.1:8080/x?y=1", "http://[::1]/", "app.example:/"],
)
def test_where_answers_may_go(person, address):
    app = App(address)
    assert app.page(person).status_code == 200
    there = person.post(app.about["authorization_endpoint"], {}, query_params=app.asks())["Location"]
    assert there.startswith(address) and "code=" in there and there.count("?") == 1


@pytest.mark.parametrize(
    "address",
    [
        "http://example.org/", "javascript:alert(1)", "data:text/html,x", "myapp:/", "https://", "//example.org",
        "https://me@example.org/", "https://example.org/#x", "http://127.0.0.1.example.org/", "https://example.org/ x",
        "https://example.org:x/", "http://localhost@example.org/", "https://example.org\\@x/", "", None, 3,
        "https://example.org/" + "x" * 500, "com.example.app:/\r\nX: y",
    ],
)  # fmt: skip
def test_where_answers_may_not_go(client, people, address):
    sent = {"client_name": "App", "redirect_uris": [address]}
    answer = client.post("/api/oauth/register", sent, content_type="application/json")
    assert answer.status_code == 400 and answer.json()["error"] == "invalid_redirect_uri"


@pytest.mark.parametrize("sent", ["", "[]", "3", "{}", '{"redirect_uris": ["https://a.example/"]}', "[" * 99999])
def test_an_app_that_says_nothing_useful(client, people, sent):
    answer = client.post("/api/oauth/register", sent, content_type="application/json")
    assert answer.status_code == 400 and answer.json()["error"].startswith("invalid_")


def test_nobody_is_sent_to_an_address_that_the_app_did_not_name(app, person):
    for more in ({"redirect_uri": "com.example.app:/other"}, {"redirect_uri": None}, {"client_id": "made-up"}):
        answer = app.page(person, **more)
        assert answer.status_code == 400 and "Location" not in answer
    other = App("http://127.0.0.1/back")
    assert other.page(person, redirect_uri="http://127.0.0.1:51234/back").status_code == 200
    assert other.page(person, redirect_uri="http://127.0.0.1:51234/else").status_code == 400
    assert App("https://a.example/").page(person, redirect_uri="https://a.example:444/").status_code == 400


@pytest.mark.parametrize(
    ("more", "error"),
    [
        ({"response_type": "token"}, "unsupported_response_type"),
        ({"code_challenge": None}, "invalid_request"),
        ({"code_challenge": "short"}, "invalid_request"),
        ({"code_challenge_method": "plain"}, "invalid_request"),
        ({"code_challenge_method": None}, "invalid_request"),
    ],
)
def test_the_app_hears_what_is_wrong(app, person, more, error):
    answer = told(app.page(person, **more), HOME)
    assert answer["error"] == error and answer["state"] == "xyz" and answer["iss"]


def test_the_page_needs_its_own_form(app, people):
    """No other site can press the button."""
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(people["robin"])
    session = strict.session
    session["confirmed_at"] = timezone.now().timestamp()
    session.save()
    answer = strict.post("/account/programs/allow/", {"changes": "yes"}, query_params=app.asks())
    assert answer.status_code == 403 and not Token.objects.exists()
    assert app.page(strict)["X-Frame-Options"] == "DENY"


# ---- codes


def test_a_code_works_once(app, person):
    code = app.answer(person, {"changes": "yes"})["code"]
    token = app.trades(code)
    assert app.trades(code, 400)["error"] == "invalid_grant"
    assert app.uses(token) == 401 and not Token.objects.exists()


@pytest.mark.parametrize(
    "wrong", [{"code_verifier": "x" * 43}, {"code_verifier": ""}, {"redirect_uri": "x"}, {"client_id": "x"}]
)
def test_a_code_is_only_for_who_asked(app, person, wrong):
    code = app.answer(person, {"changes": "yes"})["code"]
    assert app.trades(code, 400, **wrong)["error"] == "invalid_grant"
    app.trades(code, 400)  # nobody gets a second guess


def test_a_code_runs_out(app, person):
    code = app.answer(person, {"changes": "yes"})["code"]
    Token.objects.update(created_at=timezone.now() - timedelta(minutes=6))
    app.trades(code, 400)


def test_a_code_opens_nothing_by_itself(app, person):
    code = app.answer(person, {"changes": "yes"})["code"]
    assert app.uses({"access_token": code}) == 401 and app.uses({"access_token": f"hoard_{code}"}) == 401


# ---- the next token


def test_the_next_token(app, person):
    first = app.gets_in(person)
    Token.objects.update(works_until=timezone.now())
    assert app.uses(first) == 401
    second = app.renews(first["refresh_token"])
    assert app.uses(second) == 200 and app.uses(first) == 401


def test_an_answer_that_got_lost(app, person):
    first = app.gets_in(person)
    app.renews(first["refresh_token"])  # which never came through
    again = app.renews(first["refresh_token"])
    assert app.uses(again) == 200
    assert app.uses(app.renews(again["refresh_token"])) == 200


def test_a_stolen_refresh_token(app, person):
    first = app.gets_in(person)
    second = app.renews(first["refresh_token"])
    assert app.uses(second) == 200
    assert app.renews(first["refresh_token"], 400)["error"] == "invalid_grant"
    assert app.uses(second) == 401
    app.renews(second["refresh_token"], 400)


def test_a_refresh_token_opens_nothing_by_itself(app, person):
    token = app.gets_in(person)
    assert app.uses({"access_token": token["refresh_token"]}) == 401
    app.renews(token["access_token"], 400)


def test_a_refresh_token_is_of_one_app(app, person):
    token = app.gets_in(person)
    App("other.app:/").renews(token["refresh_token"], 400)


# ---- and out again


def test_taking_it_back(app, person):
    token = app.gets_in(person)
    person.post(f"/account/programs/{Token.objects.get().pk}/remove/")
    assert app.uses(token) == 401
    app.renews(token["refresh_token"], 400)


@pytest.mark.parametrize("which", ["access_token", "refresh_token"])
def test_signing_out_in_the_app(app, person, people, which):
    Token.objects.create(user=people["robin"], name="Script", digest=oauth._digest("by-hand"))
    token = app.gets_in(person)
    for sent in (token[which], token[which], "by-hand", ""):  # an unknown one is fine too
        assert app.client.post(app.about["revocation_endpoint"], {"token": sent}).status_code == 200
    assert app.uses(token) == 401 and Token.objects.get().name == "Script"


def test_someone_who_may_not_sign_in_any_more(app, person, people):
    token = app.gets_in(person)
    get_user_model().objects.filter(pk=people["robin"].pk).update(is_active=False)
    assert app.uses(token) == 401
    app.renews(token["refresh_token"], 400)


def test_what_nobody_uses_goes(app, person, people):
    Token.objects.create(user=people["robin"], name="Script", digest="x", ends_on=timezone.localdate())
    app.answer(person, {"changes": "yes"})
    Token.objects.filter(grant__used=False).update(created_at=timezone.now() - timedelta(minutes=6))
    token = app.gets_in(person)
    oauth.forget_apps()
    assert Grant.objects.count() == 1 and Token.objects.count() == 2
    Token.objects.update(ends_on=timezone.localdate() - timedelta(days=1))
    app.renews(token["refresh_token"], 400)
    app.gets_in(person)
    Token.objects.update(ends_on=timezone.localdate() - timedelta(days=1))
    oauth.forget_apps()
    assert Token.objects.get().name == "Script"  # people see their own that ran out


def test_other_ways_do_not_exist(app):
    for kind in ("password", "client_credentials", "implicit", ""):
        assert app.token(400, grant_type=kind)["error"] == "unsupported_grant_type"
    assert app.client.get("/api/oauth/token").status_code == 405
