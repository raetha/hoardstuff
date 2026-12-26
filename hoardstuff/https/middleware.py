import ipaddress
import logging
import re
import ssl
import time
from urllib.parse import quote, urlsplit

from django.conf import settings
from django.http import HttpResponse, HttpResponseNotFound, HttpResponseRedirect

from hoardstuff import https, siteconfig

from . import certificate, lets_encrypt

log = logging.getLogger("hoardstuff.requests")

CHALLENGES = "/.well-known/acme-challenge/"


def address(value: str):
    """An IP address from a header, which can come with a port, or None."""
    value = value.strip().strip('"')
    if match := re.fullmatch(r"\[(.+)\](:\d+)?|([\d.]+):\d+", value):
        value = match[1] or match[3]
    try:
        found = ipaddress.ip_address(value)
    except ValueError:
        return None
    return getattr(found, "ipv4_mapped", None) or found


def client_address(peer, forwarded: str, trusted: list):
    """Who a request is from. Each proxy adds who it heard from at the end of the list, so it is read
    from there, for as long as a trusted proxy wrote it. Anything before that can be made up."""
    who = peer
    for part in reversed(forwarded.split(",")):
        if not any(who in network for network in trusted):
            break
        earlier = address(part)
        if earlier is None:
            break
        who = earlier
    return who


def loggable(path: str) -> str:
    """A path without the parts that would let whoever reads the log in."""
    return re.sub(r"^(/(?:welcome|shared|account/email)/).+", r"\1…", quote(path, safe="/…"))


class FrontDoorMiddleware:
    """Works out who a request is from and whether it came over https, before anything else asks.

    Afterwards REMOTE_ADDR is the person's address and request.is_secure() is right. The headers a
    proxy adds are taken away, so nothing else can believe them by mistake.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        meta = request.META
        if request.path.startswith(CHALLENGES):
            proof = lets_encrypt.proof(request.path.removeprefix(CHALLENGES))
            return HttpResponse(proof, content_type="text/plain") if proof else HttpResponseNotFound()

        forwarded = meta.pop("HTTP_X_FORWARDED_FOR", "")
        scheme = meta.pop("HTTP_X_FORWARDED_PROTO", "").split(",")[0].strip().lower()
        if isinstance(meta.get("gunicorn.socket"), ssl.SSLSocket):
            meta["wsgi.url_scheme"] = "https"
        # Files that are the same for everyone, and the container's own health check
        if request.path.startswith((settings.STATIC_URL, "/health/")):
            return self.get_response(request)

        started = time.monotonic()
        current = request.siteconfig = siteconfig.values()
        peer = address(meta.get("REMOTE_ADDR", ""))
        try:
            trusted = https.networks(current["trusted_proxies"])
        except ValueError:
            trusted = []
        request.peer = str(peer or "")
        request.through_proxy = bool(forwarded or scheme)
        request.proxy_trusted = peer is not None and any(peer in network for network in trusted)
        if request.proxy_trusted:
            meta["REMOTE_ADDR"] = str(client_address(peer, forwarded, trusted))
            if tell := getattr(meta.get("gunicorn.socket"), "visitor_is", None):
                tell(meta["REMOTE_ADDR"])  # so that one slow visitor isn't taken for all of them (worker.py)
        public = urlsplit(current["url"])
        if scheme == "https" and (
            request.proxy_trusted
            # Saying so at the https address people open is enough. Someone who makes it up only gets
            # cookies that their own browser won't send back.
            or (public.scheme == "https" and meta.get("HTTP_HOST", "").lower() == public.netloc.lower())
        ):
            meta["wsgi.url_scheme"] = "https"

        if request.is_secure():
            self._take_cookies(request)
            response = self.get_response(request)
            self._give_cookies(response)
        elif self._send_to_https(request, current):
            response = HttpResponseRedirect(current["url"].rstrip("/") + request.get_full_path())
        else:
            response = self.get_response(request)
        if siteconfig.on(current["log_requests"]):
            user = getattr(request, "user", None)
            who = user.username if user is not None and user.is_authenticated else "-"
            took = (time.monotonic() - started) * 1000
            log.info(
                "%s %s %s %s %s %.0fms", meta.get("REMOTE_ADDR") or "-", who, request.method,
                loggable(request.path), response.status_code, took,
            )  # fmt: skip
        return response

    def _send_to_https(self, request, current) -> bool:
        if request.method not in ("GET", "HEAD") or request.through_proxy or not siteconfig.on(current["https_only"]):
            return False
        if not current["url"].startswith("https://"):
            return False
        # Always open from the server itself, to put right a certificate that went wrong
        name = request.META.get("HTTP_HOST", "").rsplit(":", 1)[0]
        if name in ("localhost", "127.0.0.1"):
            return False
        details = certificate.current()
        return details is not None and not details.expired

    # Over https the cookies that sign people in have a name that browsers only accept over https.
    # That keeps them apart from the ones for http at the same name, which couldn't replace them.

    names = (settings.SESSION_COOKIE_NAME, settings.CSRF_COOKIE_NAME)

    def _take_cookies(self, request) -> None:
        for name in self.names:
            request.COOKIES.pop(name, None)
            if (value := request.COOKIES.pop(f"__Host-{name}", None)) is not None:
                request.COOKIES[name] = value

    def _give_cookies(self, response) -> None:
        for name in self.names:
            if cookie := response.cookies.pop(name, None):
                cookie.set(f"__Host-{name}", cookie.value, cookie.coded_value)
                response.cookies[f"__Host-{name}"] = cookie
        for cookie in response.cookies.values():
            cookie["secure"] = True
