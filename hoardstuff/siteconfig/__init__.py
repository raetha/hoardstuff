"""Server settings: an environment variable pins one, otherwise the Settings page decides."""

from dataclasses import dataclass

from django.conf import settings
from django.utils.translation import gettext_lazy as _

from hoardstuff import clock, env, languages


@dataclass(frozen=True)
class Option:
    key: str
    label: str
    help: str = ""
    default: str = ""
    kind: str = "text"  # text, secret, switch, choice, color or file
    group: str = "server"
    link: str = ""
    choices: tuple = ()  # for a choice: what is saved, and what the page calls it

    @property
    def variable(self) -> str:
        return f"{env.PREFIX}{self.key.upper()}"

    @property
    def areas(self) -> list[tuple[str, list]]:
        """The choices, in the groups the page shows them in. Only time zones have a name for those."""
        return clock.by_area(self.choices) if self.key == "time_zone" else [("", list(self.choices))]

    @property
    def pinned(self) -> str:
        return "" if self.kind == "file" else env.get(self.key.upper())


OPTIONS = {
    option.key: option
    for option in (
        Option("site_name", "Name of this server", "Shown at the top of every page.", "HoardStuff"),
        Option(
            "language",
            _("Language"),
            _("For everyone who hasn't picked their own, and for pages that people open without an account."),
            languages.OURS,
            kind="choice",
            choices=tuple(settings.LANGUAGES),
        ),
        Option(
            "time_zone",
            _("Time zone"),
            _("Decides which day it is. People can pick another for themselves."),
            clock.DEFAULT_ZONE,
            kind="choice",
            choices=clock.ZONES,
        ),
        Option(
            "hours",
            _("Clock"),
            _("People can pick the other for themselves."),
            "24",
            kind="choice",
            choices=clock.HOURS,
        ),
        Option("currency", "Currency symbol", "Shown before what you paid for something.", "$"),
        Option(
            "currency_code",
            "Currency code",
            "Three letters, such as USD or EUR. Market prices are converted to it. "
            "Leave it empty for $, €, £ and ¥, which stand for USD, EUR, GBP and JPY then.",
        ),
        Option(
            "open_signup",
            "Let anyone who can open this page create an account",
            "Leave this off for a home server and add people yourself.",
            kind="switch",
        ),
        Option(
            "public_links",
            "Let people make a public link to a collection",
            "Anyone with such a link can look without an account. Turning this off stops every link at once.",
            "true",
            kind="switch",
        ),
        Option(
            "require_two_step",
            "Who has to use two-step sign-in",
            "Whoever has to and doesn't yet is asked to add an authenticator app or a passkey before going on.",
            "nobody",
            kind="choice",
            choices=(
                ("nobody", "Nobody: it is up to each person"),
                ("admins", "Everyone who runs this server"),
                ("everyone", "Everyone"),
            ),
        ),
        Option(
            "files_mb",
            "Room for each person's files, in MB",
            "For the receipts, rules and other files that people keep with their things. Pictures don't count. "
            "With 0, nobody can add any.",
            "1000",
        ),
        Option(
            "amazon_site",
            "Amazon site",
            "Wish lists link to searches at Amazon and other shops. Give the Amazon site for your country, such as "
            "www.amazon.co.uk, which also decides on the eBay site. Write none to leave Amazon out.",
            "www.amazon.com",
        ),
        Option(
            "tmdb_key",
            "TMDB key",
            "Posters, cast and running times for films and TV. Free for personal use. "
            "Without it, films come from Wikidata, which has no posters.",
            kind="secret",
            group="lookup",
            link="https://www.themoviedb.org/settings/api",
        ),
        Option(
            "bgg_token",
            "BoardGameGeek token",
            "Box art, player counts and complexity. BoardGameGeek has to approve your application first. "
            "Without it, board games come from Wikidata, which has no box art.",
            kind="secret",
            group="lookup",
            link="https://boardgamegeek.com/applications",
        ),
        Option(
            "igdb_client_id",
            "IGDB client ID",
            "Box art, platforms and more for video games. Register an application at Twitch, which owns IGDB, "
            "and copy its client ID and a client secret. Free for personal use. "
            "Without them, video games come from Wikidata, which has no box art.",
            group="lookup",
            link="https://dev.twitch.tv/console/apps",
        ),
        Option(
            "igdb_client_secret",
            "IGDB client secret",
            "Made on the same page, with New Secret.",
            kind="secret",
            group="lookup",
        ),
        Option(
            "metron_token",
            "Metron token",
            "Covers, writers, artists and variants for comics. Free: make an account at Metron, then an API token. "
            "Without it, comics come from the Grand Comics Database, without covers and only a few an hour.",
            kind="secret",
            group="lookup",
            link="https://metron.cloud/accounts/tokens/",
        ),
        Option(
            "brickset_key",
            "Brickset key",
            "Barcodes, minifigures and ages for LEGO sets, and larger pictures. Free, for 100 lookups a day. "
            "Without it, sets come from Rebrickable.",
            kind="secret",
            group="lookup",
            link="https://brickset.com/tools/webservices/requestkey",
        ),
        Option(
            "google_books_key",
            "Google Books key",
            "A second place to look when Open Library doesn't know a book. Works without a key, but is often busy.",
            kind="secret",
            group="lookup",
            link="https://developers.google.com/books/docs/v1/using#APIKey",
        ),
        Option(
            "refresh_days",
            "Look for newer details every so many days",
            "Each thing's source is asked again after this long. What someone filled in or changed "
            "themselves stays. 0 turns it off.",
            "30",
            group="lookup",
        ),
        Option(
            "price_days",
            "Look for newer market prices every so many days",
            "For types that have a source of prices. A value someone filled in themselves stays. 0 turns it off.",
            "7",
            group="lookup",
        ),
        Option(
            "lookup_contact",
            "Contact address for lookups",
            "Open Library and MusicBrainz ask apps to say who runs them, and Open Library then allows more "
            "requests. Sent with every lookup, so leave it empty if you'd rather not.",
            group="lookup",
        ),
        Option(
            "site_colors",
            "Give everyone the colours below",
            "People then can't pick a theme. They still choose between light and dark, "
            "and can switch to high contrast.",
            kind="switch",
            group="look",
        ),
        *(
            Option(f"{mode}_{part}", label, default=default, kind="color", group="look")
            for mode, defaults in (
                ("light", ("#ece6f0", "#cdf04a", "#ffffff")),
                ("dark", ("#1f1428", "#cdf04a", "#17101e")),
            )
            for part, label, default in zip(
                ("bar", "buttons", "background"), ("Top bar", "Buttons and marks", "Background"), defaults, strict=True
            )
        ),
        # The names of the uploaded files.
        Option("light_logo", "Logo on light pages", kind="file", group="look"),
        Option("dark_logo", "Logo on dark pages", kind="file", group="look"),
        Option("sso_name", "What people call it", "On the button: “Sign in with Authentik”.", "Authentik", group="sso"),
        Option(
            "sso_issuer",
            "Its address for HoardStuff",
            "It calls this the issuer. In Authentik it is “OpenID Configuration Issuer” on the provider's page, "
            "such as https://auth.example.org/application/o/hoardstuff/.",
            group="sso",
        ),
        Option("sso_client_id", "Client ID", group="sso"),
        Option("sso_client_secret", "Client secret", kind="secret", group="sso"),
        Option(
            "sso_new_accounts",
            "Let people who sign in there make an account here",
            "Without this, you add people yourself, and they link their account there.",
            kind="switch",
            group="sso",
        ),
        Option(
            "sso_both_steps",
            "Leave the second step to it",
            "People with two-step sign-in here then don't get asked for it when they come from there. "
            "Turn this on only if it asks for a second step itself.",
            kind="switch",
            group="sso",
        ),
        Option("google_client_id", "Google client ID", group="google"),
        Option("google_client_secret", "Google client secret", kind="secret", group="google"),
        Option(
            "url",
            "Address people open",
            "With https:// in front once https works. Let's Encrypt gives a certificate for this name.",
            group="https",
        ),
        Option(
            "lets_encrypt",
            "Get certificates from Let's Encrypt",
            kind="switch",
            group="https",
        ),
        Option(
            "https_only",
            "Send people who come over http to the https address",
            "Signing in over http sends passwords in the open. The server itself can always use http://localhost.",
            kind="switch",
            group="https",
        ),
        Option(
            "trusted_proxies",
            "Proxies to trust",
            "IP addresses or ranges, with spaces between them. HoardStuff believes what these say about who a "
            "request is from. Don't include addresses that people use themselves, or they can pretend to be anyone.",
            group="https",
        ),
        Option(
            "log_requests",
            "Write every request to the container's log",
            "With the address it came from, the person and the page. Signing in is always written there.",
            kind="switch",
            group="https",
        ),
        Option(
            "backup_every",
            "Make a backup",
            default="day",
            kind="choice",
            group="backups",
            choices=(("day", "Every day"), ("week", "Every week"), ("never", "Never by itself")),
        ),
        Option(
            "backup_hour",
            "At",
            "If the server is off at that time, the backup is made once it is on again.",
            "3",
            kind="choice",
            group="backups",
            choices=tuple((str(hour), f"{hour}:00") for hour in range(24)),
        ),
        Option(
            "backup_keep",
            "How many to keep",
            "The oldest goes when there is a new one.",
            "7",
            group="backups",
        ),
        Option(
            "mail_host",
            "Mail server",
            "Its name, such as smtp.example.org. Your provider's help pages have it.",
            group="mail",
        ),
        Option(
            "mail_security",
            "Encryption",
            default="starttls",
            kind="choice",
            group="mail",
            choices=(
                ("starttls", "STARTTLS, usually port 587"),
                ("tls", "TLS, usually port 465"),
                ("none", "None, only for a mail server of your own"),
            ),
        ),
        Option("mail_port", "Port", default="587", group="mail"),
        Option(
            "mail_user",
            "Username",
            "Often your whole email address. Leave it empty if the server doesn't ask.",
            group="mail",
        ),
        Option(
            "mail_password",
            "Password",
            "If that account has two-step sign-in, your provider probably wants an app password.",
            kind="secret",
            group="mail",
        ),
        Option(
            "mail_from",
            "Send from",
            "The address people see. It usually has to be one of that account's own.",
            group="mail",
        ),
    )
}


def saved() -> dict[str, str]:
    from .models import Setting

    return dict(Setting.objects.values_list("key", "value"))


def values() -> dict[str, str]:
    found = saved()
    return {key: option.pinned or found.get(key, option.default) for key, option in OPTIONS.items()}


def get(key: str) -> str:
    return values()[key]


def enabled(key: str) -> bool:
    return on(get(key))


def on(value: str) -> bool:
    return value.lower() in ("1", "true", "yes", "on")


def save(key: str, value: str) -> None:
    from .models import Setting

    Setting.objects.update_or_create(key=OPTIONS[key].key, defaults={"value": value})


def context(request) -> dict:
    """Template context. Not called site_name, which the sign-in page sets to the address."""
    from hoardstuff import BUILD

    from . import branding

    current = values()
    look = branding.look(getattr(request, "user", None), current)
    return {"server_name": current["site_name"], "currency": current["currency"], "version": BUILD, "look": look}
