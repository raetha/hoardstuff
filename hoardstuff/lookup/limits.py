"""Keeps each service to the websites that its package names, whichever way it gets to ask one."""

import sys
from urllib.parse import urlsplit

_websites: dict[str, frozenset[str]] = {}  # by the module of the service


def keep(module: str, websites) -> None:
    _websites[module] = frozenset(websites)


def check(url: str) -> None:
    """Refuses an address when it is a service that asks for it, and its package doesn't name that server. The caller is
    found by looking back, so that no service can leave it out or give another's name."""
    frame = sys._getframe(1)
    while frame:
        module = str(frame.f_globals.get("__name__", "")).partition(".")[0]
        if module in _websites:
            parts = urlsplit(url)
            if parts.scheme != "https" or parts.netloc not in _websites[module]:
                raise PermissionError(f"{module} doesn't name {parts.netloc} in its “websites”")
            return
        frame = frame.f_back
