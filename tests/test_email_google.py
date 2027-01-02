import base64
import time
from email import message_from_bytes, policy
from json import loads
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
import requests
from cryptography.hazmat.primitives.asymmetric import rsa
from django.urls import reverse

from hoardstuff import mail, siteconfig
from hoardstuff.mail import google

from .conftest import Answer

DELIVER = mail.deliver  # before the tests take it away
KEY = rsa.generate_private_key(65537, 2048)
ACCOUNT = "hoard@gmail.com"


def sign_in(client, user):
    """For http and https, whose cookies have other names."""
    client.force_login(user)
    client.cookies["__Host-sessionid"] = client.cookies["sessionid"].value


class Google:
    """Google's sign-in and Gmail, made of software."""

    def __init__(self):
        self.scope, self.email, self.refresh = f"openid {google.MAY_SEND}", ACCOUNT, "lasting"
        self.renewed = Answer({"access_token": "for-an-hour"})
        self.gmail = Answer({"id": "1"})
        self.nonce, self.asked = "", []

    def request(self, method, url, data=None, json=None, headers=None, verify=None, **_):
        self.asked.append((url, data or json, headers, verify))
        match url:
            case "https://accounts.google.com/.well-known/openid-configuration":
                return Answer({
                    "issuer": "https://accounts.google.com",
                    "authorization_endpoint": "https://accounts.google.com/o/oauth2/v2/auth",
                    "token_endpoint": "https://oauth2.googleapis.com/token",
                    "revocation_endpoint": "https://oauth2.googleapis.com/revoke",
                    "jwks_uri": "https://www.googleapis.com/oauth2/v3/certs",
                    "id_token_signing_alg_values_supported": ["RS256"],
                })  # fmt: skip
            case "https://www.googleapis.com/oauth2/v3/certs":
                public = loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key()))
                return Answer({"keys": [{**public, "kid": "one", "use": "sig"}]})
            case "https://oauth2.googleapis.com/token" if data["grant_type"] == "refresh_token":
                return self.renewed
            case "https://oauth2.googleapis.com/token":
                now = int(time.time())
                said = {"iss": "https://accounts.google.com", "sub": "1", "aud": "client", "iat": now, "exp": now + 60,
                        "nonce": self.nonce, "email": self.email, "email_verified": True}  # fmt: skip
                token = jwt.encode(said, KEY, "RS256", headers={"kid": "one"})
                given = {"access_token": "a", "id_token": token, "scope": self.scope, "refresh_token": self.refresh}
                return Answer(given)
            case "https://oauth2.googleapis.com/revoke":
                return Answer({})
            case google.SEND:
                return self.gmail
        raise AssertionError(url)

    def sent_to(self, part) -> list:
        return [one for one in self.asked if part in one[0]]

    def connect(self, client):
        gone = client.get(reverse("mail_google"), secure=True)
        self.went = {key: value[0] for key, value in parse_qs(urlsplit(gone.url).query).items()}
        self.nonce = self.went["nonce"]
        given = {"code": "c0de", "state": self.went["state"]}
        return client.get(reverse("mail_google_back"), given, secure=True, follow=True).text


@pytest.fixture
def there(client, people, monkeypatch):
    made = Google()
    monkeypatch.setattr(requests, "request", made.request)
    monkeypatch.setattr(mail, "deliver", DELIVER)
    siteconfig.save("url", "https://hoard.example.org")
    sign_in(client, people["alex"])
    client.post(reverse("mail"), {"mail_google_id": "client", "mail_google_secret": "s3cret", "mail_through": "google"})
    return made


def test_connecting_an_account_and_sending_from_it(client, there):
    assert not mail.ready()
    page = there.connect(client)
    assert f"Email goes out through {ACCOUNT}" in page and f"<strong>{ACCOUNT}</strong>" in page
    assert "lasting" not in page and mail.ready()
    # It asks for no more than sending, and for something that lasts.
    assert there.went["scope"].split() == ["openid", "email", google.MAY_SEND]
    assert there.went["access_type"] == "offline" and "consent" in there.went["prompt"]
    assert there.went["redirect_uri"] == "https://testserver/settings/email/google/back/"

    mail.send("robin@example.org", "test")
    _url, form, _headers, _verify = there.sent_to("/token")[-1]
    assert form["refresh_token"] == "lasting"
    _url, body, headers, _verify = there.sent_to("messages/send")[0]
    assert headers["Authorization"] == "Bearer for-an-hour"
    message = message_from_bytes(base64.urlsafe_b64decode(body["raw"]), policy=policy.default)
    assert message["To"] == "robin@example.org" and message["From"] == f"HoardStuff <{ACCOUNT}>"
    assert "HoardStuff at https://hoard.example.org can send" in message.get_content()

    siteconfig.save("mail_from", "things@example.org")
    mail.send("robin@example.org", "test")
    raw = base64.urlsafe_b64decode(there.sent_to("messages/send")[1][1]["raw"])
    assert message_from_bytes(raw)["From"] == "HoardStuff <things@example.org>"


@pytest.mark.parametrize(("what", "value", "words"), [("scope", "openid", "tick that box"),
                                                      ("refresh", None, "lasting access")])  # fmt: skip
def test_half_an_answer_connects_nothing(client, there, what, value, words):
    setattr(there, what, value)
    assert words in there.connect(client)
    assert not siteconfig.get("mail_google_token") and not mail.ready()


def test_an_answer_only_counts_for_who_asked(client, there):
    given = {"code": "c0de", "state": "made-up"}
    assert "started in another tab" in client.get(reverse("mail_google_back"), given, secure=True, follow=True).text
    # One that was started for signing in isn't one for sending.
    siteconfig.save("google_client_id", "client")
    siteconfig.save("google_client_secret", "s3cret")
    gone = client.get(reverse("sso_start", args=["google"]), secure=True)
    given["state"] = parse_qs(urlsplit(gone.url).query)["state"][0]
    client.get(reverse("mail_google_back"), given, secure=True)
    assert not there.sent_to("/token") and not siteconfig.get("mail_google_token")


def test_what_ends_a_connection(client, there):
    there.connect(client)
    there.connect(client)
    assert not there.sent_to("/revoke")  # the same account: that would end the new one as well
    there.email, there.refresh = "other@gmail.com", "newer"
    there.connect(client)
    assert there.sent_to("/revoke")[0][1] == {"token": "lasting"}
    same = {"mail_google_id": "client", "mail_through": "google"}
    client.post(reverse("mail"), same)
    assert siteconfig.get("mail_google_token") == "newer" and siteconfig.get("mail_google_secret") == "s3cret"
    client.post(reverse("mail"), {**same, "mail_google_id": "another"})
    assert there.sent_to("/revoke")[1][1] == {"token": "newer"}
    assert not siteconfig.get("mail_google_token") and not siteconfig.get("mail_google_address")
    client.post(reverse("mail"), same)
    there.connect(client)
    client.post(reverse("mail"), {"action": "disconnect"})
    assert len(there.sent_to("/revoke")) == 3 and not mail.ready()


@pytest.mark.parametrize(
    ("renewed", "gmail", "words"),
    [
        (Answer({"error": "invalid_grant"}, 400), None, "Connect it again"),
        (Answer({"error": "invalid_client"}, 401), None, "client ID and secret"),
        (Answer(b"<html>", 502), None, "error 502"),
        (None, Answer({"error": {"errors": [{"reason": "accessNotConfigured"}]}}, 403), "Gmail API isn't turned on"),
        (None, Answer({"error": {"errors": [{"reason": "dailyLimitExceeded"}]}}, 403), "as much as it may"),
        (None, Answer({"error": {"message": "Insufficient Permission"}}, 403), "Connect it again"),
        (None, Answer(b"", 429), "too many requests"),
        (None, Answer({"error": "odd"}, 400), "error 400"),
    ],
)
def test_a_refusal_says_what_to_do(client, there, renewed, gmail, words):
    there.connect(client)
    there.renewed, there.gmail = renewed or there.renewed, gmail or there.gmail
    with pytest.raises(mail.Unsent, match=words):
        mail.send("robin@example.org", "test")
    assert words in mail.problem()


def test_a_mail_server_can_be_chosen_again(client, there, monkeypatch):
    there.connect(client)
    given = {"mail_google_id": "client", "mail_through": "server", "mail_host": "smtp.example.org",
             "mail_from": "me@example.org"}  # fmt: skip
    client.post(reverse("mail"), given)
    used = []
    monkeypatch.setattr(mail, "_server", lambda current: used.append(current["mail_host"]) or Server())
    mail.send("robin@example.org", "test")
    assert used == ["smtp.example.org"] and not there.sent_to("messages/send")
    assert siteconfig.get("mail_google_token") == "lasting"  # to go back without connecting again


class Server:
    def send_messages(self, messages):
        pass


def test_where_connecting_cannot_work(client, there, people):
    assert "https address" in client.get(reverse("mail_google"), follow=True).text
    siteconfig.save("mail_google_secret", "")
    assert "client ID and secret first" in client.get(reverse("mail_google"), secure=True, follow=True).text
    sign_in(client, people["robin"])
    for name in ("mail_google", "mail_google_back"):
        assert client.get(reverse(name), secure=True).status_code == 403


def test_an_own_authority_is_not_asked_about_google(client, there, monkeypatch):
    monkeypatch.setenv("HOARDSTUFF_SSO_CA_FILE", "/own.pem")
    there.connect(client)
    assert {verify for *_, verify in there.asked} == {True}
