"""How often someone may guess, or make an account, before they have to wait.

Three counts together, since each alone can be got around: from one address at one name, from one address at
any name, and from anywhere at one name. They have a cache of their own, so that nobody can push them out of it.
"""

import ipaddress

from django.core.cache import caches

from .models import Device

WINDOW = 15 * 60
HERE_AT_NAME = 10
HERE = 40
AT_NAME = 100
NEW_ACCOUNTS = 5
FORGOTTEN = 10


def _held():
    return caches["guesses"]


def count(key: str) -> int:
    """How often this was called with *key* in the last quarter of an hour, this time included."""
    _held().add(key, 0, WINDOW)
    try:
        return _held().incr(key)
    except ValueError:  # it expired in between
        _held().set(key, 1, WINDOW)
        return 1


def forget(key: str) -> None:
    _held().delete(key)


def _take_back(key: str) -> None:
    try:
        _held().decr(key)
    except ValueError:
        pass


def _where(request) -> str:
    """The address, or for IPv6 the network, since one connection has billions of those addresses."""
    address = request.META.get("REMOTE_ADDR", "")
    try:
        if ipaddress.ip_address(address).version == 6:
            return str(ipaddress.ip_network(f"{address}/64", strict=False).network_address)
    except ValueError:
        pass
    return address


def _shared(request) -> bool:
    """Whether everyone seems to have this address, because it is a proxy's that Settings doesn't name yet."""
    return getattr(request, "through_proxy", False) and not getattr(request, "proxy_trusted", False)


def _keys(request, username: str) -> tuple[str, str, str]:
    name = "".join(c if c.isalnum() else f"_{ord(c)}" for c in username.lower())[:150]
    where = _where(request).replace(":", "_")
    return f"sign-in:{where}:{name}", f"sign-in:{where}", f"sign-in-name:{name}"


def may_sign_in(request, username: str) -> bool:
    """Counts a try before the password is looked at, so guesses sent at the same moment can't slip past."""
    here_at_name, here, at_name = _keys(request, username)
    if count(here) > HERE and not _shared(request):
        return False
    if count(here_at_name) > HERE_AT_NAME:
        return False
    if count(at_name) <= AT_NAME:
        return True
    # Someone is guessing from many addresses. The person themselves still gets in where they are known.
    return Device.objects.filter(user__username=username.lower(), address=request.META.get("REMOTE_ADDR", "")).exists()


def signed_in(request, username: str) -> None:
    here_at_name, here, at_name = _keys(request, username)
    forget(here_at_name)
    _take_back(here)
    _take_back(at_name)


def may_go_elsewhere(request) -> bool:
    """Whether to ask another service about someone again, which keeps a worker busy while it answers."""
    return count(f"elsewhere:{_where(request).replace(':', '_')}") <= HERE or _shared(request)


def may_sign_up(request) -> bool:
    return count(f"sign-up:{_where(request).replace(':', '_')}") <= NEW_ACCOUNTS


def may_ask_for_password(request) -> bool:
    return count(f"forgot:{_where(request).replace(':', '_')}") <= FORGOTTEN or _shared(request)
