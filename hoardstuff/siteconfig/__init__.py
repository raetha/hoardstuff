"""Server settings: an environment variable pins one, otherwise the Settings page decides."""

from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.utils.translation import gettext_lazy as _

from hoardstuff import clock, env, kept, languages


@dataclass(frozen=True)
class Option:
    key: str
    label: str
    help: str = ""
    default: str = ""
    kind: str = "text"  # text, secret, switch, choice, color, file, or kept: filled in by HoardStuff itself
    group: str = "server"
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
        return "" if self.kind in ("file", "kept") else env.get(self.key.upper())


OPTIONS = {
    option.key: option
    for option in (
        # By which other programs know it, also at another address: api/reading.py.
        Option("server_id", _("Number of this server"), kind="kept", group="programs"),
        Option("site_name", _("Name of this server"), _("Shown at the top of every page."), "HoardStuff"),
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
        Option("currency", _("Currency symbol"), _("Shown before what you paid for something."), "$"),
        Option(
            "currency_code",
            _("Currency code"),
            _(
                "Three letters, such as USD or EUR. Market prices are converted to it. "
                "Leave it empty for $, €, £ and ¥, which stand for USD, EUR, GBP and JPY then."
            ),
        ),
        Option(
            "open_signup",
            _("Let anyone who can open this page create an account"),
            _("Leave this off for a home server and add people yourself."),
            kind="switch",
        ),
        Option(
            "public_links",
            _("Let people make a public link to a collection"),
            _("Anyone with such a link can look without an account. Turning this off stops every link at once."),
            "true",
            kind="switch",
        ),
        Option(
            "require_two_step",
            _("Who has to use two-step sign-in"),
            _("Whoever has to and doesn't yet is asked to add an authenticator app or a passkey before going on."),
            "nobody",
            kind="choice",
            choices=(
                ("nobody", _("Nobody: it is up to each person")),
                ("admins", _("Everyone who runs this server")),
                ("everyone", _("Everyone")),
            ),
        ),
        Option(
            "history_days",
            _("Keep what people changed for so many days"),
            _("As long as that, a change can be undone. After it, what a thing was before is deleted. 0 keeps it all."),
            "365",
        ),
        Option(
            "marketplace",
            _("Look for new versions in the marketplace once a day"),
            _(
                "It asks GitHub for a list, and says nothing about this server. Types and themes, which hold no code, "
                "are then updated by themselves. Features and services wait for your yes."
            ),
            "true",
            kind="switch",
        ),
        # Features that are part of HoardStuff (extras/). Their switches are in the marketplace.
        Option("lists", _("Lists and favorites"), default="true", kind="switch", group="extras"),
        Option("wish_lists", _("Wish lists"), default="true", kind="switch", group="extras"),
        Option("loans", _("Loans"), default="true", kind="switch", group="extras"),
        Option(
            "files_mb",
            _("Room for each person's files, in MB"),
            _(
                "For the receipts, rules and other files that people keep with their things. Pictures don't count. "
                "With 0, nobody can add any."
            ),
            "1000",
        ),
        Option(
            "amazon_site",
            _("Amazon site"),
            _(
                "Things and wishes link to their page at Amazon, or to a search there. Give the Amazon site for your "
                "country, such as www.amazon.co.uk, which also decides on the eBay site for wishes. Write none to "
                "leave Amazon out."
            ),
            "www.amazon.com",
        ),
        Option(
            "tmdb_key",
            _("TMDB key"),
            _(
                "Posters, cast and running times for films and TV. Free for personal use. "
                "Without it, films come from Wikidata, which has no posters."
            ),
            kind="secret",
            group="lookup",
        ),
        Option(
            "bgg_token",
            _("BoardGameGeek token"),
            _(
                "Box art, player counts and complexity. BoardGameGeek has to approve your application first. "
                "Without it, board games come from Wikidata, which has no box art."
            ),
            kind="secret",
            group="lookup",
        ),
        Option(
            "igdb_client_id",
            _("IGDB client ID"),
            _(
                "Box art, platforms and more for video games. Register an application at Twitch, which owns IGDB, "
                "and copy its client ID and a client secret. Free for personal use. "
                "Without them, video games come from Wikidata, which has no box art."
            ),
            group="lookup",
        ),
        Option(
            "igdb_client_secret",
            _("IGDB client secret"),
            _("Made on the same page, with New Secret."),
            kind="secret",
            group="lookup",
        ),
        Option(
            "discogs_client_id",
            _("Discogs consumer key"),
            _(
                "Finds pressings that MusicBrainz doesn't have, and lets people link their Discogs account by saying "
                "yes there. Free: create an application on Discogs' page for developers, and copy its consumer key "
                "and consumer secret."
            ),
            group="lookup",
        ),
        Option(
            "discogs_client_secret",
            _("Discogs consumer secret"),
            _("On the same page, below the key."),
            kind="secret",
            group="lookup",
        ),
        Option(
            "brickset_key",
            _("Brickset key"),
            _(
                "Barcodes, minifigures and ages for LEGO sets, and larger pictures. Free, for 100 lookups a day. "
                "Without it, sets come from Rebrickable. People can also link their Brickset account with it, without "
                "a key of their own. That takes 24 of those a day for each of them."
            ),
            kind="secret",
            group="lookup",
        ),
        Option(
            "rebrickable_key",
            _("Rebrickable key"),
            _(
                "Lets people link their Rebrickable account without a key of their own. Free. Looking sets up works "
                "without it."
            ),
            kind="secret",
            group="lookup",
        ),
        Option(
            "google_books_key",
            _("Google Books key"),
            _("A second place to look when Open Library doesn't know a book. Works without a key, but is often busy."),
            kind="secret",
            group="lookup",
        ),
        Option(
            "keywords",
            _("Recognize what is in pictures"),
            _(
                "Things of some types then get keywords from their pictures, such as flowers or earrings. This server "
                "does that itself: no picture leaves it."
            ),
            kind="switch",
            group="keywords",
        ),
        Option(
            "keywords_model",
            _("Model"),
            _(
                "All three do well on photos, so small is enough for most. A larger one is better at abstract art, "
                "and takes longer. After a change, every picture is looked at again."
            ),
            "small",
            kind="choice",
            choices=(
                ("small", _("Small: for a Raspberry Pi and the like")),
                ("medium", _("Medium: for most home servers")),
                ("large", _("Large: for a lot of art on a fast server")),
            ),
            group="keywords",
        ),
        Option(
            "picture_search",
            _("Search pictures for any phrase"),
            _(
                "Searching for “a woman reading a book” then also shows pictures that look like it. This needs "
                "keywords from pictures too, and a second, larger download."
            ),
            kind="switch",
            group="keywords",
        ),
        Option(
            "refresh_days",
            _("Look for newer details every so many days"),
            _(
                "Each thing's source is asked again after this long. What someone filled in or changed "
                "themselves stays. 0 turns it off."
            ),
            "30",
            group="lookup",
        ),
        Option(
            "price_days",
            _("Look for newer market prices every so many days"),
            _(
                "Empty is as often as suits each source: every day for Magic cards, every month for coins. A number "
                "counts for all of them. A value someone filled in themselves stays. 0 turns it off."
            ),
            group="lookup",
        ),
        Option(
            "lookup_contact",
            _("Contact address for lookups"),
            _(
                "Open Library and MusicBrainz ask apps to say who runs them, and Open Library then allows more "
                "requests. Sent with every lookup, so leave it empty if you'd rather not."
            ),
            group="lookup",
        ),
        Option(
            "site_colors",
            _("Give everyone the colours below"),
            _(
                "People then can't pick a theme. They still choose between light and dark, "
                "and can switch to high contrast."
            ),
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
                ("bar", "buttons", "background"),
                (_("Top bar"), _("Buttons and marks"), _("Background")),
                defaults,
                strict=True,
            )
        ),
        # The names of the uploaded files.
        Option("light_logo", _("Logo on light pages"), kind="file", group="look"),
        Option("dark_logo", _("Logo on dark pages"), kind="file", group="look"),
        Option(
            "sso_name",
            _("What people call it"),
            _("On the button: “Sign in with Authentik”."),
            "Authentik",
            group="sso",
        ),
        Option(
            "sso_issuer",
            _("Its address for HoardStuff"),
            _(
                "It calls this the issuer. In Authentik it is “OpenID Configuration Issuer” on the provider's page, "
                "such as https://auth.example.org/application/o/hoardstuff/."
            ),
            group="sso",
        ),
        Option("sso_client_id", _("Client ID"), group="sso"),
        Option("sso_client_secret", _("Client secret"), kind="secret", group="sso"),
        Option(
            "sso_new_accounts",
            _("Let people who sign in there make an account here"),
            _("Without this, you add people yourself, and they link their account there."),
            kind="switch",
            group="sso",
        ),
        Option(
            "sso_both_steps",
            _("Leave the second step to it"),
            _(
                "People with two-step sign-in here then don't get asked for it when they come from there. "
                "Turn this on only if it asks for a second step itself."
            ),
            kind="switch",
            group="sso",
        ),
        Option("google_client_id", _("Google client ID"), group="google"),
        Option("google_client_secret", _("Google client secret"), kind="secret", group="google"),
        Option(
            "url",
            _("Address people open"),
            _("With https:// in front once https works. Let's Encrypt gives a certificate for this name."),
            group="https",
        ),
        Option(
            "lets_encrypt",
            _("Get certificates from Let's Encrypt"),
            kind="switch",
            group="https",
        ),
        Option(
            "https_only",
            _("Send people who come over http to the https address"),
            _("Signing in over http sends passwords in the open. The server itself can always use http://localhost."),
            kind="switch",
            group="https",
        ),
        Option(
            "trusted_proxies",
            _("Proxies to trust"),
            _(
                "IP addresses or ranges, with spaces between them. HoardStuff believes what these say about who a "
                "request is from. Don't include addresses that people use themselves, or they can pretend to be anyone."
            ),
            group="https",
        ),
        Option(
            "log_requests",
            _("Write every request to the container's log"),
            _("With the address it came from, the person and the page. Signing in is always written there."),
            kind="switch",
            group="https",
        ),
        Option(
            "backup_every",
            _("Make a backup"),
            default="day",
            kind="choice",
            group="backups",
            choices=(("day", _("Every day")), ("week", _("Every week")), ("never", _("Never by itself"))),
        ),
        Option(
            "backup_hour",
            _("At"),
            _("If the server is off at that time, the backup is made once it is on again."),
            "3",
            kind="choice",
            group="backups",
            choices=tuple((str(hour), f"{hour}:00") for hour in range(24)),
        ),
        Option(
            "backup_keep",
            _("How many to keep"),
            _("The oldest goes when there is a new one."),
            "7",
            group="backups",
        ),
        Option(
            "mail_through",
            _("Send through"),
            default="server",
            kind="choice",
            group="mail",
            choices=(("server", _("A mail server")), ("google", _("A Google account"))),
        ),
        Option(
            "mail_from",
            _("Send from"),
            _(
                "The address people see. It usually has to be one of that account's own. "
                "With a Google account, leave it empty to use its main address."
            ),
            group="mail",
        ),
        Option("mail_google_id", _("Google client ID"), group="mail_google"),
        Option("mail_google_secret", _("Google client secret"), kind="secret", group="mail_google"),
        # What Google gave when the account was connected.
        Option("mail_google_token", _("Google account"), kind="kept", group="mail_account"),
        Option("mail_google_address", _("Address of the Google account"), kind="kept", group="mail_account"),
        Option(
            "mail_host",
            _("Mail server"),
            _("Its name, such as smtp.example.org. Your provider's help pages have it."),
            group="mail_server",
        ),
        Option(
            "mail_security",
            _("Encryption"),
            default="starttls",
            kind="choice",
            group="mail_server",
            choices=(
                ("starttls", _("STARTTLS, usually port 587")),
                ("tls", _("TLS, usually port 465")),
                ("none", _("None, only for a mail server of your own")),
            ),
        ),
        Option("mail_port", _("Port"), default="587", group="mail_server"),
        Option(
            "mail_user",
            _("Username"),
            _("Often your whole email address. Leave it empty if the server doesn't ask."),
            group="mail_server",
        ),
        Option(
            "mail_password",
            _("Password"),
            _("If that account has two-step sign-in, your provider probably wants an app password."),
            kind="secret",
            group="mail_server",
        ),
    )
}


def saved() -> dict[str, str]:
    from .models import Setting

    return dict(Setting.objects.values_list("key", "value"))


@kept.until_changed(most=1)
def _values() -> dict[str, str]:
    found = saved()
    return {key: option.pinned or found.get(key, option.default) for key, option in OPTIONS.items()}


def values() -> dict[str, str]:
    return dict(_values())


def get(key: str) -> str:
    return _values()[key]


def enabled(key: str) -> bool:
    return on(get(key))


def days(key: str, usual: int) -> timedelta | None:
    """A setting that is a number of days, with *usual* for one that can't be read. None is never."""
    text = get(key)
    number = int(text) if text.isdecimal() and len(text) < 9 else usual
    return timedelta(days=min(number, 3650)) if number else None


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
