"""How people reach HoardStuff: its own HTTPS, and reverse proxies in front of it."""

import ipaddress
from urllib.parse import urlsplit

from django.utils.translation import gettext as _

from hoardstuff import siteconfig

PORT = 8443  # inside the container


def web_address(value: str) -> str:
    """The address people open, tidied: scheme, name and port. Raises ValueError with what is wrong."""
    value = value.strip().rstrip("/")
    if not value:
        return ""
    try:
        parts = urlsplit(value if "://" in value else f"https://{value}")
        port = parts.port
        host = (parts.hostname or "").encode("idna").decode()
    except ValueError as error:  # UnicodeError is one too
        raise ValueError(_("That address can't be read. Write it like https://hoard.example.org.")) from error
    if parts.scheme not in ("http", "https") or not host or parts.path or parts.query or parts.username:
        raise ValueError(_("Write the address like https://hoard.example.org, with nothing after the name."))
    host = f"[{host}]" if ":" in host else host
    return f"{parts.scheme}://{host}" + (f":{port}" if port else "")


def networks(value: str) -> list:
    """The addresses and ranges in a setting. Raises ValueError with what is wrong."""
    found = []
    for part in value.replace(",", " ").split():
        try:
            found.append(ipaddress.ip_network(part, strict=False))
        except ValueError as error:
            raise ValueError(
                _("“%(part)s” isn't an IP address or range, such as 172.18.0.5 or 172.18.0.0/16.") % {"part": part}
            ) from error
    return found


def bases(request) -> list[str]:
    """The addresses that another service can send people back to: the one people open, and the one in use now."""
    public = siteconfig.get("url").rstrip("/") if host() else ""
    return list(dict.fromkeys(filter(None, (public, f"{request.scheme}://{request.get_host()}"))))


def host() -> str:
    """The name in the address people open, if that is an https one."""
    try:
        parts = urlsplit(web_address(siteconfig.get("url")))
    except ValueError:
        return ""
    return (parts.hostname or "") if parts.scheme == "https" else ""
