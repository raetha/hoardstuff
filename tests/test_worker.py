"""The part of HoardStuff that takes in requests, with real connections. scripts/test_floods.py attacks all of it."""

import os
import socket
import ssl
import threading
import time
from contextlib import contextmanager

import pytest

pytest.importorskip("gunicorn")

from django.test import RequestFactory
from gunicorn.config import Config
from gunicorn.glogging import Logger

from hoardstuff import https, siteconfig, worker
from hoardstuff.https import certificate, lets_encrypt, middleware

from .test_https import HOST, make

HERE, ELSEWHERE = "127.0.0.1", "127.0.0.2"
HALF = b"GET / HTTP/1.1\r\nHost: x\r\n"
GET = HALF + b"\r\n"
LARGE = 30_000_000  # more than the system takes in for someone who doesn't read


def app(environ, start_response):
    if environ["PATH_INFO"] == "/large":
        start_response("200 OK", [("Content-Length", str(LARGE))])
        return [b"x" * 1_000_000] * (LARGE // 1_000_000)
    if environ["PATH_INFO"] == "/refused":
        start_response("413 Too large", [("Content-Length", "2")])
        return [b"no"]
    got = environ["wsgi.input"].read()
    said = f"{environ['REQUEST_METHOD']} {len(got)}".encode()
    start_response("200 OK", [("Content-Length", str(len(said)))])
    return [said]


@pytest.fixture
def serve(monkeypatch):
    """Starts a worker, and gives a function that connects to it."""
    monkeypatch.setattr(lets_encrypt, "look_now", lambda: None)
    running = []

    def start(threads=1, connections=1000):
        listener = socket.create_server((HERE, 0))
        cfg = Config()
        cfg.set("threads", threads)
        cfg.set("worker_connections", connections)
        cfg.set("keepalive", 5)
        one = worker.Worker(1, os.getppid(), [listener], None, 30, cfg, Logger(cfg))
        one.wsgi = app
        one.tpool = one.get_thread_pool()
        one.poller = worker.gthread.selectors.DefaultSelector()
        one.method_queue.init()
        thread = threading.Thread(target=one.run)
        thread.start()
        running.append((one, thread))
        lines = []

        def connect(send=b"", source=HERE):
            line = socket.create_connection(listener.getsockname(), 10, (source, 0))
            lines.append(line)
            line.sendall(send)
            return line

        one.lines = lines
        return one, connect

    yield start
    for one, thread in running:
        for line in one.lines:
            line.close()
        one.handle_exit(None, None)
        thread.join(10)
        assert not thread.is_alive() and one.nr_conns == 0 and one.held == 0 and one.at_work == 0


def until(true):
    for _ in range(500):
        if true():
            return
        time.sleep(0.01)
    raise AssertionError("it never happened")


def answer(line, length=5):
    """The body of one answer."""
    got = bytearray()
    while (end := got.find(b"\r\n\r\n", 0, 1000)) < 0 or len(got) < end + 4 + length:
        part = line.recv(1 << 20)
        assert part, got[:1000]
        got += part
    return bytes(got[end + 4 : end + 4 + length])


def ended(line) -> bool:
    try:
        return line.recv(100) == b""
    except ConnectionResetError:
        return True


@contextmanager
def certified(monkeypatch, settings, tmp_path, port):
    settings.DATA_DIR = tmp_path
    monkeypatch.setattr(certificate, "_held", None)
    monkeypatch.setattr(certificate, "_seen", ())
    monkeypatch.setattr(https, "PORT", port)
    certificate.save(*make(HOST), certificate.UPLOADED)
    trusting = ssl.create_default_context(cadata=certificate.saved().read_text().split("-----BEGIN PRIVATE")[0])
    trusting.minimum_version = ssl.TLSVersion.TLSv1_3
    yield trusting


def test_requests_one_after_another_and_all_at_once(serve):
    _, connect = serve()
    line = connect(GET)
    assert answer(line) == b"GET 0"
    line.sendall(GET + GET.replace(b"GET", b"HEAD") + GET + HALF)  # HEAD has no body, only its length
    until(lambda: line.recv(65536, socket.MSG_PEEK).count(b"200 OK") == 3)
    line.recv(65536)
    line.sendall(b"\r\n")
    assert answer(line) == b"GET 0"


def test_what_comes_in_pieces_is_put_together(serve):
    _, connect = serve()
    line = connect()
    for part in (
        b"POST / HTTP/1.1\r\nHo",
        b"st: x\r\ncontent-LENGTH: 200000\r",
        b"\n\r",
        b"\n",
        b"x" * 1000,
        b"x" * 199_000,
    ):
        line.sendall(part)
        time.sleep(0.02)
    assert answer(line, 11) == b"POST 200000"
    for size in (worker.WHOLE - 100, worker.WHOLE + 100, 5_000_000):  # which a thread reads, from some size on
        line.sendall(b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % size + b"x" * size)
        assert answer(line, 5 + len(str(size))) == b"POST %d" % size
    line.sendall(b"POST / HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n")
    line.sendall(b"2\r\nde\r\n0\r\n\r\n")
    assert answer(line, 6) == b"POST 5"


def test_someone_who_asks_first_is_told_to_go_on(serve):
    _, connect = serve()
    line = connect(b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 3\r\nExpect: 100-continue\r\n\r\n")
    assert line.recv(100).startswith(b"HTTP/1.1 100 ")
    line.sendall(b"abc")
    assert answer(line, 6) == b"POST 3"


def test_unfinished_requests_take_no_thread(serve):
    one, connect = serve(threads=1)
    for start in (b"", HALF, b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 9000\r\n\r\nabc"):
        for _ in range(30):
            connect(start)
    assert answer(connect(GET)) == b"GET 0"
    assert not one.gone and len(one.waiting) >= 90


def test_a_thread_that_waits_for_a_visitor_makes_place_for_another(serve):
    one, connect = serve(threads=1)
    large = b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % (worker.WHOLE * 2)
    sending, taking = connect(large), connect(GET.replace(b"/ ", b"/large "))
    until(lambda: len(one.gone) == 2)
    assert answer(connect(GET)) == b"GET 0"
    sending.sendall(b"x" * worker.WHOLE * 2)  # and both still get what they came for
    assert answer(sending, 12) == b"POST 2097152"
    assert len(answer(taking, LARGE)) == LARGE


def test_whoever_has_most_threads_waiting_gives_one_up(serve, monkeypatch, caplog):
    monkeypatch.setattr(worker, "AWAY", 3)
    one, connect = serve(threads=1)
    large = b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % (worker.WHOLE * 2)
    slow = connect(large, ELSEWHERE)
    until(lambda: len(one.gone) == 1)
    greedy = []
    for many in (2, 3, 4):
        greedy.append(connect(large))
        until(lambda many=many: len(one.gone) == many)
    assert answer(connect(GET, ELSEWHERE)) == b"GET 0"
    assert ended(greedy[0])
    slow.sendall(b"x" * worker.WHOLE * 2)
    assert answer(slow, 12) == b"POST 2097152"
    assert caplog.text.count("too many unfinished requests") == 1 and f"from {HERE}" in caplog.text


def test_when_it_is_full_the_oldest_of_whoever_has_most_goes(serve):
    one, connect = serve(connections=6)
    patient = connect(HALF, ELSEWHERE)
    many = [connect(HALF) for _ in range(10)]
    assert answer(connect(GET, ELSEWHERE)) == b"GET 0"
    assert ended(many[0]) and one.nr_conns < 6
    patient.sendall(b"\r\n")
    assert answer(patient) == b"GET 0"


def test_what_waits_in_memory_has_a_limit(serve, monkeypatch):
    monkeypatch.setattr(worker, "HELD", 1_000_000)
    one, connect = serve()
    start = b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 900000\r\n\r\n" + b"x" * 400_000
    first = connect(start)
    until(lambda: one.held > 400_000)
    connect(start)
    connect(start)
    assert ended(first) and one.held <= 1_000_000
    assert answer(connect(GET)) == b"GET 0"


def test_time_runs_out(serve, monkeypatch):
    monkeypatch.setattr(worker, "ASKING", 0.3)
    monkeypatch.setattr(worker, "SLOWEST", 10_000_000)
    _, connect = serve()
    assert ended(connect(HALF)) and ended(connect())
    # A thread that waits for the rest finds that nothing more comes, and still answers.
    line = connect(b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\nabc" % (worker.WHOLE * 2))
    assert answer(line, 6) == b"POST 3"


def test_an_answer_that_nobody_takes_is_given_up_quietly(serve, monkeypatch, caplog):
    monkeypatch.setattr(worker, "UNREAD", 1)
    one, connect = serve()
    connect(GET.replace(b"/ ", b"/large "))
    until(lambda: one.gone)
    until(lambda: one.nr_conns == 0)
    assert "Traceback" not in caplog.text and "rror" not in caplog.text


def test_a_first_part_without_end_is_not_waited_for(serve):
    _, connect = serve()
    line = connect(HALF)
    with pytest.raises(OSError):
        for _ in range(100):
            line.sendall(b"X: " + b"x" * 60_000)
            time.sleep(0.01)


def test_an_answer_arrives_when_the_rest_was_not_read(serve):
    _, connect = serve()
    line = connect(b"POST /refused HTTP/1.1\r\nHost: x\r\nContent-Length: 9000000\r\n\r\n" + b"x" * 1000)
    line.sendall(b"x" * 1_000_000)
    assert answer(line, 2) == b"no"
    assert ended(line)


def test_https_has_its_own_port_and_waits_for_nobody(serve, monkeypatch, settings, tmp_path):
    one, connect = serve(threads=1)
    port = one.sockets[0].getsockname()[1]
    with certified(monkeypatch, settings, tmp_path, port) as trusting:
        for start in (b"", b"\x16\x03\x01\x02\x00\x01"):
            for _ in range(20):
                connect(start)
        secure = trusting.wrap_socket(connect(), server_hostname=HOST)
        for _ in range(2):
            secure.sendall(HALF)
            time.sleep(0.02)
            secure.sendall(b"\r\n")
            assert answer(secure) == b"GET 0"
        size = worker.WHOLE * 3
        secure.sendall(b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % size + b"x" * size)
        assert answer(secure, 12) == b"POST 3145728"
        secure.sendall(GET.replace(b"/ ", b"/large "))
        until(lambda: one.gone)
        assert len(answer(secure, LARGE)) == LARGE
        assert ended(connect(GET))  # no http here


def test_https_is_tls_1_3_and_post_quantum(serve, monkeypatch, settings, tmp_path):
    one, connect = serve()
    with certified(monkeypatch, settings, tmp_path, one.sockets[0].getsockname()[1]) as trusting:
        secure = trusting.wrap_socket(connect(), server_hostname=HOST)
        assert secure.version() == "TLSv1.3"
        if ssl.OPENSSL_VERSION_INFO >= (3, 5):  # as in the image. CI's own Python may have an older one.
            assert secure.group() == "X25519MLKEM768"
            trusting.set_groups("X25519")  # a browser that can't
            assert trusting.wrap_socket(connect(), server_hostname=HOST).group().lower() == "x25519"
        old = ssl.create_default_context()
        old.check_hostname, old.verify_mode = False, ssl.CERT_NONE
        old.minimum_version = old.maximum_version = ssl.TLSVersion.TLSv1_2
        with pytest.raises((ssl.SSLError, ConnectionError)):
            old.wrap_socket(connect())


def test_https_without_a_certificate_ends_at_once(serve, monkeypatch, settings, tmp_path):
    one, connect = serve()
    with certified(monkeypatch, settings, tmp_path, one.sockets[0].getsockname()[1]):
        certificate.saved().unlink()
        assert ended(connect(b"\x16"))


def test_people_behind_a_proxy_are_told_apart(db):
    siteconfig.save("trusted_proxies", "10.0.0.2")
    said = []

    class Line:
        visitor_is = said.append

    for peer in ("10.0.0.2", "10.0.0.3"):  # only the first is believed
        request = RequestFactory().get("/", REMOTE_ADDR=peer, headers={"X-Forwarded-For": "203.0.113.7"})
        request.META["gunicorn.socket"] = Line()
        middleware.FrontDoorMiddleware(lambda request: middleware.HttpResponse())(request)
    assert said == ["203.0.113.7"]


def test_a_home_has_many_addresses_with_ipv6():
    assert (
        worker.household("2001:db8:1:2::5")
        == worker.household("2001:db8:1:2:aaaa::9")
        != worker.household("2001:db8::5")
    )
    assert worker.household("fe80::1%eth0") == "fe80::/64" and worker.household("203.0.113.7") == "203.0.113.7"
