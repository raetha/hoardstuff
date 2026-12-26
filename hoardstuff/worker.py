"""Gunicorn's threaded worker, also serving HTTPS on a port of its own, and not held up by slow visitors.

Gunicorn itself serves either http or https, not both, and reads the certificate's file names once.
Plain http has to stay: a reverse proxy uses it, the health check does, and so does Let's Encrypt.

It also gives each connection a thread from the start, and there are only a few of those. So requests that
never end, sent by one computer, would keep everybody else out. Here a thread only gets what it can work on:

- Until a request is whole, its connection waits in the main loop, where a thousand take next to nothing
  (`Connection.go_on`). So does one that is being closed, or kept for the next request.
- What is too large to wait for there goes to a thread, but a thread that has to wait for the visitor doesn't
  count as one, and another takes its place (`Worker.away`).
- When there are too many of either, whoever has the most loses the one that waited longest (`hog`). Nobody is
  refused for having many, since behind a proxy or in Docker everyone can seem to come from one address.

Gunicorn's main process imports this file and lives as long as the container. Nothing here may load the settings
there, or the workers it starts after another database was chosen (hoardstuff/setup) would still have the old
ones. So whatever needs them is only imported once a worker runs.
"""

import errno
import ipaddress
import logging
import re
import resource
import select
import socket
import ssl
import threading
import time
from collections import Counter, deque
from contextlib import contextmanager
from functools import partial

from gunicorn import http
from gunicorn.workers import gthread

log = logging.getLogger(__name__)
ASKING = 20  # seconds to start https and send a whole request, or the first part of a large one
SLOWEST = 20_000  # bytes a second. What someone sends may take as long as it would at this speed.
UNREAD = 30  # seconds after which an answer that nobody takes is given up
REST = 0.01  # seconds a thread takes in what someone still sends after their answer. Then `leave` does.
GOODBYE = 2  # seconds a visitor gets to take the last of an answer and hang up
FIRST = 64 * 1024  # bytes that the first part of a request may have
WHOLE = 1024 * 1024  # bytes of a request that wait in the main loop, the most that a stranger may send
HELD = 32 * 1024 * 1024  # bytes of all of them together
AWAY = 24  # threads that may wait for visitors, besides those at work. Each can hold a connection to the database.
FILES = 4096  # files and connections a worker may have open, if the system lets it
SPARE = 300  # of those, what isn't for visitors

LENGTH = re.compile(rb"\r\ncontent-length:[ \t]*(\d{1,18})[ \t]*(?:\r|$)", re.IGNORECASE)
EXPECTS = re.compile(rb"\r\nexpect:", re.IGNORECASE)  # it waits for a word from us before it sends the rest
NOT_YET = (BlockingIOError, ssl.SSLWantReadError, ssl.SSLWantWriteError)


def household(address: str) -> str:
    """Who an address belongs to. With IPv6, one home or server has as many as it likes."""
    if ":" not in address:
        return address
    try:
        return str(ipaddress.ip_network((address.partition("%")[0], 64), strict=False))
    except ValueError:
        return address


class Patient:
    """A socket that never blocks by itself. A thread that has to wait on it says so to the worker."""

    conn = None  # set once it is in use
    patience = None  # what gunicorn believes to be the socket's timeout

    def settimeout(self, value):
        if self.conn is None:
            super().settimeout(value)
        self.patience = value

    def setblocking(self, flag):
        self.settimeout(None if flag else 0.0)

    def gettimeout(self):
        return super().gettimeout() if self.conn is None else self.patience

    def take(self, size):
        """What is there now, or one of NOT_YET."""
        return super().recv(size)

    def recv(self, size, flags=0):
        if self.conn is None:
            return super().recv(size, flags)
        given_up = None if self.patience is None else time.monotonic() + self.patience
        while True:
            try:
                return super().recv(size)
            except NOT_YET as why:
                until = min((at for at in (given_up, self.conn.until) if at is not None), default=None)
                if not self.wait(why, select.POLLIN, until):
                    if until == given_up:
                        raise TimeoutError from None
                    return b""  # Nothing more comes, as far as anyone who reads this knows. An answer can still go.

    def sendall(self, data, flags=0):
        if self.conn is None:
            return super().sendall(data, flags)
        with memoryview(data) as whole, whole.cast("B") as rest:
            at = 0
            while at < len(rest):
                try:
                    at += super().send(rest[at:])
                except NOT_YET as why:
                    self.wait(why, select.POLLOUT)  # TCP_USER_TIMEOUT ends it
                except TimeoutError as error:  # which anyone can cause, so gunicorn needn't write it down
                    raise ConnectionResetError(errno.ECONNRESET, "nobody takes the answer") from error

    def wait(self, why, event, until=None) -> bool:
        """Has the thread wait, and says whether there is something to do before the time is up."""
        if isinstance(why, ssl.SSLWantReadError):
            event = select.POLLIN
        elif isinstance(why, ssl.SSLWantWriteError):
            event = select.POLLOUT
        left = None if until is None else max(0, until - time.monotonic()) * 1000
        poll = select.poll()
        poll.register(self, event)
        with self.conn.worker.away(self.conn):
            return bool(poll.poll(left))

    def visitor_is(self, address: str) -> None:
        """Tells who is behind a proxy (https/middleware.py)."""
        if self.conn is not None:
            self.conn.who = household(address)


class Plain(Patient, socket.socket):
    pass


class Encrypted(Patient, ssl.SSLSocket):
    pass


class Connection(gthread.TConn):
    data_ready = True  # so that gunicorn doesn't wait for it in a thread

    def __init__(self, worker, sock, client, server):
        from hoardstuff.https import PORT, certificate

        sock = Plain(sock.family, sock.type, sock.proto, fileno=sock.detach())
        self.greeted = server[1] != PORT
        if not self.greeted:
            context = certificate.context()
            if context is None:
                sock.close()
                raise OSError(errno.ECONNRESET, "there is no certificate")
            context.sslsocket_class = Encrypted
            sock = context.wrap_socket(sock, server_side=True, do_handshake_on_connect=False)
        super().__init__(worker.cfg, sock, client, server)
        self.data_ready = True
        socket.socket.settimeout(sock, 0)
        if sock.family != socket.AF_UNIX:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_USER_TIMEOUT, UNREAD * 1000)
        self.worker = worker
        self.got = bytearray()  # of the next request
        self.enough = 0  # bytes of it that a thread can start with, once that is known
        self.leaving = False
        self.registered = 0  # for what the main loop watches it
        self.held = 0  # bytes of it that count for HELD
        self.peer = self.who = household(client[0])
        self.until = time.monotonic() + ASKING
        sock.conn = self

    def go_on(self) -> int:
        """Takes in what is there, without waiting. Returns what to wait for, or 0 when a thread can have it.
        An OSError means that it is over."""
        try:
            if not self.greeted:
                self.sock.do_handshake()
                self.greeted = True
            while not self.whole():
                part = self.sock.take(FIRST)
                if not part:
                    raise ConnectionResetError(errno.ECONNRESET, "it hung up")
                if self.leaving:
                    return select.POLLIN  # Thrown away, and others get their turn before the next.
                if not self.got and self.initialized:  # another request, after a while without
                    self.until = time.monotonic() + ASKING
                self.got += part
                self.worker.hold(self, len(part))
        except ssl.SSLWantWriteError:
            return select.POLLOUT
        except NOT_YET:
            return select.POLLIN
        return 0

    def whole(self) -> bool:
        if self.leaving:
            return False
        if not self.enough:
            end = self.got.find(b"\r\n\r\n")
            if end < 0:
                if len(self.got) > FIRST:
                    raise ConnectionResetError(errno.ECONNRESET, "its first part doesn't end")
                return False
            first = bytes(self.got[:end])
            self.enough = end + 4
            # Gunicorn reads this again, and strictly. A wrong guess here only has a thread wait for the rest.
            if (length := LENGTH.search(first)) and not EXPECTS.search(first):
                if self.enough + int(length[1]) <= WHOLE:
                    self.enough += int(length[1])
                    self.until += int(length[1]) / SLOWEST
        return len(self.got) >= self.enough

    def init(self):  # called by the thread that gets it
        if not self.initialized:
            self.initialized = True
            self.parser = http.get_parser(self.cfg, self.sock, self.client)
        self.parser.unreader.unread(bytes(self.got))
        self.got.clear()
        self.enough = 0
        self.until = time.monotonic() + ASKING

    def next_one(self, seconds: float) -> None:
        """Gets ready for another request, of which some may have come along with the last."""
        self.got += self.parser.unreader.take_buffered()
        self.worker.hold(self, len(self.got))
        self.who = self.peer
        self.until = time.monotonic() + (ASKING if self.got else seconds)

    def leave(self) -> None:
        """Says that nothing more comes, and waits for the visitor to hang up. Closing at once could
        take away the end of the answer when they were still sending."""
        self.got.clear()
        self.leaving = True
        self.until = time.monotonic() + GOODBYE
        self.sock.shutdown(socket.SHUT_WR)

    def cut(self) -> None:
        """Ends it while a thread waits for it, which then finds that out."""
        try:
            socket.socket.shutdown(self.sock, socket.SHUT_RDWR)
        except OSError:
            pass  # it is gone already


def hog(conns) -> Connection:
    """Of those that wait, longest first: the first of whoever has the most."""
    many = Counter(conn.who for conn in conns)
    most = max(many.values())
    return next(conn for conn in conns if many[conn.who] == most)


class Worker(gthread.ThreadWorker):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.waiting = {}  # connections in the main loop, those that wait longest first
        self.ready = deque()  # those that a thread can start with
        self.lock = threading.Lock()  # for the next two, which threads change
        self.at_work = 0
        self.held = 0
        self.gone = {}  # connections whose thread waits for the visitor
        self.looked = self.told = 0

    def init_process(self):
        files, most = resource.getrlimit(resource.RLIMIT_NOFILE)
        if files != resource.RLIM_INFINITY and files < FILES:
            files = FILES if most == resource.RLIM_INFINITY else min(FILES, most)
            resource.setrlimit(resource.RLIMIT_NOFILE, (files, most))
        if files != resource.RLIM_INFINITY:
            self.worker_connections = min(self.worker_connections, max(files - SPARE, files // 2))
        super().init_process()

    def run(self):  # called once the app is loaded
        from hoardstuff.https import lets_encrypt

        lets_encrypt.look_now()
        gthread.DEFAULT_WORKER_DATA_TIMEOUT = REST
        super().run()

    def get_thread_pool(self):
        return gthread.futures.ThreadPoolExecutor(max_workers=self.cfg.threads + AWAY)

    # ---- in the main loop

    def accept(self, listener):
        try:
            sock, client = listener.accept()
        except OSError as error:
            if error.errno not in (errno.EAGAIN, errno.ECONNABORTED, errno.EWOULDBLOCK):
                raise
            return
        try:
            conn = Connection(self, sock, client, listener.getsockname())
        except OSError as error:
            # Anyone can cause this, so it is no more worth a line in the log than a dropped connection.
            log.debug("No connection with %s: %s", client[0], error)
            sock.close()
            return
        self.nr_conns += 1
        if self.nr_conns >= self.worker_connections and self.waiting:
            self.crowded(first := hog(self.waiting))
            self.drop(first)
        self.wait_for(conn)

    def wait_for(self, conn, _socket=None) -> None:
        """Has a connection go on in the main loop until a thread can have it."""
        self.waiting[conn] = None  # keeps its place when it was there
        try:
            event = conn.go_on()
        except OSError as error:
            log.debug("Closed the connection with %s: %s", conn.client[0], error)
            self.drop(conn)
            return
        if event != conn.registered:
            if conn.registered:
                self.poller.unregister(conn.sock)
            conn.registered = event
            if event:
                kind = gthread.selectors.EVENT_READ if event == select.POLLIN else gthread.selectors.EVENT_WRITE
                self.poller.register(conn.sock, kind, partial(self.wait_for, conn))
        if not event:
            del self.waiting[conn]
            self.enqueue_req(conn)

    def hold(self, conn, size: int) -> None:
        """Counts what waits in memory, until a thread is done with it."""
        conn.held += size
        self.held += size
        if self.held > HELD:
            self.crowded(first := hog([one for one in self.waiting if one.held] or [conn]))
            if first is conn:
                raise ConnectionResetError(errno.ECONNRESET, "there is no room for it")
            self.drop(first)

    def let_go(self, conn) -> None:
        self.held -= conn.held
        conn.held = 0

    def drop(self, conn) -> None:
        self.let_go(conn)
        self.waiting.pop(conn, None)
        if conn.registered:
            self.poller.unregister(conn.sock)
            conn.registered = 0
        self.nr_conns -= 1
        conn.close()

    def crowded(self, conn) -> None:
        if time.monotonic() > self.told:
            self.told = time.monotonic() + 60
            log.warning(
                "There are too many unfinished requests at once, so the oldest are given up. Most are from %s.",
                conn.who,
            )

    def enqueue_req(self, conn):
        self.ready.append(conn)
        self.hand_out()

    def hand_out(self) -> None:
        """Gives threads what is ready, as long as there are any."""
        while self.ready:
            with self.lock:
                if self.at_work >= self.cfg.threads:
                    return
                if self.at_work + len(self.gone) >= self.cfg.threads + AWAY:
                    # One at a time: its thread comes back at once, and then this is called again.
                    if self.gone and not any(conn.leaving for conn in self.gone):
                        self.crowded(first := hog(self.gone))
                        first.leaving = True
                        first.cut()
                    return
                self.at_work += 1
            super().enqueue_req(self.ready.popleft())

    def finish_request(self, conn, fs):
        with self.lock:
            self.at_work -= 1
        self.let_go(conn)
        try:
            if fs.result() and not conn.leaving:
                conn.next_one(self.cfg.keepalive if self.alive else gthread.STOP_KEEPALIVE_LINGER)
            else:
                conn.leave()
        except Exception:  # it is gone, or its thread failed, which gunicorn wrote down
            self.drop(conn)
        else:
            self.wait_for(conn)
        self.hand_out()

    def murder_pending(self):  # called whenever something happened, and every second
        now = time.monotonic()
        if now < self.looked + 0.5:
            return
        self.looked = now
        for conn in [conn for conn in self.waiting if conn.until < now]:
            self.drop(conn)

    def murder_keepalived(self, force=False):  # they are among those that wait, and forced at the very end
        for conn in list(self.waiting) if force else ():
            self.drop(conn)

    def _cap_keepalive(self, deadline):  # called when it has to stop
        for conn in self.waiting:
            conn.until = min(conn.until, deadline)

    # ---- in a thread

    @contextmanager
    def away(self, conn):
        """While a thread waits for a visitor, another may work in its place."""
        with self.lock:
            self.at_work -= 1
            self.gone[conn] = None
        if self.ready:
            self.method_queue.defer(self.hand_out)
        try:
            yield
        finally:
            with self.lock:
                self.at_work += 1
                del self.gone[conn]

    def handle_request(self, req, conn):
        length = next((value for name, value in req.headers if name == "CONTENT-LENGTH"), "0")
        conn.until = time.monotonic() + ASKING + int(length) / SLOWEST
        return super().handle_request(req, conn)
