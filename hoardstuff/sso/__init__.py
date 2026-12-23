"""Signing in with an account somewhere else: a service that whoever runs the server runs too, or Google.

Both speak OpenID Connect (`openid.py`). Which HoardStuff account it opens is decided by a link that the person
made themselves (`models.Identity`), never by a name or an email address."""

from dataclasses import dataclass, field

from django.utils.translation import gettext as _

from hoardstuff import siteconfig

GOOGLE = "https://accounts.google.com"
WELL_KNOWN = "/.well-known/openid-configuration"


@dataclass(frozen=True)
class Service:
    key: str  # in its addresses
    name: str
    issuer: str
    client_id: str
    client_secret: str = field(repr=False)
    new_accounts: bool = False  # someone without an account here can make one
    both_steps: bool = False  # its word is enough for people with two-step sign-in too
    asks_again: bool = True  # it can be told to make someone prove who they are, and says when they did


def issuer(value: str) -> str:
    """A service's address, tidied. People copy it from where it is easiest to find, so either form will do."""
    value = value.strip()
    if not value:
        return ""
    if "://" not in value:
        value = f"https://{value}"
    if not value.startswith("https://"):
        raise ValueError(_("The service's address has to start with https://."))
    return value.removesuffix(WELL_KNOWN)


def services() -> dict[str, Service]:
    """Those that are set up."""
    now = siteconfig.values()
    try:
        address = issuer(now["sso_issuer"])
    except ValueError:
        address = now["sso_issuer"]  # set in the container. Using it says what is wrong.
    known = (
        Service(
            "sso",
            now["sso_name"],
            address,
            now["sso_client_id"],
            now["sso_client_secret"],
            new_accounts=siteconfig.on(now["sso_new_accounts"]),
            both_steps=siteconfig.on(now["sso_both_steps"]),
        ),
        Service(
            "google",
            "Google",
            GOOGLE,
            now["google_client_id"],
            now["google_client_secret"],
            # Anyone at all has a Google account, so this is the same question as who may sign up.
            new_accounts=siteconfig.on(now["open_signup"]),
            asks_again=False,
        ),
    )
    return {one.key: one for one in known if one.issuer and one.client_id and one.client_secret}


def ways_left(user, *, without=None) -> bool:
    """Whether someone can still get in without this passkey or linked account."""
    if user.has_usable_password():
        return True
    if any(passkey != without for passkey in user.passkeys.all()):
        return True
    issuers = {service.issuer.rstrip("/") for service in services().values()}
    return any(one != without and one.issuer.rstrip("/") in issuers for one in user.identities.all())
