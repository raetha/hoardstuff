"""Sending email from a Google account, without its password.

Whoever runs the server connects the account once, at Google. That gives a token that can send email and nothing
else. It goes to the Gmail API and not to Google's mail server, which only takes a token that can also read and
delete everything in the mailbox."""

import base64
import logging
from email import policy

from django.core.mail import EmailMessage
from django.urls import reverse
from django.utils.translation import gettext as _

from hoardstuff import siteconfig
from hoardstuff.lookup.doubt import address
from hoardstuff.plugins.web import ServiceError, send
from hoardstuff.sso import GOOGLE, Service, openid

from .errors import Unsent

log = logging.getLogger(__name__)

MAY_SEND = "https://www.googleapis.com/auth/gmail.send"
SEND = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
CLIENT = ("mail_google_id", "mail_google_secret")
NEEDED = (*CLIENT, "mail_google_token")
TIMEOUT = (5, 15)


def chosen(current: dict[str, str]) -> bool:
    return current["mail_through"] == "google"


def _service(current: dict[str, str]) -> Service:
    # Its key keeps an answer for signing in from counting here, and the other way around.
    return Service("mail", "Google", GOOGLE, *(current[key] for key in CLIENT), asks_again=False)


# ---- connecting the account


def start(request) -> str:
    """The address at Google where someone picks the account and agrees."""
    return openid.start(
        request,
        _service(siteconfig.values()),
        back=request.build_absolute_uri(reverse("mail_google_back")),
        scope=f"openid email {MAY_SEND}",
        access_type="offline",
        prompt="select_account consent",  # without consent, Google gives no lasting token the second time
    )


def finish(request) -> str:
    """Keeps the way in to the account that was picked, and gives its address."""
    current = siteconfig.values()
    somebody, tokens, _after = openid.answered(request, _service(current))
    if MAY_SEND not in str(tokens.get("scope")).split():
        raise openid.Refused(_("Google wasn't told that HoardStuff may send email. Connect again, and tick that box."))
    if not (tokens.get("refresh_token") and somebody.email):
        raise openid.Refused(_("Google didn't give lasting access to the account. Please try again."))
    if current["mail_google_address"] != somebody.email:  # taking away the same account's would end the new one too
        _take_back(current)
    siteconfig.save("mail_google_token", str(tokens["refresh_token"]))
    siteconfig.save("mail_google_address", somebody.email)
    return somebody.email


def disconnect() -> None:
    _take_back(siteconfig.values())
    siteconfig.save("mail_google_token", "")
    siteconfig.save("mail_google_address", "")


def _take_back(current: dict[str, str]) -> None:
    """Tells Google that the token is no longer needed. If that fails, nobody has it any more anyway."""
    if not current["mail_google_token"]:
        return
    try:
        where = openid.about(_service(current)).get("revocation_endpoint")
        if address(where, ("https",)):
            send("Google", where, form={"token": current["mail_google_token"]}, timeout=TIMEOUT)
    except (ServiceError, ValueError) as error:
        log.warning("Google wasn't told that its account is no longer used: %s", error)


# ---- sending


def _access(current: dict[str, str]) -> str:
    """A token for the next hour. Email is rare here, so it isn't kept."""
    service = _service(current)
    form = {"grant_type": "refresh_token", "refresh_token": current["mail_google_token"]}
    status, answer = openid.ask_tokens(service, openid.about(service), form)
    if status == 200 and answer.get("access_token"):
        return answer["access_token"]
    if answer.get("error") == "invalid_grant":
        raise Unsent(_("Google no longer lets HoardStuff send from this account. Connect it again."))
    if answer.get("error") in openid.BAD_CLIENT:
        raise Unsent(_("Google doesn't accept the client ID and secret."))
    raise Unsent(_("Google answered with error %(code)s.") % {"code": status})


def deliver(message: EmailMessage, current: dict[str, str]) -> None:
    raw = base64.urlsafe_b64encode(message.message().as_bytes(policy=policy.SMTP)).decode()
    try:
        headers = {"Authorization": f"Bearer {_access(current)}"}
        status, answer = send("Google", SEND, json={"raw": raw}, headers=headers, timeout=TIMEOUT)
    except ServiceError as error:
        raise Unsent(str(error)) from error
    if status != 200:
        raise Unsent(_refusal(status, answer))


def _refusal(status: int, answer) -> str:
    error = answer.get("error") if isinstance(answer, dict) else None
    error = error if isinstance(error, dict) else {}
    reasons = {str(one.get("reason")) for one in error.get("errors") or [] if isinstance(one, dict)}
    log.warning("Google refused an email (%s, %s): %.300s", status, reasons or "no reason", error.get("message"))
    if "accessNotConfigured" in reasons:
        return _("The Gmail API isn't turned on in your project at Google. Turn it on there, and wait a few minutes.")
    if reasons & {"dailyLimitExceeded", "userRateLimitExceeded", "rateLimitExceeded", "quotaExceeded"}:
        return _("This Google account has sent as much as it may for now.")
    if status in (401, 403):
        return _("Google doesn't let HoardStuff send from this account. Connect it again.")
    return _("Google answered with error %(code)s. The container's log says more.") % {"code": status}
