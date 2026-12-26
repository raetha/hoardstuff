"""Outside services as plugins. docs/plugins.md is the guide for writing one.

A plugin imports everything it needs from here, and nothing else of HoardStuff. What is listed here can't
change without raising API."""

from hoardstuff.inventory.identifiers import is_isbn
from hoardstuff.inventory.identifiers import parse as identifier
from hoardstuff.inventory.seasons import from_shop as seasons_in
from hoardstuff.lookup.candidate import Candidate
from hoardstuff.lookup.comics import read as comics_in
from hoardstuff.lookup.comics import series as series_name
from hoardstuff.lookup.http import SourceError, ask_once, fetch
from hoardstuff.lookup.pictures import Listed, Printed
from hoardstuff.lookup.platforms import ours as platform_name
from hoardstuff.lookup.series import Member, WholeSeries, plain_name
from hoardstuff.lookup.spine import Spine
from hoardstuff.lookup.words import Words
from hoardstuff.lookup.words import plain as terms

from .base import API, Account, Plugin, read_rows
from .books import BOOK_STATUSES, book_format, language
from .comics import comic_format, comic_title, number_comic
from .files import BadFile, File, amount, day, day_form, filled, listed, plain, rating, whole, year
from .looking import (
    PAGE,
    LookupKey,
    Thing,
    Worth,
    as_priced,
    at_tcgplayer,
    beyond,
    card_words,
    joined,
    on_platform,
    on_platforms,
    read_json,
    several,
)  # fmt: skip
from .record import Read, Record, Result, Season, Status
from .signin import DeviceSignIn, SecretSignIn, signed
from .web import Busy, Full, ServiceError, SignInNeeded, ask

__all__ = [
    "API", "Account", "BOOK_STATUSES", "BadFile", "Busy", "Candidate", "DeviceSignIn", "File", "Full", "Listed",
    "LookupKey", "Member", "PAGE", "Plugin", "Printed", "Read", "Record", "Result", "Season", "SecretSignIn",
    "ServiceError", "SignInNeeded", "SourceError", "Spine", "Status", "Thing", "WholeSeries", "Words", "Worth",
    "amount", "as_priced", "ask", "ask_once", "at_tcgplayer", "beyond", "book_format", "card_words", "comic_format",
    "comic_title", "comics_in", "day", "day_form", "fetch", "filled", "identifier", "is_isbn", "joined", "language",
    "listed", "number_comic", "on_platform", "on_platforms", "plain", "plain_name", "platform_name", "rating",
    "read_json", "read_rows", "seasons_in", "series_name", "several", "signed", "terms", "whole", "year",
]  # fmt: skip
