import base64
import json
import re
import time
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
import requests
from cryptography.hazmat.primitives.asymmetric import mldsa, rsa
from django.urls import reverse

from hoardstuff import siteconfig
from hoardstuff.accounts import two_step
from hoardstuff.accounts.models import User
from hoardstuff.sso import issuer, openid
from hoardstuff.sso.models import Identity

from .conftest import Answer

PASSWORD = {"username": "robin", "password": "a-long-secret"}
KEYS = [rsa.generate_private_key(65537, 2048) for _ in range(2)]


class Elsewhere:
    """A sign-in service made of software."""

    issuer = "https://auth.example.org/application/o/hoardstuff/"

    def __init__(self):
        self.key, self.names = KEYS[0], "one"
        self.about = {
            "issuer": self.issuer,
            "authorization_endpoint": "https://auth.example.org/authorize/",
            "token_endpoint": "https://auth.example.org/token/",
            "jwks_uri": "https://auth.example.org/jwks/",
            "userinfo_endpoint": "https://auth.example.org/userinfo/",
            "id_token_signing_alg_values_supported": ["RS256"],
        }
        self.person = {"sub": "a1", "preferred_username": "robin.r", "name": "Robin R", "email": "robin@example.org"}
        self.more, self.token, self.asked, self.down = {}, {}, [], False

    def request(self, method, url, data=None, headers=None, **more):
        self.asked.append((url, data, headers, more))
        if self.down:
            raise requests.ConnectionError
        match urlsplit(url).path:
            case "/application/o/hoardstuff/.well-known/openid-configuration":
                return Answer(self.about)
            case "/jwks/":
                public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
                return Answer({"keys": [{**public, "kid": self.names, "use": "sig"}]})
            case "/userinfo/":
                return Answer(self.more)
            case "/token/":
                return Answer(self.token) if self.token.get("id_token") else Answer({"error": "invalid_grant"}, 400)
        return Answer(b"", 404)

    def sign(self, nonce, key=None, algorithm="RS256", kid=None, **claims):
        now = int(time.time())
        said = {"iss": self.issuer, "aud": "hoard", "iat": now, "exp": now + 300, "nonce": nonce, "auth_time": now}
        said = {k: v for k, v in {**said, **self.person, **claims}.items() if v is not None}
        self.token = {
            "access_token": "opens-userinfo",
            "id_token": jwt.encode(
                said, None if algorithm == "none" else key or self.key, algorithm, headers={"kid": kid or self.names}
            ),
        }

    def visit(self, client, service="sso", start="", answer=None, **claims):
        """Goes there from HoardStuff, signs in and comes back."""
        gone = client.get(reverse("sso_start", args=[service]) + start)
        self.went = {k: v[0] for k, v in parse_qs(urlsplit(gone.url).query).items()}
        self.sign(**{"nonce": self.went["nonce"], **claims})
        given = {"code": "c0de", "state": self.went["state"], **(answer or {})}
        return client.get(reverse("sso_back", args=[service]), given)


@pytest.fixture
def there(people, monkeypatch):
    made = Elsewhere()
    monkeypatch.setattr(requests, "request", made.request)
    for key, value in (("issuer", made.issuer), ("client_id", "hoard"), ("client_secret", "s3cret:/")):
        siteconfig.save(f"sso_{key}", value)
    return made


@pytest.fixture
def linked(there, people):
    """Robin's account there opens the one here."""
    digest = Identity.digest_of(there.issuer, "a1")
    return Identity.objects.create(user=people["robin"], issuer=there.issuer, digest=digest)


def who(client):
    page = client.get(reverse("account"))
    return re.search(r"You sign in as “(.+?)”", page.text)[1] if page.status_code == 200 else None


def notes(client) -> str:
    page = client.get(reverse("login"), follow=True).text
    return " ".join(re.findall(r'<li class="(?:error|success)">(.+?)</li>', page)).replace("&#x27;", "'")


def test_a_linked_account_signs_in(client, there, linked):
    assert "Sign in with Authentik" in client.get(reverse("login"), {"next": "/types/"}).text
    assert there.visit(client, start="?next=/types/").url == "/types/"
    assert who(client) == "robin"
    linked.refresh_from_db()
    assert linked.last_used and linked.label == "robin@example.org"
    # What went where: a secret only to the service, by the way it asks for, and never in the browser's address.
    assert there.went["code_challenge_method"] == "S256" and "s3cret" not in str(there.went)
    url, form, headers, more = next(one for one in there.asked if "/token/" in one[0])
    assert headers["Authorization"] == "Basic aG9hcmQ6czNjcmV0JTNBJTJG" and "client_secret" not in form
    assert form["code_verifier"] and form["redirect_uri"] == there.went["redirect_uri"]
    assert more["allow_redirects"] is False and more["verify"] is True


def test_it_never_leads_away(client, there, linked):
    assert there.visit(client, start="?next=https://evil.example/").url == "/"


def test_the_secret_in_the_form_where_the_service_wants_that(client, there, linked):
    there.about["token_endpoint_auth_methods_supported"] = ["client_secret_post"]
    there.visit(client)
    _, form, headers, _ = next(one for one in there.asked if "/token/" in one[0])
    assert form["client_secret"] == "s3cret:/" and "Authorization" not in headers
    assert who(client) == "robin"


@pytest.mark.parametrize(
    "wrong",
    [
        {"key": KEYS[1]},
        {"key": "s3cret:/ but long enough for the library not to mind", "algorithm": "HS256"},
        {"algorithm": "none"},
        {"kid": "unknown"},
        {"iss": "https://evil.example/"},
        {"aud": "another-app"},
        {"aud": ["hoard", "another-app"], "azp": "another-app"},
        {"exp": 1000},
        {"exp": None},
        {"iat": 9999999999},
        {"nonce": "from another sign-in"},
        {"nonce": None},
        {"sub": None},
        {"sub": ""},
        {"answer": {"state": "made-up"}},
        {"answer": {"iss": "https://evil.example/"}},
        {"answer": {"error": "access_denied"}},
    ],
    # The keys are new each time, and a test needs the same name in every worker.
    ids=lambda wrong: str({name: "another" if name == "key" else value for name, value in wrong.items()}),
)
def test_an_answer_that_does_not_hold_is_refused(client, there, linked, wrong):
    assert there.visit(client, **wrong).url == reverse("login")
    assert notes(client) and who(client) is None


def test_garbage_is_refused(client, there, linked):
    for token in ("", "a.b.c", None, 5, ["x"]):
        there.visit(client)
        client.logout()
        gone = client.get(reverse("sso_start", args=["sso"]))
        there.token = {"id_token": token}
        state = parse_qs(urlsplit(gone.url).query)["state"][0]
        assert client.get(reverse("sso_back", args=["sso"]), {"code": "x", "state": state}).url == reverse("login")
        assert who(client) is None


def test_an_answer_works_once_and_not_for_long(client, there, linked, monkeypatch):
    answer = {"code": "c0de", "state": "?"}
    there.visit(client)
    client.logout()
    answer["state"] = there.went["state"]
    assert client.get(reverse("sso_back", args=["sso"]), answer).url == reverse("login")
    client.get(reverse("sso_start", args=["sso"]))
    answer["state"] = client.session[openid.UNDER_WAY]["state"]
    later = time.time() + openid.ANSWER_WITHIN + 1
    monkeypatch.setattr(openid.time, "time", lambda: later)
    assert client.get(reverse("sso_back", args=["sso"]), answer).url == reverse("login")
    assert who(client) is None


def test_the_service_can_change_its_key(client, there, linked):
    there.visit(client)
    client.logout()
    there.key, there.names = KEYS[1], "two"
    there.visit(client)
    assert who(client) == "robin"


def test_capitals_count_in_who_someone_is(client, there, linked):
    assert there.visit(client, sub="A1").url == reverse("sso_new")


def test_a_blocked_person_stays_out(client, there, linked, people):
    User.objects.filter(username="robin").update(is_active=False)
    assert there.visit(client).url == reverse("login")
    assert "blocked" in notes(client)


def test_a_service_that_is_down_is_not_asked_by_everyone(client, there):
    there.down = True
    for _ in range(3):
        assert client.get(reverse("sso_start", args=["sso"])).url == reverse("login")
    assert "could not be reached" in notes(client)
    assert len(there.asked) == 1


def test_asking_the_service_is_limited(client, there, monkeypatch):
    monkeypatch.setattr("hoardstuff.accounts.guesses.HERE", 2)
    for _ in range(2):
        assert client.get(reverse("sso_start", args=["sso"])).url.startswith("https://auth.example.org/")
    assert client.get(reverse("sso_start", args=["sso"])).url == reverse("login")


# ---- two-step sign-in


@pytest.mark.parametrize("trusted", [False, True])
def test_the_second_step_is_only_left_out_if_the_service_does_it(client, there, linked, people, trusted):
    robin = people["robin"]
    robin.totp_secret = two_step.new_secret()
    robin.save()
    siteconfig.save("sso_both_steps", "true" if trusted else "")
    assert there.visit(client, start="?next=/types/").url == ("/types/" if trusted else reverse("login_check"))
    assert (who(client) == "robin") is trusted
    assert bool(client.session.get("sso_both_steps")) is trusted
    if not trusted:
        code = two_step.totp(robin.totp_secret, int(time.time()) // 30)
        assert client.post(reverse("login_check"), {"code": code}).url == "/types/"


def test_a_must_for_two_steps_is_met_by_a_service_that_does_it(client, there, linked, people):
    siteconfig.save("require_two_step", "everyone")
    there.visit(client)
    assert client.get(reverse("home")).url == reverse("two_step_needed")
    client.post(reverse("logout"))
    siteconfig.save("sso_both_steps", "true")
    there.visit(client)
    assert client.get(reverse("home")).status_code == 200
    assert client.get(reverse("two_step_needed")).url == reverse("home")
    # Only for as long as the service is trusted with it, and not for someone who came with a password.
    siteconfig.save("sso_both_steps", "")
    assert client.get(reverse("home")).url == reverse("two_step_needed")
    siteconfig.save("sso_both_steps", "true")
    client.post(reverse("logout"))
    client.force_login(people["robin"])
    assert client.get(reverse("home")).url == reverse("two_step_needed")


def test_someone_new_from_such_a_service_needs_no_second_step(client, there, people):
    siteconfig.save("require_two_step", "everyone")
    siteconfig.save("sso_both_steps", "true")
    siteconfig.save("sso_new_accounts", "true")
    there.visit(client, sub="new-1")
    client.post(reverse("sso_new"), {"name": "Kim", "username": "kim", "address": "kim@example.org"})
    assert who(client) == "kim"
    assert client.get(reverse("home")).status_code == 200


def test_an_open_browser_there_is_not_enough_to_change_how_you_sign_in(client, there, linked, people):
    there.visit(client, auth_time=int(time.time()) - 3600)
    assert client.get(reverse("authenticator")).url == reverse("confirm")
    assert "Show it with Authentik" in client.get(reverse("confirm")).text
    # Asked again, the service has to say that they just proved it.
    assert there.visit(client, start="?again=1", auth_time=None).url == reverse("confirm")
    assert client.get(reverse("authenticator")).url == reverse("confirm")
    assert there.visit(client, start="?again=1").url == reverse("authenticator")
    assert there.went["prompt"] == "login" and there.went["max_age"] == "0"
    assert client.get(reverse("authenticator")).status_code == 200


def test_someone_elses_account_confirms_nothing(client, there, linked, people, monkeypatch):
    client.force_login(people["sam"])
    now = time.time()
    monkeypatch.setattr(two_step.time, "time", lambda: now + two_step.CONFIRMED_FOR + 1)
    client.get(reverse("authenticator"))
    monkeypatch.setattr(two_step.time, "time", lambda: now)
    session = client.session
    session.pop("confirmed_at")
    session.save()
    there.visit(client, start="?again=1")
    assert who(client) == "sam"
    assert client.get(reverse("authenticator")).url == reverse("confirm")


# ---- linking


def test_an_address_never_opens_an_account(client, there, people):
    User.objects.filter(username="robin").update(email="robin@example.org")
    assert there.visit(client, email_verified=True, preferred_username="robin").url == reverse("sso_new")
    page = client.get(reverse("sso_new")).text
    assert "robin@example.org" in page and "Create my account" not in page and "Ask whoever runs" in page
    client.post(reverse("sso_new"), {"name": "Robin", "username": "another"})
    assert who(client) is None and not Identity.objects.exists() and User.objects.count() == 3


def test_someone_with_an_account_signs_in_once_and_links_it(client, there, people):
    there.visit(client)
    href = re.search(r'href="(/login/\?next=[^"]+)"', client.get(reverse("sso_new")).text)[1]
    assert client.post(reverse("login"), {**PASSWORD, "next": href.split("next=")[1]}).url == reverse("sso_link")
    assert "robin@example.org" in client.get(reverse("sso_link")).text and not Identity.objects.exists()
    client.post(reverse("sso_link"))
    client.logout()
    there.visit(client)
    assert who(client) == "robin"


def test_linking_from_the_account_page_asks_first(client, there, people):
    client.force_login(people["robin"])
    assert "Link Authentik" in client.get(reverse("account")).text
    assert there.visit(client).url == reverse("sso_link")
    client.post(reverse("sso_link"), {"no": "1"})
    assert not Identity.objects.exists()
    client.post(reverse("sso_link"))  # nothing waits any more
    assert not Identity.objects.exists()
    there.visit(client)
    client.post(reverse("sso_link"))
    assert people["robin"].identities.get().label == "robin@example.org"
    client.force_login(people["sam"])
    there.visit(client)
    assert "linked to someone else" in notes(client)


def test_unlinking(client, there, linked, people):
    client.force_login(people["sam"])
    assert client.post(reverse("sso_unlink", args=[linked.pk])).status_code == 404
    robin = people["robin"]
    robin.set_unusable_password()
    robin.save()
    client.force_login(robin)
    client.post(reverse("sso_unlink", args=[linked.pk]))
    assert "only way in" in notes(client) and robin.identities.exists()
    new = {"form": "password", "new_password1": "a-new-long-one", "new_password2": "a-new-long-one"}
    client.post(reverse("account"), new)
    client.post(reverse("sso_unlink", args=[linked.pk]))
    assert not robin.identities.exists()
    client.logout()
    assert client.post(reverse("login"), {"username": "robin", "password": "a-new-long-one"}).url == "/"


def test_the_last_passkey_stays_when_nothing_else_works(client, there, linked, people):
    robin = people["robin"]
    robin.set_unusable_password()
    robin.save()
    passkey = robin.passkeys.create(name="Phone", credential="x", digest="x", public_key=b"", handle="", site="x")
    client.force_login(robin)
    siteconfig.save("sso_client_secret", "")  # the service is gone
    client.post(reverse("passkey_remove", args=[passkey.pk]))
    assert robin.passkeys.exists()


# ---- new accounts


def test_making_an_account(client, there, people):
    siteconfig.save("sso_new_accounts", "true")
    there.visit(client, preferred_username="Robin")
    page = client.get(reverse("sso_new")).text
    assert 'value="Robin R"' in page and 'value="robin"' not in page  # that one is taken
    assert "already has" in client.post(reverse("sso_new"), {"name": "Robin R", "username": "robin"}).text
    assert (
        client.post(reverse("sso_new"), {"name": "Robin R", "username": "robin2", "address": "r2@example.org"}).url
        == "/"
    )
    made = User.objects.get(username="robin2")
    assert not made.has_usable_password() and not made.is_staff and made.identities.count() == 1
    assert "Choose this password" in client.get(reverse("account")).text
    client.logout()
    there.visit(client)
    assert who(client) == "robin2"


def test_without_a_password_the_service_confirms_you(client, there, linked, people):
    people["robin"].set_unusable_password()
    people["robin"].save()
    there.visit(client, auth_time=None)
    assert client.get(reverse("authenticator")).status_code == 200
    session = client.session
    session["confirmed_at"] = 0
    session.save()
    new = {"form": "password", "new_password1": "a-new-long-one", "new_password2": "a-new-long-one"}
    assert client.post(reverse("account"), new).url == reverse("confirm")
    page = client.get(reverse("confirm")).text
    assert 'type="password"' not in page and "?again=1" in page
    assert there.visit(client, start="?again=1", auth_time=None).url == reverse("account")
    client.post(reverse("account"), new)
    assert User.objects.get(username="robin").has_usable_password()


def test_an_invited_person_needs_no_password(client, there, people):
    client.force_login(people["alex"])
    page = client.post(reverse("people"), {"name": "Kim", "username": "kim", "address": "kim@example.org"}).text
    invitation = re.search(r"http://testserver(/welcome/[^\"]+)", page)[1]
    client.logout()
    assert "use Authentik" in client.get(invitation).text
    there.visit(client)
    assert "Hello, Kim" in client.get(reverse("sso_new")).text
    assert client.post(reverse("sso_new")).url == "/"
    assert who(client) == "kim"
    client.logout()
    assert client.get(invitation).status_code == 410
    there.visit(client)
    assert who(client) == "kim"


def test_an_address_the_service_checked_needs_no_email(client, there, people):
    siteconfig.save("sso_new_accounts", "true")
    for checked, name in ((True, "kim"), (False, "lee"), ("true", "max")):
        there.visit(client, sub=name, email=f"{name}@Example.org", email_verified=checked)
        page = client.get(reverse("sso_new")).text
        assert f'value="{name}@Example.org"' in page
        client.post(reverse("sso_new"), {"name": name, "username": name, "address": f"{name}@example.org"})
        made = User.objects.get(username=name)
        assert (made.email, made.new_email) == (
            (f"{name}@example.org", "") if checked is True else (None, f"{name}@example.org")
        )
        client.logout()
    there.visit(client, sub="b", email="ann@example.org", email_verified=True)
    client.post(reverse("sso_new"), {"name": "Ann", "username": "ann", "address": "other@example.org"})
    assert User.objects.get(username="ann").email is None


def test_a_service_gives_an_address_to_an_account_that_has_none(client, there, linked):
    robin = linked.user
    for before, checked, after in (
        ("", False, (None, "")), ("typed@example.org", True, (None, "typed@example.org")),
        ("", True, ("kim@example.org", "")),
    ):  # fmt: skip
        User.objects.filter(pk=robin.pk).update(email=None, new_email=before)
        there.visit(client, email="kim@example.org", email_verified=checked)
        robin.refresh_from_db()
        assert (robin.email, robin.new_email) == after
        client.logout()


def test_a_used_invitation_gives_nothing(client, there, people):
    client.force_login(people["alex"])
    page = client.post(reverse("people"), {"name": "Kim", "username": "kim", "address": "kim@example.org"}).text
    invitation = re.search(r"http://testserver(/welcome/[^\"]+)", page)[1]
    client.logout()
    client.get(invitation)
    kim = User.objects.get(username="kim")
    kim.set_password("chosen-meanwhile")
    kim.save()
    there.visit(client)
    client.post(reverse("sso_new"))
    assert who(client) is None and not Identity.objects.exists()


def test_names_from_userinfo_only_for_the_same_person(client, there, people):
    there.person = {"sub": "a1"}
    there.more = {"sub": "a1", "preferred_username": "robin.r"}
    there.visit(client)
    assert "robin.r" in client.get(reverse("sso_new")).text
    there.more["sub"] = "b2"
    there.visit(client)
    assert "robin.r" not in client.get(reverse("sso_new")).text


# ---- Google


@pytest.mark.parametrize("harm", ["", "signature", "kind", "key"])
def test_a_service_that_signs_post_quantum(client, there, linked, monkeypatch, harm):
    def text(some):
        return base64.urlsafe_b64encode(some).rstrip(b"=").decode()

    private = mldsa.MLDSA65PrivateKey.generate()
    public = mldsa.MLDSA65PrivateKey.generate() if harm == "key" else private
    key = {"kty": "AKP", "alg": "ML-DSA-44" if harm == "kind" else "ML-DSA-65", "kid": "one"}
    key["pub"] = text(public.public_key().public_bytes_raw())
    there.about["id_token_signing_alg_values_supported"] = ["ML-DSA-65"]
    plain, answer = there.sign, there.request

    def sign(nonce, **claims):
        plain(nonce, **claims)
        said = there.token["id_token"].split(".")[1]
        signed = text(b'{"alg": "ML-DSA-65", "kid": "one"}') + "." + said
        signature = private.sign(signed.encode() + (b"?" if harm == "signature" else b""))
        there.token["id_token"] = f"{signed}.{text(signature)}"

    def request(method, url, **more):
        return Answer({"keys": [key]}) if url.endswith("/jwks/") else answer(method, url, **more)

    monkeypatch.setattr(there, "sign", sign)
    monkeypatch.setattr(requests, "request", request)
    there.visit(client)
    assert who(client) == (None if harm else "robin")


def test_google_only_lets_strangers_in_when_anyone_may_sign_up(client, there, people):
    assert client.get(reverse("sso_start", args=["google"])).status_code == 404
    there.issuer = there.about["issuer"] = "https://accounts.google.com"
    siteconfig.save("google_client_id", "hoard")
    siteconfig.save("google_client_secret", "s3cret")
    siteconfig.save("sso_new_accounts", "true")

    def request(method, url, **more):
        path = url.replace("https://accounts.google.com/", "https://x/application/o/hoardstuff/")
        return there.request(method, path, **more)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(requests, "request", request)
        there.visit(client, "google")
        assert there.went["prompt"] == "select_account"
        assert "Create my account" not in client.get(reverse("sso_new")).text
        siteconfig.save("open_signup", "true")
        assert "Create my account" in client.get(reverse("sso_new")).text


# ---- settings


def test_setting_it_up(client, there, people):
    page = reverse("sso_settings")
    client.force_login(people["robin"])
    assert client.get(page).status_code == 403
    client.force_login(people["alex"])
    assert "http://testserver/login/with/sso/back/" in client.get(page).text
    form = {"sso_name": "Home", "sso_issuer": f"{there.issuer}.well-known/openid-configuration", "sso_client_id": "x"}
    done = client.post(page, form, follow=True).text
    assert "Settings saved" in done and "work yet" not in done and "s3cret" not in done
    assert siteconfig.get("sso_client_secret") == "s3cret:/"
    there.about["id_token_signing_alg_values_supported"] = ["HS256"]
    assert "signing key" in client.post(page, form, follow=True).text
    there.about["issuer"] = "https://auth.example.org/"
    assert "calls itself" in client.post(page, form, follow=True).text
    assert "https://" in client.post(page, {**form, "sso_issuer": "http://auth.example.org"}, follow=True).text


def test_addresses_people_copy():
    assert issuer(" auth.example.org ") == "https://auth.example.org"
    assert issuer("https://a.example/o/x/.well-known/openid-configuration") == "https://a.example/o/x"
    assert issuer("") == ""
