"""Sending email through the mail server or the Google account that Settings names.

What an email says is a template in templates/mail: its first line is the subject. Links in one use the address
in Settings, never the one a request came to. Whoever sends a request can make that up, and would get the link."""

import logging
import smtplib
import socket
import ssl
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from email.utils import formataddr
from urllib.parse import urlsplit

from django.core.cache import cache
from django.core.mail import EmailMessage, make_msgid
from django.core.mail.backends.smtp import EmailBackend
from django.db import connection, transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import translation
from django.utils.translation import gettext as _

from hoardstuff import https, languages, siteconfig

from . import google
from .errors import Unsent

log = logging.getLogger(__name__)

TIMEOUT = 15  # seconds the mail server gets for each answer
PROBLEM = "mail-problem"

_pool = ThreadPoolExecutor(2, thread_name_prefix="mail")


def missing(current: dict[str, str] | None = None) -> list[str]:
    """The settings that have to be filled in before anything can be sent."""
    current = current or siteconfig.values()
    needed = google.NEEDED if google.chosen(current) else ("mail_host", "mail_from")
    found = [key for key in needed if not current[key]]
    try:
        there = https.web_address(current["url"])
    except ValueError:
        there = ""
    return found if there else [*found, "url"]


def ready() -> bool:
    return not missing()


def link(name: str, *args) -> str:
    return https.web_address(siteconfig.get("url")) + reverse(name, args=args)


def _sender(current: dict[str, str]) -> str:
    return current["mail_from"] or (current["mail_google_address"] if google.chosen(current) else "")


def _server(current: dict[str, str]) -> EmailBackend:
    try:
        port = int(current["mail_port"])
    except ValueError as error:
        raise Unsent(_("The port has to be a number, such as 587.")) from error
    return EmailBackend(
        alias="hoardstuff",
        host=current["mail_host"],
        port=port,
        username=current["mail_user"],
        password=current["mail_password"],
        use_ssl=current["mail_security"] == "tls",
        # Also for a value nobody knows, so that a typing error doesn't send the password in the open.
        use_tls=current["mail_security"] not in ("tls", "none"),
        timeout=TIMEOUT,
    )


def _reason(error: Exception, current: dict[str, str]) -> str:
    host, port = current["mail_host"], current["mail_port"]
    match error:
        case smtplib.SMTPAuthenticationError():
            return _("The mail server refused the username or password. Many providers want an app password here.")
        case smtplib.SMTPSenderRefused():
            return _("The mail server doesn't let this account send from %(mail_from)s.") % {
                "mail_from": current["mail_from"]
            }
        case smtplib.SMTPRecipientsRefused():
            return _("The mail server refused the address it should go to.")
        case smtplib.SMTPNotSupportedError():
            return _("The mail server doesn't offer this kind of encryption or sign-in on this port.")
        case ssl.SSLCertVerificationError():
            return _("The mail server's certificate isn't valid for %(host)s.") % {"host": host}
        case ssl.SSLError():
            return _("The encryption doesn't fit this port. Port 587 usually wants STARTTLS, and 465 TLS.")
        case socket.gaierror():
            return _("There is no server named %(host)s.") % {"host": host}
        case TimeoutError() | ConnectionError():
            return _("%(host)s doesn't answer on port %(port)s.") % {"host": host, "port": port}
        case smtplib.SMTPServerDisconnected():
            return _("The mail server hung up. The password may be wrong, or the encryption may not fit this port.")
        case smtplib.SMTPResponseException():
            return _("The mail server answered with error %(code)s.") % {"code": error.smtp_code}
    return _("The mail server couldn't be used. The container's log says more.")


def send(to: str, template: str, language: str = "", **about) -> None:
    """Sends one email now, or raises Unsent. While someone waits for a page, only do this if they need to
    know whether it worked.

    It is in the language of the *person* it is about, unless another is given: whoever causes an email may speak
    another one, and mail.later runs where no page has set any."""
    current = siteconfig.values()
    if lacks := missing(current):
        raise Unsent(
            _("Email isn't set up: %(settings)s.")
            % {"settings": ", ".join(str(siteconfig.OPTIONS[key].label) for key in lacks)}
        )
    site = https.web_address(current["url"])
    about = {**about, "server_name": current["site_name"], "site": site}
    with translation.override(language or languages.of(about.get("person"))):
        subject, _end, body = render_to_string(f"mail/{template}.txt", about).strip().partition("\n")
    message = EmailMessage(
        " ".join(subject.split()),
        body.strip() + "\n",
        formataddr((" ".join(current["site_name"].split()), _sender(current))),
        [to],
        headers={
            "Message-ID": make_msgid(domain=urlsplit(site).hostname),
            "Auto-Submitted": "auto-generated",  # so that nobody's holiday answer comes back
        },
    )
    try:
        deliver(message, current)
    except Unsent as error:
        cache.set(PROBLEM, str(error), None)
        raise
    except Exception as error:  # a mail server can fail in more ways than smtplib knows
        log.warning("An email couldn't be sent: %s: %s", type(error).__name__, error)
        reason = _reason(error, current)
        cache.set(PROBLEM, reason, None)
        raise Unsent(reason) from error
    cache.delete(PROBLEM)


def deliver(message: EmailMessage, current: dict[str, str]) -> None:
    if google.chosen(current):
        google.deliver(message, current)
    else:
        _server(current).send_messages([message])


def later(work: Callable, *args, **more) -> None:
    """Does something that sends email without keeping anyone waiting. How long a page takes then doesn't tell
    a stranger whether there was anyone to write to. Nothing goes out about what isn't saved in the end."""

    def run():
        try:
            work(*args, **more)
        except Unsent:
            pass  # noted by send
        except Exception:
            log.exception("could not send an email")
        finally:
            connection.close()

    transaction.on_commit(lambda: _pool.submit(run))


def problem() -> str:
    """Why the last email couldn't be sent, if it couldn't."""
    return cache.get(PROBLEM, "")
