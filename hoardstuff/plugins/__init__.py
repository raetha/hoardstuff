"""Outside services as plugins. docs/plugins.md is the guide for writing one.

A plugin imports everything it needs from here, and nothing else of HoardStuff. What is listed here can't
change without raising API."""

from hoardstuff.inventory.identifiers import parse as identifier

from .base import API, Account, Plugin, read_rows
from .books import BOOK_STATUSES, book_format
from .files import BadFile, File, amount, day, filled, listed, plain, rating, whole, year
from .record import Read, Record, Result, Status
from .signin import DeviceSignIn
from .web import Busy, ServiceError, SignInNeeded, ask

__all__ = [
    "API", "Account", "BOOK_STATUSES", "BadFile", "Busy", "DeviceSignIn", "File", "Plugin", "Read", "Record",
    "Result", "ServiceError", "SignInNeeded", "Status", "amount", "ask", "book_format", "day", "filled", "identifier",
    "listed", "plain", "rating", "read_rows", "whole", "year",
]  # fmt: skip
