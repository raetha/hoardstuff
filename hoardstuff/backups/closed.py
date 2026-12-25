"""What people see while a backup is put back. HoardStuff itself has stopped, so this answers in its place."""

import ssl
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from django.conf import settings
from django.template.loader import render_to_string

from hoardstuff import https, languages, siteconfig
from hoardstuff.https import certificate

MOST = 32  # people answered at once
PATIENCE = 5  # seconds


def page() -> bytes:
    script = (Path(settings.PACKAGE) / "static/closed.js").read_text()
    with languages.translation.override(languages.default()):
        about = {"script": script, "server_name": siteconfig.get("site_name")}
        return render_to_string("closed.html", about).encode()


class _Answer(BaseHTTPRequestHandler):
    timeout = PATIENCE
    server_version, sys_version = "HoardStuff", ""

    def do_GET(self):
        # Whatever keeps an eye on the container would otherwise restart it halfway.
        fine = self.path == "/health/"
        content = b"ok" if fine else self.server.page
        self.send_response(200 if fine else 503)
        self.send_header("Content-Type", "text/plain" if fine else "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        if not fine:
            self.send_header("Retry-After", "10")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    do_HEAD = do_POST = do_GET

    def log_message(self, *_):
        pass


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int, page: bytes, secure: ssl.SSLContext | None):
        self.page, self.secure = page, secure
        self.places = threading.BoundedSemaphore(MOST)
        super().__init__(("0.0.0.0", port), _Answer)

    def process_request(self, request, client_address):
        if self.places.acquire(blocking=False):
            super().process_request(request, client_address)
        else:
            self.shutdown_request(request)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.places.release()

    def finish_request(self, request, client_address):
        request.settimeout(PATIENCE)
        if self.secure:
            request = self.secure.wrap_socket(request, server_side=True)
        super().finish_request(request, client_address)

    def handle_error(self, *_):
        pass  # someone who left, or who didn't speak https


@contextmanager
def sign(ports: dict[int, bool] | None = None):
    """Answers every page with "HoardStuff is putting a backup back" for as long as this lasts. *ports* says for each
    whether it is https."""
    ports = {8000: False, https.PORT: True} if ports is None else ports
    content, secure, servers = page(), certificate.context(), []
    for port, encrypted in ports.items():
        if encrypted and secure is None:
            continue
        try:
            servers.append(_Server(port, content, secure if encrypted else None))
        except OSError:
            continue  # nobody sees the page then, but the backup still goes back
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield servers
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
