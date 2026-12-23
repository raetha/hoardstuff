"""Gunicorn's threaded worker, also serving HTTPS on a port of its own.

Gunicorn itself serves either http or https, not both, and reads the certificate's file names once.
Plain http has to stay: a reverse proxy uses it, the health check does, and so does Let's Encrypt.
"""

import errno
import logging
import ssl

from gunicorn.workers import gthread

from . import PORT, certificate, lets_encrypt

log = logging.getLogger(__name__)
HANDSHAKE = 10  # seconds a browser gets, so that a silent one can't hold a thread


class Connection(gthread.TConn):
    def init(self):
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


class Worker(gthread.ThreadWorker):
    def run(self):  # called once the app is loaded
        gthread.TConn = Connection
        lets_encrypt.look_now()
        super().run()
