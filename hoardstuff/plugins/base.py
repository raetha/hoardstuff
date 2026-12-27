import hashlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from django.core.cache import cache
from django.utils.translation import gettext as _

from hoardstuff import card_games, connections
from hoardstuff.lookup.candidate import Candidate
from hoardstuff.lookup.printed import Listed
from hoardstuff.lookup.series import WholeSeries
from hoardstuff.lookup.spine import Spine
from hoardstuff.lookup.words import Words

from .files import File
from .looking import LookupKey, Thing, Worth, at_tcgplayer
from .record import Record, Result, Season
from .signin import DeviceSignIn, SecretSignIn
from .web import SignInNeeded

API = 1  # raised when a plugin written for the one before would stop working


@dataclass
class Account:
    """Someone's account at a service."""

    secret: str = field(repr=False)  # an access token, or the key someone entered
    state: dict = field(default_factory=dict)  # for the plugin to remember things in, as JSON


class Plugin:
    """One outside service. Fill in what it can do: HoardStuff offers people only that.

    A plugin has no state of its own, and never touches the database."""

    api = API
    key = ""  # names it in the database, so it can never change
    name = ""
    about = ""  # one line for the person choosing it
    kinds: tuple[str, ...] = ()  # which collections it is for: see the marketplace's docs/services.md
    # Its icon, if it lets others show that: the d of an SVG path, 24 by 24, drawn in black on white. Or several of
    # those, each with its colour. Without one, the first letter of its name shows.
    icon: str | tuple[tuple[str, str], ...] = ""

    # ---- a file someone took out of the service

    file_help = ""  # where to find that file
    file_link = ""  # the page to get it from, when that is the same for everyone

    def recognises(self, file: File) -> bool:
        return False

    def read_file(self, file: File) -> Result:
        raise NotImplementedError

    # ---- an account to stay in step with

    # How people sign in: with a code at the service. Ask for a key only when the service has no such thing,
    # and for the password they use there only when that is the one way to get a key: see log_in.
    signin: DeviceSignIn | SecretSignIn | None = None
    key_help = ""  # what key to enter
    key_link = ""  # the page that says how to get it
    # For a key that takes a moment to make: the page at the service, and what to do there, in a sentence.
    key_page = ""
    key_steps = ""
    # The plugin whose key, once whoever runs the server entered it, does for everyone who links their account. Until
    # then people hear that they can ask for that, before they are shown how to get a key of their own.
    server_key = ""
    own_key = ""  # why someone may still want their own, or nothing when there is no reason to

    @property
    def has_server_key(self) -> bool:
        return bool(self.server_key) and connections.server_has(self.server_key)

    def usable_key(self, entered: str) -> str:
        """The key someone entered, or else the server's. Keep only what they entered, so that a new key for the
        server counts for everyone."""
        key = (entered or (self.server_login(self.server_key)[1] if self.server_key else "")).replace(" ", "")
        if not key:
            raise SignInNeeded(
                _("This server no longer has a key for %(name)s. Link your account again.") % {"name": self.name}
            )
        return key

    def log_in(self, key: str, username: str, password: str) -> str:
        """For a service that only gives a token to who fills in their password in the app itself. Returns what lets us
        in from then on, for Account.secret. The password is never kept, so it can't be in there. The key is empty
        when the server's is to be used: see usable_key."""
        raise NotImplementedError

    # What people read before they link their account: what HoardStuff sees there, and what it changes there when they
    # choose both ways. Leave out the second when there is no push.
    reads = ""
    changes = ""

    def check(self, account: Account) -> str:
        """The account's name over there. Raises SignInNeeded when the secret is wrong."""
        raise NotImplementedError

    def pull(self, account: Account) -> Iterable[Record]:
        """Everything on the person's lists. source_id has to stay the same from one time to the next."""
        raise NotImplementedError

    def push(self, account: Account, record: Record) -> str:
        """Makes the service agree with a record, and returns its source_id there.

        One without a source_id isn't there yet. An empty one is returned when the service doesn't know it."""
        raise NotImplementedError

    def watched(self, account: Account, show: Record) -> dict[int, Season]:
        """How much someone watched of each season of a series, by its number. *show* is a record of its own, with
        show=True. This is only asked about series that someone has here, and again once its version differs."""
        raise NotImplementedError

    def folders(self, account: Account) -> dict[str, str]:
        """Where the person keeps their things over there, as {number: name}. People can then sync each folder with
        a collection of its own. Give each record the number of its folder. What push gets has the folder that its
        collection syncs with, or none when that syncs with everything."""
        raise NotImplementedError

    # The key of the plugin that looks things up by the same numbers, for filling in what comes from an account.
    details_from = ""

    # What push sends: "progress" is how far someone is, with dates and rating. "owned" is only that they have
    # the thing, for a service that also tracks what people don't have. Then nobody can add all of its lists here.
    # "both" is for a service that keeps a collection and what someone made of the things in it.
    sends = "progress"
    knows_owned = True  # whether it can say that someone has a thing
    whole_stars = False  # whether it rounds ratings to whole stars
    says_all = True  # whether nothing said there means nothing, and not that it has no room for it
    every_read = True  # whether it gives every time someone read or watched it, or only the last

    def copy_of(self, record: Record) -> str:
        """For sends = "owned": what push says about someone's copy. When it changes, push gets the thing again."""
        return ""

    def room(self, record: Record) -> str:
        """Which limit a thing counts for, when the service has several. After Full, only things for others are sent."""
        return ""

    # ---- looking things up. What someone gets to see is a Candidate. Raise SourceError when it can't answer.

    rank = 50  # those for the same kind are asked from low to high, until one answers. Ours are at 10, 20 and 90
    # The one game it knows, for a source of cards, by the first name in its package. All of those are
    # asked, and not only the first that answers.
    only = ""
    site = ""  # its front page. The pages of HoardStuff thank a source of cards with a link to that
    lookup_key: LookupKey | None = None  # when the service wants one
    # Whether people are offered to search here too, when another source answered. For one that knows other things.
    offered = False
    credit = ""  # words that its terms want beside what it gave, in place of "From Shelfie"

    def by_identifier(self, code: str, kind: str) -> list[Candidate]:
        """What has this barcode or ISBN, with exact=True."""
        raise NotImplementedError

    def in_shops(self, barcode: str) -> list[Candidate]:
        """What shops call the thing with this barcode. That name is then looked for."""
        raise NotImplementedError

    def search(self, words: Words, kind: str, page: int = 1) -> list[Candidate]:
        """PAGE results at a time."""
        raise NotImplementedError

    def by_id(self, source_id: str, kind: str) -> Candidate | None:
        """What it says now about something it found before. With this, details stay fresh."""
        raise NotImplementedError

    def by_ids(self, source_ids: list[str], kind: str) -> list[Candidate]:
        """Several of those at once, without what it no longer has. For a service that takes them together."""
        return [found for source_id in source_ids if (found := self.by_id(source_id, kind))]

    together = 0  # how many of those one request can be about, when that is more than one

    @property
    def game(self) -> card_games.CardGame:
        """What HoardStuff knows of the one game in only."""
        return card_games.of(self.only)

    def look_alikes(self, found: Candidate) -> list[list[Candidate]]:
        """For a card that was found by its picture: every printing that nobody can tell from it for sure by a photo,
        itself too. Those in one list look the same, and those in another a little different, such as with a border of
        another colour. Nothing when its set is printed on it."""
        raise NotImplementedError

    def set_of(self, found: Candidate) -> str:
        """The short code of the set that a card is from, as the game's look_alikes and early sets name it."""
        return ""

    def scan_of(self, source_id: str, side: int, picture: str) -> str:
        """Where a small picture of a card is, for the phone to lay beside what it sees. Side 1 is the back of a card
        with two, and *picture* is what scripts/card_pictures.py noted for it. Empty when no page may read it."""
        return ""

    pictures_a_second = 5  # how many it lets one ask for

    def every_card(self, ask: Callable) -> Iterable[Listed]:
        """Each picture of each card there is, for the list that HoardStuff recognizes cards by. Only
        scripts/card_pictures.py asks for it. *ask* gets an address and gives the answer of requests, tried again when
        the service is busy. With stream=True its raw can be read bit by bit."""
        raise NotImplementedError

    def enrich(self, found: Candidate) -> Candidate:
        """Adds what the service only gives for one thing at a time, once someone picked it."""
        return found

    def has_editions(self, found: Candidate) -> bool:
        """Whether this is a work, of which someone still has to pick the edition they have."""
        return False

    def editions(self, work: Candidate) -> tuple[list[Candidate], int]:
        """The editions of a work, and how many there are in all."""
        raise NotImplementedError

    series_kinds: tuple[str, ...] = ()  # which collections it can list series for, when that isn't the same as kinds

    def whole_series(self, name: str, things: list[Candidate], kind: str) -> WholeSeries | None:
        """Everything in the series of this name, also what nobody here has. *things* are a few that someone has."""
        raise NotImplementedError

    def everything_of(self, maker: str, things: list[Candidate], kind: str) -> WholeSeries | None:
        """Everything of one maker: the albums of an artist, or the sets of a LEGO theme."""
        raise NotImplementedError

    def additions(self, thing: Candidate, kind: str) -> WholeSeries | None:
        """The expansions or add-ons that were made for a game, also what nobody here has. *thing* may come from
        another source: then find it by its title, and only when that is sure. For the other way round, fill in
        `extends` of what search and by_id give."""
        raise NotImplementedError

    def seasons(self, show: Candidate) -> dict[int, int | None]:
        """The seasons of a series that came out, each with its year. For a candidate with show=True.

        Once someone picked one of them, its number stands after an @ in the source_id that enrich and by_id get."""
        raise NotImplementedError

    def spine(self, source_id: str) -> Spine | None:
        """Where it has a picture of this thing's spine, or of the side of its box. Asked after the thing was added,
        and again now and then while there is none."""
        raise NotImplementedError

    # ---- what things are worth

    def worth(self, thing: Thing, currency: str) -> Worth | None:
        """What one copy like this sells for, or None when it can't tell. *currency* is the one it is shown in: give
        the price in that when there is a choice. Any other is converted."""
        raise NotImplementedError

    def worths(self, things: list[Thing], currency: str) -> list[Worth | None]:
        """The same for several things, in their order. For a service that takes them together."""
        return [self.worth(thing, currency) for thing in things]

    def price_page(self, thing: Thing, currency: str) -> str:
        """The address of a page with today's price, for people to open themselves. It is worked out without asking
        the service, so it needs no key. The url of a Worth goes before it. For cards it is a search at TCGplayer, when
        the game's file has what that calls the game."""
        return at_tcgplayer(self.game.tcgplayer, thing.title, thing.series) if self.game.tcgplayer else ""

    prices_together = 0  # how many things one request for prices can be about, when that is more than one
    price_days = 7  # how old a price may get. Not less than it takes the service to have new ones
    prices_own = False  # whether it only knows what things are worth that were looked up with it

    # What one package holds, such as looking things up and keeping an account in step. It only gets to the keys of
    # those. None for what isn't a package, and can do anything.
    family: frozenset[str] | None = None

    @classmethod
    def _its_own(cls, key: str) -> str:
        if cls.family is not None and key not in cls.family:
            raise PermissionError(f"{cls.key} asks for the key of {key}, which isn't in the same package")
        return key

    @classmethod
    def remember(cls, name: str, value: str, seconds: int) -> None:
        """Keeps something for a while, such as a token that a key was traded for. Whoever has the *name* gets it back,
        so put the key itself in the name of what it gave."""
        cache.set(cls._called(name), value, seconds)

    @classmethod
    def recall(cls, name: str) -> str | None:
        return cache.get(cls._called(name))

    @classmethod
    def _called(cls, name: str) -> str:
        return f"kept:{cls.key}:{hashlib.sha256(name.encode()).hexdigest()}"

    @classmethod
    def lookup_login(cls) -> tuple[str, str]:
        """The client id and the key to use for whoever is asking. Either can be empty."""
        return connections.login(cls.key)

    @classmethod
    def linked_secret(cls, key: str) -> str:
        """What lets whoever is asking into the account they linked with another plugin, or nothing."""
        return connections.linked(cls._its_own(key))

    @classmethod
    def server_login(cls, key: str) -> tuple[str, str]:
        """The client id and secret that this server's owner entered for a plugin, whoever is asking."""
        return connections.of_server(cls._its_own(key))

    @classmethod
    def ready(cls) -> bool:
        """Whether it can be asked for whoever is asking."""
        if not cls.lookup_key or not cls.lookup_key.needed:
            return True
        client, key = cls.lookup_login()
        return bool(key and (client or not cls.lookup_key.has_id))

    # ---- what it can do

    def _fills_in(self, *names: str) -> bool:
        return all(getattr(type(self), name) is not getattr(Plugin, name) for name in names)

    @property
    def reads_files(self) -> bool:
        return self._fills_in("recognises", "read_file")

    @property
    def pulls(self) -> bool:
        return self._fills_in("check", "pull")

    @property
    def logs_in(self) -> bool:
        return self._fills_in("log_in")

    def can(self, name: str) -> bool:
        """Whether it fills in this one way of looking things up."""
        return self._fills_in(name)

    @property
    def pushes(self) -> bool:
        return self.pulls and self._fills_in("push")


def read_rows(source: str, file: File, record_of: Callable[[dict, int], Record]) -> Result:
    """A table with one thing in each row."""
    result = Result(source)
    for line, row in file.table.rows:
        record = record_of(row, line)
        if record.title:
            result.records.append(record)
        else:
            result.skipped.append(line)
    return result
