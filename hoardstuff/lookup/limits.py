"""Keeps each service to the websites that its package names, whichever way it gets to ask one."""

import sys
from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from urllib.parse import urlsplit

_websites: dict[str, frozenset[str]] = {}  # by the module of the service
_for: ContextVar[str] = ContextVar("for", default="")  # the one that HoardStuff itself asks something for


def keep(module: str, websites) -> None:
    _websites[module] = frozenset(websites)


def _who() -> str:
    """The service whose code is being run, found by looking back, so that none can leave it out or give another's
    name."""
    frame = sys._getframe(1)
    while frame:
        module = str(frame.f_globals.get("__name__", "")).partition(".")[0]
        if module in _websites:
            return module
        frame = frame.f_back
    return ""


def _named(module: str, url: str) -> None:
    parts = urlsplit(url)
    if type(url) is not str or parts.scheme != "https" or parts.netloc not in _websites[module]:
        raise PermissionError(f"{module} doesn't name {parts.netloc} in its “websites”")


def check(url: str) -> None:
    """Refuses an address when it is a service that asks for it, and its package doesn't name that server."""
    for module in {_who(), _for.get()} - {""}:
        _named(module, url)


def bound(ask: Callable) -> Callable:
    """The same way to ask, for the service whose code imports it now. It stays kept to its websites wherever that is
    called from. Without this, something that the service gives back and that only asks once HoardStuff reads it, such
    as a map(), would be asked for by nobody."""
    if not (module := _who()):
        return ask

    def asked(name, url, *given, **more):
        _named(module, url)
        return ask(name, url, *given, **more)

    return asked


@contextmanager
def on_behalf_of(plugin):
    """What HoardStuff asks meanwhile is for this service, such as signing in at an address that it gave."""
    module = type(plugin).__module__.partition(".")[0]
    before = _for.set(module if module in _websites else "")
    try:
        yield
    finally:
        _for.reset(before)
