import hashlib
import json
import re
import struct
import time

import cbor2
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey
from cryptography.hazmat.primitives.hashes import SHA256
from django.core.management import CommandError, call_command
from django.urls import reverse
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url

from hoardstuff import siteconfig
from hoardstuff.accounts import two_step
from hoardstuff.accounts.models import Passkey, User

PASSWORD = {"username": "robin", "password": "a-long-secret"}
HOME = {"HTTP_HOST": "localhost"}  # a name passkeys work at without https


class Key:
    """A security key made of software: answers the way a browser and its passkey would."""

    def __init__(self, origin="http://localhost", site="localhost", quantum=False):
        self.private = MLDSA65PrivateKey.generate() if quantum else ec.generate_private_key(ec.SECP256R1())
        self.quantum = quantum
        self.id = hashlib.sha256(str(id(self)).encode()).digest()
        self.origin, self.site, self.count, self.verified = origin, site, 0, True

    def _parts(self, kind, options, extra=b""):
        client = json.dumps({"type": kind, "challenge": options["challenge"], "origin": self.origin}).encode()
        self.count += 1
        flags = 0x01 | (0x04 if self.verified else 0) | (0x40 if extra else 0)
        return client, hashlib.sha256(self.site.encode()).digest() + bytes([flags]) + struct.pack(
            ">I", self.count
        ) + extra

    def _answer(self, **response):
        name = bytes_to_base64url(self.id)
        response = {k: bytes_to_base64url(v) for k, v in response.items()}
        return json.dumps({"id": name, "rawId": name, "type": "public-key", "response": response})

    def create(self, options):
        self.handle = base64url_to_bytes(options["user"]["id"])
        if self.quantum:
            assert options["pubKeyCredParams"][0]["alg"] == -49
            public = cbor2.dumps({1: 7, 3: -49, -1: self.private.public_key().public_bytes_raw()})
        else:
            point = self.private.public_key().public_numbers()
            public = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: point.x.to_bytes(32), -3: point.y.to_bytes(32)})
        extra = bytes(16) + struct.pack(">H", len(self.id)) + self.id + public
        client, data = self._parts("webauthn.create", options, extra)
        made = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": data})
        return self._answer(clientDataJSON=client, attestationObject=made)

    def get(self, options):
        client, data = self._parts("webauthn.get", options)
        how = () if self.quantum else (ec.ECDSA(SHA256()),)
        signature = self.private.sign(data + hashlib.sha256(client).digest(), *how)
        return self._answer(clientDataJSON=client, authenticatorData=data, signature=signature, userHandle=self.handle)


def add_passkey(client, key, name=""):
    options = client.post(reverse("passkey_new_options"), **HOME).json()
    return client.post(reverse("passkey_new"), {"answer": key.create(options), "name": name}, **HOME)


def use_passkey(client, key, **form):
    options = client.post(reverse("passkey_options"), **HOME).json()
    return client.post(reverse("passkey_use"), {"answer": key.get(options), **form}, **HOME)


def signed_in(client) -> bool:
    return client.get("/", **HOME).status_code == 200


def code_now(user) -> str:
    return two_step.totp(user.totp_secret, int(time.time()) // 30)


@pytest.fixture
def robin(people):
    """Robin, with an authenticator app."""
    user = people["robin"]
    user.totp_secret = two_step.new_secret()
    user.save()
    return user


@pytest.fixture
def key(client, people):
    """Robin's passkey, with Robin signed out again."""
    client.force_login(people["robin"])
    key = Key()
    assert "Recovery codes" in add_passkey(client, key).text
    client.logout()
    return key


def test_codes_match_the_standard():
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # RFC 6238, appendix B
    for moment, code in ((59, "287082"), (1111111109, "081804"), (20000000000, "353130")):
        assert two_step.totp(secret, moment // 30) == code


def test_setting_up_an_app_turns_two_step_on_and_gives_recovery_codes(client, people):
    client.force_login(people["robin"])
    page = client.get(reverse("authenticator")).text
    assert "<svg" in page
    secret = re.search(r"<strong>([A-Z2-7 ]+)</strong>", page)[1].replace(" ", "")
    assert "isn&#x27;t right" in client.post(reverse("authenticator"), {"code": "12"}).text
    assert secret.startswith(re.search(r"<strong>([A-Z2-7]{4}) ", client.get(reverse("authenticator")).text)[1])
    done = client.post(reverse("authenticator"), {"code": two_step.totp(secret, int(time.time()) // 30)})
    codes = re.findall(r"\b\w{5}-\w{5}-\w{5}\b", done.text)
    assert len(codes) == 10 and "no-store" in done["Cache-Control"]
    client.logout()

    assert client.post(reverse("login"), {**PASSWORD, "next": "/types/"}).url == reverse("login_check")
    assert not signed_in(client)
    assert client.post(reverse("login_check"), {"recovery": codes[0].upper()}).url == "/types/"
    assert "9 left" in client.get("/types/").text

    client.logout()
    client.post(reverse("login"), PASSWORD)
    assert "used before" in client.post(reverse("login_check"), {"recovery": codes[0]}).text
    assert not signed_in(client)


def test_a_code_signs_in_once(client, robin):
    client.post(reverse("login"), PASSWORD)
    code = code_now(robin)
    assert client.post(reverse("login_check"), {"code": f"{code[:3]} {code[3:]}"}).url == "/"
    assert signed_in(client)
    client.logout()
    client.post(reverse("login"), PASSWORD)
    assert "work once" in client.post(reverse("login_check"), {"code": code}).text
    assert not signed_in(client)


def test_guessing_codes_is_stopped_even_across_sign_ins(client, robin):
    for _ in range(two_step.MAX_TRIES):
        client.post(reverse("login"), PASSWORD)
        client.post(reverse("login_check"), {"code": "abc"})
    assert "Too many" in client.post(reverse("login_check"), {"code": code_now(robin)}).text
    assert not signed_in(client)


def test_second_step_needs_a_fresh_right_password(client, robin, monkeypatch):
    assert client.get(reverse("login_check")).url == reverse("login")
    client.post(reverse("login"), {**PASSWORD, "password": "wrong"})
    assert client.post(reverse("login_check"), {"code": code_now(robin)}).url == reverse("login")
    client.post(reverse("login"), PASSWORD)
    robin.set_password("changed-since-then")
    robin.save()
    assert client.post(reverse("login_check"), {"code": code_now(robin)}).url == reverse("login")
    client.post(reverse("login"), {**PASSWORD, "password": "changed-since-then"})
    later = time.time() + two_step.PENDING_FOR + 1
    monkeypatch.setattr(two_step.time, "time", lambda: later)
    assert client.post(reverse("login_check"), {"code": code_now(robin)}).url == reverse("login")


def test_a_password_link_does_not_skip_the_second_step(client, people, robin):
    client.force_login(people["alex"])
    page = client.post(reverse("person_action", args=[robin.pk]), {"action": "link"}).text
    link = re.search(r"http://testserver(/welcome/[^\"]+)", page)[1]
    client.logout()
    new = {"new_password1": "another-long-one", "new_password2": "another-long-one"}
    assert client.post(link, new).url == reverse("login_check")
    assert not signed_in(client)


def test_a_passkey_signs_in_by_itself(client, people, key):
    assert use_passkey(client, key, next="/types/").url == "/types/"
    assert signed_in(client)
    client.logout()
    assert use_passkey(client, key, next="https://evil.example/").url == "/"
    assert Passkey.objects.get().last_used


def test_a_post_quantum_passkey(client, people):
    client.force_login(people["robin"])
    two_step_key = Key(quantum=True)
    add_passkey(client, two_step_key)
    assert Passkey.objects.get().name
    client.post(reverse("logout"), **HOME)
    assert use_passkey(client, two_step_key, next="/types/").url == "/types/"


def test_with_a_passkey_the_password_alone_is_not_enough(client, key):
    assert client.post(reverse("login"), PASSWORD, **HOME).url == reverse("login_check")
    assert not signed_in(client)
    assert 'data-passkey="get"' in client.get(reverse("login_check"), **HOME).text
    # At another address the passkey can't be used, and the page says where it can.
    client.post(reverse("login"), PASSWORD)
    assert "only works at localhost" in client.get(reverse("login_check")).text


@pytest.mark.parametrize(
    "spoil",
    [
        lambda key: setattr(key, "origin", "https://evil.example"),
        lambda key: setattr(key, "site", "evil.example"),
        lambda key: setattr(key, "verified", False),
        lambda key: setattr(key, "count", 0),  # a copy that is behind the original
        lambda key: setattr(key, "handle", b"someone else"),
        lambda key: setattr(key, "private", ec.generate_private_key(ec.SECP256R1())),
        lambda key: setattr(key, "id", b"unknown"),
    ],
    ids=["origin", "site", "unverified", "copied", "handle", "signature", "unknown"],
)
def test_a_passkey_answer_that_does_not_fit_is_refused(client, key, spoil):
    use_passkey(client, key)
    client.logout()
    spoil(key)
    assert use_passkey(client, key).url == reverse("login")
    assert not signed_in(client)


def test_a_passkey_answer_works_once_and_garbage_is_refused(client, key):
    options = client.post(reverse("passkey_options"), **HOME).json()
    answer = key.get(options)
    client.post(reverse("passkey_use"), {"answer": answer}, **HOME)
    client.logout()
    assert client.post(reverse("passkey_use"), {"answer": answer}, **HOME).url == reverse("login")
    for garbage in ("", "[]", "{}", '{"id": 5, "response": {}}', '{"id": "x", "response": 1}'):
        client.post(reverse("passkey_options"), **HOME)
        assert client.post(reverse("passkey_use"), {"answer": garbage}, **HOME).url == reverse("login")
    assert not signed_in(client)


def test_a_blocked_person_cannot_use_their_passkey(client, people, key):
    people["robin"].is_active = False
    people["robin"].save()
    use_passkey(client, key)
    assert not signed_in(client)


def test_removing_the_last_way_turns_two_step_off(client, people, robin):
    client.force_login(robin)
    add_passkey(client, Key(), name="Blue key")
    assert "Blue key" in client.get(reverse("account")).text
    client.post(reverse("authenticator_remove"))
    robin.refresh_from_db()
    assert robin.two_step and robin.recovery_codes.count() == 10
    sam = people["sam"]
    client.force_login(sam)
    passkey = robin.passkeys.get()
    assert client.post(reverse("passkey_remove", args=[passkey.pk])).status_code == 404
    client.force_login(robin)
    client.post(reverse("passkey_remove", args=[passkey.pk]))
    assert not robin.two_step and not robin.recovery_codes.exists()


def test_new_recovery_codes_replace_the_old_ones(client, robin):
    old = two_step.new_recovery_codes(robin)
    client.force_login(robin)
    assert old[0] not in client.post(reverse("recovery_codes")).text
    with pytest.raises(two_step.Refused):
        two_step.use_recovery_code(robin, old[0])
    assert robin.recovery_codes.count() == 10


def test_an_old_session_has_to_confirm_before_changing_anything(client, people, key, monkeypatch):
    client.force_login(people["robin"])
    later = time.time() + two_step.CONFIRMED_FOR + 1
    monkeypatch.setattr(two_step.time, "time", lambda: later)
    passkey = Passkey.objects.get()
    protected = [
        ("authenticator", []), ("authenticator_remove", []), ("passkey_new_options", []), ("passkey_new", []),
        ("passkey_remove", [passkey.pk]), ("recovery_codes", []),
    ]  # fmt: skip
    for name, args in protected:
        assert client.post(reverse(name, args=args)).url == reverse("confirm")
    assert "isn&#x27;t right" in client.post(reverse("confirm"), {"password": "wrong"}).text
    client.post(reverse("confirm"), {"password": "a-long-secret"})
    assert client.get(reverse("authenticator")).status_code == 200


def test_an_older_way_to_keep_a_password_is_replaced_without_signing_out(client, people, settings):
    from hoardstuff.settings import PASSWORD_HASHERS

    settings.PASSWORD_HASHERS = PASSWORD_HASHERS[1:]
    robin = people["robin"]
    robin.set_password("a-long-secret")
    robin.save()
    client.force_login(robin)
    settings.PASSWORD_HASHERS = PASSWORD_HASHERS
    client.post(reverse("confirm"), {"password": "a-long-secret"})
    robin.refresh_from_db()
    assert robin.password.startswith("scrypt$") and client.get(reverse("account")).status_code == 200


def test_an_old_session_has_to_confirm_before_changing_other_people(client, people, monkeypatch):
    client.force_login(people["alex"])
    later = time.time() + two_step.CONFIRMED_FOR + 1
    monkeypatch.setattr(two_step.time, "time", lambda: later)
    act = reverse("person_action", args=[people["robin"].pk])
    assert client.post(act, {"action": "admin"}).url == reverse("confirm")
    assert "Nothing is changed yet" in client.get(reverse("confirm")).text
    assert not User.objects.get(username="robin").is_staff
    assert client.post(reverse("confirm"), {"password": "a-long-secret"}).url == reverse("people")
    client.post(act, {"action": "admin"})
    assert User.objects.get(username="robin").is_staff


def test_guessing_the_old_password_is_stopped(client, people):
    client.force_login(people["robin"])
    new = {"form": "password", "new_password1": "another-secret", "new_password2": "another-secret"}
    for _ in range(two_step.MAX_TRIES):
        client.post(reverse("account"), {**new, "old_password": "wrong"})
    client.post(reverse("account"), {**new, "old_password": "a-long-secret"})
    assert User.objects.get(username="robin").check_password("a-long-secret")


def test_what_is_kept_for_a_stranger_goes_soon(client, people, key):
    client.post(reverse("passkey_options"))
    assert client.session.get_expiry_age() <= two_step.PENDING_FOR
    use_passkey(client, key)
    assert signed_in(client) and client.session.get_expiry_age() > 24 * 3600


def test_only_your_own_passkey_confirms_you(client, people, key, monkeypatch):
    later = time.time() + two_step.CONFIRMED_FOR + 1
    for name, outcome in (("sam", 302), ("robin", 200)):
        client.force_login(people[name])
        with monkeypatch.context() as patch:
            patch.setattr(two_step.time, "time", lambda: later)
            use_passkey(client, key)
            assert client.get(reverse("authenticator")).status_code == outcome
        assert client.get("/").wsgi_request.user == people[name]


def test_whoever_runs_the_server_can_turn_it_off_for_someone(client, people, robin):
    two_step.new_recovery_codes(robin)
    client.force_login(people["sam"])
    turn_off = {"action": "two_step_off"}
    assert client.post(reverse("person_action", args=[robin.pk]), turn_off).status_code == 403
    client.force_login(people["alex"])
    assert "Turn off two-step" in client.get(reverse("people")).text
    client.post(reverse("person_action", args=[robin.pk]), turn_off)
    client.logout()
    client.post(reverse("login"), PASSWORD)
    assert signed_in(client)


def test_command_turns_it_off(robin):
    call_command("two_step_off", "Robin")
    robin.refresh_from_db()
    assert not robin.two_step
    with pytest.raises(CommandError):
        call_command("two_step_off", "nobody")


@pytest.mark.parametrize(
    ("host", "secure", "works"),
    [
        ("localhost:8000", False, True),
        ("hoard.example.org", True, True),
        ("hoard.example.org", False, False),
        ("192.168.1.5:8000", True, False),
        ("[::1]:8000", True, False),
    ],
)
def test_passkeys_are_offered_only_where_browsers_allow_them(client, people, host, secure, works):
    client.force_login(people["robin"])
    if secure:
        client.cookies["__Host-sessionid"] = client.cookies["sessionid"].value
    page = client.get(reverse("account"), HTTP_HOST=host, secure=secure).text
    assert ('data-passkey="create"' in page) is works


def test_app_address_holds_the_server_name(people):
    siteconfig.save("site_name", "Home: shelves")
    address = two_step.totp_address("ABC", people["robin"], siteconfig.get("site_name"))
    assert address == "otpauth://totp/Home%20%20shelves%3Arobin?secret=ABC&issuer=Home%3A%20shelves"


# ---- when the server asks for it


@pytest.mark.parametrize(("who", "held"), [("nobody", set()), ("admins", {"alex"}), ("everyone", {"alex", "robin"})])
def test_who_has_to_add_a_second_step(client, people, who, held):
    siteconfig.save("require_two_step", who)
    for name in ("alex", "robin"):
        client.force_login(people[name])
        answer = client.get(reverse("home"))
        assert (answer.status_code == 302) is (name in held)
        if name in held:
            assert answer.url == reverse("two_step_needed")


def test_adding_one_opens_the_rest(client, people, monkeypatch):
    siteconfig.save("require_two_step", "everyone")
    client.force_login(people["robin"])
    assert "Add a second step first" in client.get(reverse("two_step_needed")).text
    assert client.post(reverse("collection_new"), {"name": "Mine"}).url == reverse("two_step_needed")
    client.get(reverse("authenticator"))
    secret = client.session["new_totp"]
    page = client.post(reverse("authenticator"), {"code": two_step.totp(secret, int(time.time()) // two_step.STEP)})
    assert "Recovery codes" in page.text
    assert client.get(reverse("home")).status_code == 200
    assert client.get(reverse("two_step_needed")).url == reverse("home")
    # Taking it off again, for a new phone say, leads back there.
    client.post(reverse("authenticator_remove"))
    assert client.get(reverse("home")).url == reverse("two_step_needed")


def test_a_passkey_will_do_and_signing_out_always_works(client, people):
    siteconfig.save("require_two_step", "everyone")
    client.force_login(people["robin"])
    add_passkey(client, Key())
    assert client.get(reverse("home")).status_code == 200
    client.force_login(people["sam"])
    assert client.post(reverse("logout")).url == reverse("login")


def test_only_known_answers_are_saved(client, people):
    client.force_login(people["alex"])
    client.post(reverse("settings"), {"require_two_step": "admin"})
    assert siteconfig.get("require_two_step") == "nobody"
    client.post(reverse("settings"), {"require_two_step": "everyone"})
    assert siteconfig.get("require_two_step") == "everyone"
