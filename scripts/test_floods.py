"""Tries to keep everyone out with requests that never end, and says how long a visitor then waits.

    python scripts/test_floods.py                     # every way, 300 connections each
    python scripts/test_floods.py --count 1500 form   # some of them, with more

It starts a HoardStuff of its own with an empty data folder, on ports 8000 and 8443 of this computer, and
only ever attacks that one. The attack comes from the visitor's own address, which is the hardest case: so it
is behind a proxy, or when Docker hides who is who. Two people with a slow connection come from another one.
It fails when the visitor ever waits longer than LONGEST, or when one of those two is cut off.
"""

import argparse
import multiprocessing
import os
import resource
import socket
import ssl
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HERE, HTTP, HTTPS = "127.0.0.1", 8000, 8443
ELSEWHERE = "127.0.0.2"  # also this computer
LONGEST = 3  # seconds
LARGE = "/static/vendor/tesseract-wasm/eng.traineddata"  # 5 MB that anyone may have
SMALL = b"GET /login/ HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n"


def form(length: int) -> bytes:
    return (
        b"POST /login/ HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/x-www-form-urlencoded\r\n"
        b"Content-Length: %d\r\n\r\nusername=" % length
    )


# What each connection sends, over what, and what it goes on with every second
WAYS = {
    "silent": ("says nothing at all", HTTP, b"", b""),
    "half": ("sends half of a first part", HTTP, b"GET / HTTP/1.1\r\nHost: localhost\r\n", b""),
    "drip": ("sends its first part a letter at a time", HTTP, b"GET / HTTP/1.1\r\nHost: localhost\r\nX: ", b"x"),
    "form": ("sends half of a small form", HTTP, form(1000), b"x"),
    "large-form": ("sends the start of a large form", HTTP, form(900_000), b"x"),
    "refused": ("sends the start of what is refused", HTTP, form(5_000_000), b"x"),
    "unread": ("asks for 5 MB and doesn't take it", HTTP, b"GET %s HTTP/1.1\r\nHost: x\r\n\r\n" % LARGE.encode(), b""),
    "stays": ("doesn't hang up after its answer", HTTP, SMALL.replace(b"/login/", b"/health/"), b""),
    "no-handshake": ("doesn't start https", HTTPS, b"\x16\x03\x01\x02\x00\x01", b""),
    "https-half": ("sends half of a first part over https", "tls", b"GET / HTTP/1.1\r\nHost: localhost\r\n", b""),
}  # fmt: skip


def trusting() -> ssl.SSLContext:
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE  # the server made its own just now
    return context


def attack(way: str, count: int, ready, stop) -> None:
    """Keeps that many connections open, with a new one for each that the server ends."""
    _, port, start, more = WAYS[way]
    secure = trusting() if port == "tls" else None
    held: list[socket.socket] = []

    def begin():
        line = socket.create_connection((HERE, HTTPS if secure else port), 5)
        if secure:
            line = secure.wrap_socket(line)
        line.sendall(start)
        line.setblocking(False)
        return line

    def over(line) -> bool:
        if way in ("unread", "stays"):  # looks whether the server is gone without taking what it sent
            try:
                line.send(b"x") if way == "stays" else line.send(b"")
                return False
            except OSError:
                return True
        try:
            if more:
                line.send(more)
            return line.recv(4096) == b""
        except BlockingIOError, ssl.SSLWantReadError:
            return False
        except OSError:
            return True

    def top_up():
        while len(held) < count and not stop.is_set():
            try:
                held.append(begin())
            except OSError:
                return

    top_up()
    ready.set()
    while not stop.wait(1):
        for line in list(held):
            if over(line):
                line.close()
                held.remove(line)
        top_up()


def visit(secure: bool = False) -> float:
    """How long the sign-in page takes to come."""
    start = time.monotonic()
    with socket.create_connection((HERE, HTTPS if secure else HTTP), 30) as line:
        if secure:
            line = trusting().wrap_socket(line)
        line.settimeout(30)
        line.sendall(SMALL)
        got = b""
        try:
            while part := line.recv(65536):
                got += part
        except TimeoutError:
            return time.monotonic() - start
        line.close()
    if not got.startswith(b"HTTP/1.1 200") or b"</html>" not in got:
        raise SystemExit(f"The visitor got no page: {got[:80]!r}")
    return time.monotonic() - start


def slow_form(problems: list) -> None:
    """Someone on a bad connection, who sends 300 kB in 5 seconds."""
    try:
        with socket.create_connection((HERE, HTTP), 30, (ELSEWHERE, 0)) as line:
            body = b"username=" + b"x" * 300_000 + b"&password=x&csrfmiddlewaretoken=" + b"a" * 32
            first = form(len(body)).removesuffix(b"username=")
            line.sendall(first.replace(b"\r\n\r\n", b"\r\nCookie: csrftoken=" + b"a" * 32 + b"\r\n\r\n"))
            for at in range(0, len(body), 6000):
                line.sendall(body[at : at + 6000])
                time.sleep(0.1)
            if not (answer := line.recv(100)).startswith(b"HTTP/1.1 200"):  # the page again: a wrong password
                problems.append(f"a slow form was answered with {answer[:20]!r}")
    except OSError as error:
        problems.append(f"a slow form was cut off: {error}")


def slow_download(problems: list) -> None:
    """Someone else on one, who takes a large file in 5 seconds."""
    try:
        with socket.create_connection((HERE, HTTP), 30, (ELSEWHERE, 0)) as line:
            line.sendall(b"GET %s HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n" % LARGE.encode())
            size = 0
            while part := line.recv(100_000):
                size += len(part)
                time.sleep(0.08)
            if size < 5_000_000:
                problems.append(f"a slow download stopped after {size:,} bytes")
    except OSError as error:
        problems.append(f"a slow download was cut off: {error}")


def memory(pid: int) -> int:
    """What the server and its workers hold, in MB."""
    total = 0
    children = Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
    for one in [str(pid), *children]:
        rss = next(row for row in Path(f"/proc/{one}/status").read_text().splitlines() if row.startswith("VmRSS"))
        total += int(rss.split()[1]) // 1024
    return total


def certificate(path: Path) -> None:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key, now = ec.generate_private_key(ec.SECP256R1()), datetime.now(UTC)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
    made = (
        x509.CertificateBuilder(name, name, key.public_key(), x509.random_serial_number())
        .not_valid_before(now - timedelta(1)).not_valid_after(now + timedelta(2))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), False)
        .sign(key, hashes.SHA256())
    )  # fmt: skip
    private = serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    path.write_bytes(
        made.public_bytes(serialization.Encoding.PEM) + key.private_bytes(serialization.Encoding.PEM, *private)
    )


def serve(folder: Path) -> subprocess.Popen:
    for port in (HTTP, HTTPS):
        with socket.socket() as line:
            if line.connect_ex((HERE, port)) == 0:
                raise SystemExit(f"Something already uses port {port}. Stop it first.")
    certificate(folder / "certificate.pem")
    # As in the container, and as whoever runs this
    env = {name: value for name, value in os.environ.items() if not name.startswith("HOARDSTUFF_")} | {
        "HOARDSTUFF_DATA_DIR": str(folder / "data"), "HOARDSTUFF_STATIC_ROOT": str(folder / "static"),
        "HOARDSTUFF_CERT_FILE": str(folder / "certificate.pem"), "PYTHONPATH": str(ROOT),
        "PATH": f"{Path(sys.executable).parent}:{os.environ['PATH']}", "PUID": str(os.getuid()),
        "PGID": str(os.getgid()),
    }  # fmt: skip
    (folder / "data").mkdir()
    subprocess.run([sys.executable, ROOT / "manage.py", "collectstatic", "--noinput", "-v0"], env=env, check=True)
    with (folder / "log").open("wb") as log:
        server = subprocess.Popen(
            [sys.executable, ROOT / "docker/entrypoint.py"], env=env, cwd=folder, stdout=log, stderr=log
        )
    subprocess.run(
        [sys.executable, "-c", "import time, urllib.request as r\nfor _ in range(120):\n"
         " try: r.urlopen('http://127.0.0.1:8000/health/'); break\n except OSError: time.sleep(.5)"], check=True,
    )  # fmt: skip
    if server.poll() is not None:
        raise SystemExit((folder / "log").read_text())
    subprocess.run(
        [sys.executable, ROOT / "manage.py", "createsuperuser", "--noinput", "--username", "alex",
         "--name", "Alex", "--new_email", "alex@example.org"],
        env=env | {"DJANGO_SUPERUSER_PASSWORD": "look-around"},
        cwd=folder, check=True, stdout=subprocess.DEVNULL,
    )  # fmt: skip
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("ways", nargs="*", metavar="way", help=f"some of: {', '.join(WAYS)}")
    parser.add_argument("--count", type=int, default=300, help="connections held open at once (300)")
    parser.add_argument("--seconds", type=float, default=5, help="how long each way goes on (5)")
    asked = parser.parse_args()
    if wrong := set(asked.ways) - set(WAYS):
        parser.error(f"unknown: {', '.join(wrong)}")
    _, most = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (min(most, asked.count + 200) if most > 0 else asked.count + 200, most))

    failed = False
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        server = serve(folder)
        try:
            usual = statistics.median([visit() for _ in range(20)])
            print(f"Without an attack: {usual * 1000:.0f} ms, {memory(server.pid)} MB", flush=True)
            for way in asked.ways or WAYS:
                ready, stop = multiprocessing.Event(), multiprocessing.Event()
                attacker = multiprocessing.Process(target=attack, args=(way, asked.count, ready, stop), daemon=True)
                attacker.start()
                ready.wait(10)
                problems: list[str] = []
                slow = [threading.Thread(target=one, args=(problems,)) for one in (slow_form, slow_download)]
                for one in slow:
                    one.start()
                took, until = [], time.monotonic() + asked.seconds
                while time.monotonic() < until:
                    took.append(visit(secure=WAYS[way][1] != HTTP))
                    time.sleep(0.1)
                held = memory(server.pid)
                for one in slow:
                    one.join()
                stop.set()
                attacker.join()
                while visit() > 1:  # so that the next way starts fresh
                    pass
                if max(took) > LONGEST:
                    problems.append("too slow")
                failed = failed or bool(problems)
                print(
                    f"{way:13} {WAYS[way][0]:42} usually {statistics.median(took) * 1000:6.0f} ms, "
                    f"at worst {max(took) * 1000:6.0f} ms, {held} MB  {'; '.join(problems) or 'fine'}", flush=True,
                )  # fmt: skip
            errors = [row for row in (folder / "log").read_text().splitlines() if "Error" in row or "Traceback" in row]
            if errors:
                failed = True
                print("In the server's log:", *errors[:10], sep="\n  ")
        finally:
            server.terminate()
            server.wait(60)
    sys.exit(failed)


if __name__ == "__main__":
    multiprocessing.set_start_method("fork")
    main()
