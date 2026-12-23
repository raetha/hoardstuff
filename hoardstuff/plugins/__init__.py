"""Outside services as plugins. docs/plugins.md is the guide for writing one.

A plugin imports everything it needs from here, and nothing else of HoardStuff. What is listed here can't
change without raising API."""

from hoardstuff.inventory.identifiers import is_isbn
from hoardstuff.inventory.identifiers import parse as identifier
from hoardstuff.lookup.candidate import Candidate
from hoardstuff.lookup.http import SourceError, ask_once, fetch
from hoardstuff.lookup.platforms import ours as platform_name
from hoardstuff.lookup.series import Member, WholeSeries, plain_name
from hoardstuff.lookup.words import Words
from hoardstuff.lookup.words import plain as terms

from .base import API, Account, Plugin, read_rows
from .books import BOOK_STATUSES, book_format, language
from .files import BadFile, File, amount, day, filled, listed, plain, rating, whole, year
from .looking import PAGE, LookupKey, Thing, Worth, joined, on_platform, on_platforms, read_json, several
from .record import Read, Record, Result, Status
from .signin import DeviceSignIn
from .web import Busy, ServiceError, SignInNeeded, ask

__all__ = [
    "API", "Account", "BOOK_STATUSES", "BadFile", "Busy", "Candidate", "DeviceSignIn", "File", "LookupKey",
    "Member", "PAGE", "Plugin", "Read", "Record", "Result", "ServiceError", "SignInNeeded", "SourceError", "Status",
    "Thing", "WholeSeries", "Words", "Worth", "amount", "ask", "ask_once", "book_format", "day", "fetch", "filled",
    "identifier", "is_isbn", "joined", "language", "listed", "on_platform", "on_platforms", "plain", "plain_name",
    "platform_name", "rating", "read_json",
    "read_rows", "several", "terms", "whole", "year",
]  # fmt: skip
