"""HTTPS with a certificate of our own, and who a request is from behind a reverse proxy."""

import socket
import ssl
import threading
from datetime import UTC, datetime, timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.serialization import (
    BestAvailableEncryption,
    Encoding,
    NoEncryption,
    PrivateFormat,
)
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import get_resolver, reverse

from hoardstuff import https, siteconfig
from hoardstuff.https import certificate, lets_encrypt
from hoardstuff.https.middleware import address, client_address, loggable

HOST = "hoard.example.org"
PAGE = "/settings/https/"


@pytest.fixture(autouse=True)
def _own_folder(tmp_path, settings, monkeypatch):
    settings.DATA_DIR = tmp_path
    monkeypatch.setattr(certificate, "_held", None)
    monkeypatch.setattr(certificate, "_seen", ())
    monkeypatch.setattr(lets_encrypt, "_renew_at", ((), 0, datetime.min))

    def refuse(*args):
        raise OSError("tests don't use the network")

    monkeypatch.setattr(lets_encrypt.client.ClientV2, "get_directory", refuse)
    monkeypatch.setattr(lets_encrypt, "look_now", lambda: None)


def make(*names, days=60, age=1, password=None):
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(UTC)
    name = x509.Name([])
    made = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=age))
        .not_valid_after(now + timedelta(days=days))
    )
    if names:
        made = made.add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in names]), critical=False)
    lock = BestAvailableEncryption(password) if password else NoEncryption()
    return (
        made.sign(key, SHA256()).public_bytes(Encoding.PEM),
        key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, lock),
    )


@pytest.fixture
def admin(client, people):
    client.force_login(people["alex"])
    client.cookies["__Host-sessionid"] = client.cookies["sessionid"].value
    return client


# ---- who a request is from


@pytest.mark.parametrize(
    ("peer", "forwarded", "who"),
    [
        ("172.18.0.5", "203.0.113.7", "203.0.113.7"),
        ("172.18.0.5", "6.6.6.6, 203.0.113.7", "203.0.113.7"),  # the first one was made up
        ("172.18.0.5", "203.0.113.7, 172.18.0.9", "203.0.113.7"),  # two trusted proxies
        ("172.18.0.5", "203.0.113.7:4711", "203.0.113.7"),
        ("172.18.0.5", "[2001:db8::1]:4711", "2001:db8::1"),
        ("172.18.0.5", "nonsense", "172.18.0.5"),
        ("172.18.0.5", "", "172.18.0.5"),
        ("198.51.100.1", "203.0.113.7", "198.51.100.1"),  # not a trusted proxy
    ],
)
def test_the_address_comes_from_trusted_proxies_only(peer, forwarded, who):
    trusted = https.networks("172.18.0.0/16")
    assert str(client_address(address(peer), forwarded, trusted)) == who


def test_everything_sees_the_real_address(admin, caplog):
    siteconfig.save("trusted_proxies", "127.0.0.1")
    page = admin.get(PAGE, HTTP_X_FORWARDED_FOR="203.0.113.7", HTTP_X_FORWARDED_PROTO="https")
    request = page.wsgi_request
    assert request.META["REMOTE_ADDR"] == "203.0.113.7" and request.is_secure()
    assert "HTTP_X_FORWARDED_FOR" not in request.META
    assert "a proxy you trust" in page.text


def test_an_unknown_proxy_is_not_believed_but_pointed_out(admin):
    page = admin.get(PAGE, HTTP_X_FORWARDED_FOR="203.0.113.7", HTTP_X_FORWARDED_PROTO="https")
    assert page.wsgi_request.META["REMOTE_ADDR"] == "127.0.0.1" and not page.wsgi_request.is_secure()
    assert "a proxy at 127.0.0.1 that you don't trust yet" in " ".join(page.text.replace("<strong>", "").split())


def test_the_https_address_is_enough_for_https(client, people):
    siteconfig.save("url", f"https://{HOST}")
    forwarded = {"HTTP_X_FORWARDED_PROTO": "https", "HTTP_X_FORWARDED_FOR": "203.0.113.7"}
    here = client.get(reverse("login"), HTTP_HOST=HOST, **forwarded).wsgi_request
    assert here.is_secure() and here.META["REMOTE_ADDR"] == "127.0.0.1"
    assert not client.get(reverse("login"), HTTP_HOST="other.example.org", **forwarded).wsgi_request.is_secure()


def test_refused_form_explains_an_unknown_proxy(people):
    from django.test import Client

    client = Client(enforce_csrf_checks=True)
    page = client.post(reverse("login"), {}, HTTP_X_FORWARDED_PROTO="https")
    assert page.status_code == 403 and "a proxy at 127.0.0.1" in page.text


def test_sign_ins_and_requests_are_logged_with_the_address(client, people, caplog):
    caplog.set_level("INFO")
    siteconfig.save("trusted_proxies", "127.0.0.1")
    siteconfig.save("log_requests", "true")
    where = {"HTTP_X_FORWARDED_FOR": "203.0.113.7"}
    client.post(reverse("login"), {"username": "robin", "password": "wrong"}, **where)
    client.post(reverse("login"), {"username": "robin", "password": "a-long-secret"}, **where)
    client.get("/welcome/MQ/secret-token/", **where)
    assert "Wrong password for 'robin' from 203.0.113.7" in caplog.text
    assert "'robin' signed in from 203.0.113.7" in caplog.text
    lines = [r.getMessage() for r in caplog.records if r.name == "hoardstuff.requests"]
    assert lines[1].startswith("203.0.113.7 robin POST /login/ 302")
    assert lines[2].startswith("203.0.113.7 robin GET /welcome/… 410")


def test_no_address_with_a_token_reaches_the_request_log():
    for pattern in get_resolver().url_patterns:
        if "token" in str(pattern.pattern):
            shown = str(pattern.pattern).replace("<str:", "").replace(">", "")
            assert "token" not in loggable(f"/{shown}"), shown
    assert loggable("/a\nb/") == "/a%0Ab/"


# ---- cookies and sending people on


def test_https_has_cookies_of_its_own(client, people):
    sign_in = {"username": "robin", "password": "a-long-secret"}
    answer = client.post(reverse("login"), sign_in, secure=True)
    assert {"__Host-sessionid"} <= set(answer.cookies) and "sessionid" not in answer.cookies
    assert all(cookie["secure"] for cookie in answer.cookies.values())
    assert client.get(reverse("account"), secure=True).status_code == 200
    # One planted over http signs nobody in over https.
    client.cookies["sessionid"] = client.cookies.pop("__Host-sessionid").value
    assert client.get(reverse("account"), secure=True).status_code == 302


def test_only_https(client, people):
    certificate.save(*make(HOST), certificate.UPLOADED)
    siteconfig.save("url", f"https://{HOST}")
    assert client.get("/login/").status_code == 200
    siteconfig.save("https_only", "true")
    assert client.get("/login/?next=/types/").headers["Location"] == f"https://{HOST}/login/?next=/types/"
    assert client.get("/login/", HTTP_HOST="localhost:8000").status_code == 200
    assert client.get("/health/").status_code == 200
    assert client.get("/login/", HTTP_X_FORWARDED_PROTO="http").status_code == 200
    certificate.remove()
    assert client.get("/login/").status_code == 200


# ---- the page


def test_address_and_proxies_are_checked(admin):
    admin.post(PAGE, {"url": "Hoard.Example.org/"})
    assert siteconfig.get("url") == f"https://{HOST}"
    for wrong in ("https://a.example.org/books", "ftp://a.example.org", "https://a.example.org:x"):
        assert "Write" in admin.post(PAGE, {"url": wrong}, follow=True).text
    assert siteconfig.get("url") == f"https://{HOST}"
    admin.post(PAGE, {"proxies": "1", "trusted_proxies": "172.18.0.5, 10.1.2.3/8", "log_requests": "on"})
    assert siteconfig.get("trusted_proxies") == "172.18.0.5 10.0.0.0/8" and siteconfig.enabled("log_requests")
    assert (
        "isn&#x27;t an IP address" in admin.post(PAGE, {"proxies": "1", "trusted_proxies": "caddy"}, follow=True).text
    )


def test_other_settings_leave_these_alone(admin):
    siteconfig.save("url", f"https://{HOST}")
    admin.post(reverse("settings"), {"site_name": "Attic"})
    assert siteconfig.get("url") == f"https://{HOST}"


def test_only_who_runs_the_server_gets_in(client, people):
    client.force_login(people["robin"])
    assert client.get(PAGE).status_code == 403


def upload(admin, chain, key=None):
    files = {"action": "upload", "certificate": SimpleUploadedFile("c.pem", chain)}
    if key is not None:
        files["key"] = SimpleUploadedFile("k.pem", key)
    return admin.post(PAGE, files, follow=True).text


def test_upload_and_remove(admin):
    siteconfig.save("lets_encrypt", "true")
    chain, key = make(HOST, "*.example.net")
    other, _ = make("ca.example.org")
    page = upload(admin, other + chain, key)  # in the wrong order
    assert "now has a certificate for hoard.example.org, *.example.net" in page and "You uploaded it" in page
    assert not siteconfig.enabled("lets_encrypt")
    assert certificate.saved().stat().st_mode & 0o077 == 0
    assert key.decode().splitlines()[1] not in page
    siteconfig.save("url", "https://elsewhere.example.org")
    assert "for elsewhere.example.org, the address above" in admin.get(PAGE).text
    admin.post(PAGE, {"action": "remove"})
    assert certificate.current() is None and certificate.context() is None
    assert "now has" in upload(admin, chain + key)  # both in one file


def test_unusable_certificates_are_refused_and_change_nothing(admin):
    good = make(HOST)
    certificate.save(*good, certificate.UPLOADED)
    before = certificate.saved().read_bytes()
    for chain, key, said in (
        (b"junk", good[1], "certificate can&#x27;t be read"),
        (good[0], b"junk", "key can&#x27;t be read"),
        (good[0], make(HOST)[1], "belongs to another certificate"),
        (*make(HOST, days=-1, age=9), "ran out on"),
        (*make(), "doesn&#x27;t name any address"),
        (*make(HOST, password=b"x"), "protected by a password"),
        (b"x" * 300_000, None, "too large"),
    ):
        assert said in upload(admin, chain, key)
    assert "Choose the certificate" in admin.post(PAGE, {"action": "upload"}, follow=True).text
    assert certificate.saved().read_bytes() == before


def test_only_https_is_turned_on_from_https(admin):
    certificate.save(*make(HOST), certificate.UPLOADED)
    wanted = {"action": "https_only", "https_only": "on"}
    admin.post(PAGE, wanted)
    assert not siteconfig.enabled("https_only")
    admin.post(PAGE, wanted, secure=True)
    assert siteconfig.enabled("https_only")


def test_files_from_the_container_win(admin, tmp_path, monkeypatch):
    chain, key = make(HOST)
    (tmp_path / "c.pem").write_bytes(chain)
    (tmp_path / "k.pem").write_bytes(key)
    monkeypatch.setenv("HOARDSTUFF_CERT_FILE", str(tmp_path / "c.pem"))
    monkeypatch.setenv("HOARDSTUFF_KEY_FILE", str(tmp_path / "k.pem"))
    assert certificate.context() is not None
    page = upload(admin, *make("other.example.org"))
    assert "can&#x27;t be changed here" in page and "HOARDSTUFF_CERT_FILE names" in page
    assert certificate.current().names == (HOST,) and not certificate.saved().exists()


# ---- serving


def test_a_new_certificate_is_used_without_a_restart():
    assert certificate.context() is None
    certificate.save(*make(HOST), certificate.UPLOADED)
    first = certificate.context()
    assert first is not None and certificate.context() is first
    certificate.save(*make(HOST), certificate.UPLOADED)
    second = certificate.context()
    assert second is not first
    certificate.write(certificate.saved(), b"broken")
    assert certificate.context() is second


def test_the_worker_encrypts_only_its_https_port():
    pytest.importorskip("gunicorn")
    from gunicorn.config import Config

    from hoardstuff.https.worker import Connection

    def connect(port, **client_side):
        ours, theirs = socket.socketpair()
        connection = Connection(Config(), ours, ("127.0.0.1", 1), ("0.0.0.0", port))
        return connection, theirs

    connection, theirs = connect(https.PORT)
    with pytest.raises(ConnectionResetError):  # no certificate yet
        connection.init()
    theirs.close()

    certificate.save(*make(HOST), certificate.UPLOADED)
    connection, theirs = connect(https.PORT)
    trusting = ssl.create_default_context(cadata=certificate.saved().read_text().split("-----BEGIN PRIVATE")[0])
    names = []

    def browse():
        with trusting.wrap_socket(theirs, server_hostname=HOST) as secure:
            names.append(secure.getpeercert()["subjectAltName"])

    browser = threading.Thread(target=browse)
    browser.start()
    connection.init()
    browser.join(5)
    assert names == [(("DNS", HOST),)] and isinstance(connection.sock, ssl.SSLSocket)
    connection.close()

    connection, theirs = connect(8000)
    connection.init()
    assert not isinstance(connection.sock, ssl.SSLSocket)
    connection.close()
    theirs.close()


def test_half_a_request_cannot_keep_others_waiting(monkeypatch):
    """Someone who never finishes what they send is cut off, and can still be answered."""
    pytest.importorskip("gunicorn")
    from gunicorn.config import Config

    from hoardstuff.https import worker

    ours, theirs = socket.socketpair()
    connection = worker.Connection(Config(), ours, ("127.0.0.1", 1), ("0.0.0.0", 8000))
    connection.init()
    theirs.sendall(b"GET /lo")
    assert ours.recv(100) == b"GET /lo"
    connection.hurry()  # there is time left
    ours.setblocking(False)
    with pytest.raises(BlockingIOError):
        ours.recv(100)
    connection.until = 0
    connection.hurry()
    ours.setblocking(True)
    assert ours.recv(100) == b""
    ours.sendall(b"bye")
    assert theirs.recv(3) == b"bye"
    connection.close()
    theirs.close()


# ---- Let's Encrypt. scripts/test_image.sh gets a certificate from its test server for real.


@pytest.fixture
def wanted(db):
    siteconfig.save("url", f"https://{HOST}")
    siteconfig.save("lets_encrypt", "true")


@pytest.fixture
def obtained(monkeypatch):
    asked = []

    def obtain(host):
        asked.append(host)
        certificate.save(*make(host, days=90, age=0), certificate.LETS_ENCRYPT)

    monkeypatch.setattr(lets_encrypt, "obtain", obtain)
    return asked


def test_a_certificate_is_got_once_and_again_for_a_new_name(wanted, obtained):
    lets_encrypt.look()
    lets_encrypt.look()
    assert obtained == [HOST]
    siteconfig.save("url", "https://new.example.org")
    lets_encrypt.look()
    assert obtained == [HOST, "new.example.org"]


@pytest.mark.parametrize(("left", "again"), [(40, False), (20, True)])
def test_renewed_after_two_thirds_of_its_life(wanted, obtained, left, again):
    certificate.save(*make(HOST, days=left, age=90 - left), certificate.LETS_ENCRYPT)
    lets_encrypt.look()
    assert bool(obtained) is again


def test_renewed_when_its_maker_says_so(wanted, obtained, monkeypatch):
    certificate.save(*make(HOST, days=89), certificate.LETS_ENCRYPT)
    now = datetime.now(UTC)
    monkeypatch.setattr(lets_encrypt.client.ClientV2, "get_directory", lambda *args: None)
    monkeypatch.setattr(lets_encrypt.client.ClientV2, "renewal_time", lambda *args: (now - timedelta(days=1), now))
    lets_encrypt.look()
    assert obtained == [HOST]


def test_a_failure_is_shown_and_not_repeated_until_asked(admin, wanted, monkeypatch):
    tries = []

    def fail(host):
        tries.append(host)
        raise lets_encrypt.Failed("Port 80 is closed.")

    monkeypatch.setattr(lets_encrypt, "obtain", fail)
    lets_encrypt.look()
    lets_encrypt.look()
    assert len(tries) == 1 and "Port 80 is closed." in admin.get(PAGE).text
    admin.post(PAGE, {"action": "ask"})
    assert "Asking for a certificate" in admin.get(PAGE).text
    lets_encrypt.look()
    assert len(tries) == 2 and "Asking for a certificate" not in admin.get(PAGE).text


def test_nothing_is_asked_unless_wanted_or_while_another_process_asks(wanted, obtained):
    with lets_encrypt._alone() as first:
        assert first
        lets_encrypt.look()
    siteconfig.save("lets_encrypt", "")
    lets_encrypt.look()
    assert obtained == []


@pytest.mark.parametrize(
    "url", ["", "http://hoard.example.org", "https://192.168.1.5", "https://nas", "https://nas.local"]
)
def test_names_that_cannot_work_are_refused_beforehand(admin, url):
    siteconfig.save("url", url)
    admin.post(PAGE, {"action": "ask"})
    assert not siteconfig.enabled("lets_encrypt")
    with pytest.raises(lets_encrypt.Failed):
        lets_encrypt.obtain(https.host())


def test_the_proof_is_answered_before_anything_else(client, db):
    certificate.write(certificate.folder() / "challenges" / "abc_-1", b"abc.proof")
    answer = client.get("/.well-known/acme-challenge/abc_-1", HTTP_HOST=HOST)  # no account exists yet
    assert answer.status_code == 200 and answer.content == b"abc.proof"
    for wrong in ("nope", "../account.json", ""):
        assert client.get(f"/.well-known/acme-challenge/{wrong}").status_code == 404


class FakeService:
    """The parts of an ACME service that obtain() talks to."""

    def __init__(self, seen):
        from types import SimpleNamespace as Made

        self.seen = seen
        self.net = Made(key="key")
        chall = lets_encrypt.challenges.HTTP01(token=b"t" * 16)
        offered = Made(chall=chall, response_and_validation=lambda key: ("answer", "proof"))
        pending = Made(body=Made(status=lets_encrypt.messages.STATUS_PENDING, challenges=[offered]))
        proven = Made(body=Made(status=lets_encrypt.messages.STATUS_VALID, challenges=[]))
        self.order = Made(authorizations=[proven, pending])

    def new_order(self, request):
        self.request = x509.load_pem_x509_csr(request)
        return self.order

    def answer_challenge(self, offered, answer):
        self.seen.append(lets_encrypt.proof(offered.chall.encode("token")))

    def poll_and_finalize(self, order, deadline):
        raise lets_encrypt.errors.TimeoutError


def test_the_proof_is_there_when_asked_for_and_gone_afterwards(monkeypatch):
    seen = []
    monkeypatch.setattr(lets_encrypt, "_client", lambda: FakeService(seen))
    with pytest.raises(lets_encrypt.errors.TimeoutError) as error:
        lets_encrypt.obtain(HOST)
    assert seen == ["proof"] and list(lets_encrypt._proofs().iterdir()) == []
    assert "took too long" in lets_encrypt._reason(error.value)


@pytest.mark.parametrize(("kind", "refusals", "sent"), [("badNonce", 4, 5), ("badNonce", 99, 6), ("malformed", 99, 1)])
def test_only_a_spent_number_is_tried_again(monkeypatch, kind, refusals, sent):
    tries = []

    def post_once(self, url):
        tries.append(url)
        if len(tries) <= refusals:
            raise lets_encrypt.messages.Error(typ=f"urn:ietf:params:acme:error:{kind}")
        return "done"

    monkeypatch.setattr(lets_encrypt.Network, "_post_once", post_once)
    network = lets_encrypt.Network()
    if refusals < sent:
        assert network.post("order") == "done"
    else:
        with pytest.raises(lets_encrypt.messages.Error):
            network.post("order")
    assert len(tries) == sent


def test_refusals_are_put_in_words():
    refused = lets_encrypt.messages.Error(typ="urn:ietf:params:acme:error:rateLimited", detail="too many")
    assert lets_encrypt._reason(refused) == "Let's Encrypt said no: too many"
    assert "couldn't be asked: no route" in lets_encrypt._reason(OSError("no route"))
