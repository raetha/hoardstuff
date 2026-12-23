"""Gunicorn's threaded worker, also serving HTTPS on a port of its own, and not held up by slow visitors.

Gunicorn itself serves either http or https, not both, and reads the certificate's file names once.
Plain http has to stay: a reverse proxy uses it, the health check does, and so does Let's Encrypt.

It also waits for the rest of a request for as long as that takes, so that a handful of connections that
send half of one would keep everybody else out.

Gunicorn's main process imports this file and lives as long as the container. Nothing here may load the settings
there, or the workers it starts after another database was chosen (hoardstuff/setup) would still have the old
ones. So whatever needs them is only imported once a worker runs.
"""

import errno
import logging
import socket
import ssl
import time

from gunicorn.workers import gthread

log = logging.getLogger(__name__)
HANDSHAKE = 5  # seconds a browser gets to start https
ASKING = 10  # seconds for the first part of a request, which says what is wanted
SLOWEST = 20_000  # bytes a second. What someone sends may take as long as it would at this speed.
SILENT = 0.2  # seconds a new connection may say nothing before it waits without taking up a thread
UNREAD = 30  # seconds after which an answer that nobody takes is given up


class Connection(gthread.TConn):
    until = None  # when to stop waiting for what is still to come

    def wait_for_data(self, timeout):
        return super().wait_for_data(min(timeout, SILENT))

    def init(self):
        from hoardstuff.https import PORT, certificate

        if not self.initialized and self.server[1] == PORT:
            try:
                context = certificate.context()
                if context is None:
                    raise OSError("there is no certificate")
                self.sock.settimeout(HANDSHAKE)
                self.sock = context.wrap_socket(self.sock, server_side=True)
            except (ssl.SSLError, OSError) as error:
                # Anyone can cause this, so it is no more worth a line in the log than a dropped connection.
                log.debug("No https with %s: %s", self.client[0], error)
                raise OSError(errno.ECONNRESET, "https didn't start") from error
        super().init()
        self.until = time.monotonic() + ASKING

    def hurry(self) -> None:
        """Stops listening when the time is up. Whoever waits for more then finds that nothing comes, and an
        answer can still be sent. Goes past ssl's own shutdown, which would end the encryption too."""
        if self.until is not None and time.monotonic() > self.until:
            self.until = None
            try:
                socket.socket.shutdown(self.sock, socket.SHUT_RD)
            except OSError:
                pass  # it is gone already


class Worker(gthread.ThreadWorker):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.busy = set()

    def run(self):  # called once the app is loaded
        from hoardstuff.https import lets_encrypt

        gthread.TConn = Connection
        lets_encrypt.look_now()
        super().run()

    def handle(self, conn):
        self.busy.add(conn)
        try:
            return super().handle(conn)
        finally:
            conn.until = None
            self.busy.discard(conn)

    def handle_request(self, req, conn):
        length = next((value for name, value in req.headers if name == "CONTENT-LENGTH"), "0")
        conn.until = time.monotonic() + ASKING + int(length) / SLOWEST
        conn.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_USER_TIMEOUT, UNREAD * 1000)
        return super().handle_request(req, conn)

    def murder_pending(self):  # called every second
        super().murder_pending()
        for conn in list(self.busy):
            conn.hurry()
