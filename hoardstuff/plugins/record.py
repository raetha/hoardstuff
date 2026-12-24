from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum


class Status(StrEnum):
    """How far someone is with a book."""

    WANTED = "wanted"
    READING = "reading"
    READ = "read"
    STOPPED = "stopped"


@dataclass
class Read:
    started: date | None = None
    finished: date | None = None


@dataclass
class Season:
    """What someone watched of one season."""

    episodes: int = 0  # how many it has
    seen: int = 0  # how many of those they watched
    last: date | None = None  # when they watched the last of them


@dataclass
class Record:
    """One thing in a file. data uses the field keys of the built-in type it is for."""

    title: str
    line: int = 0  # where it is in the file, for telling people about it
    maker: str = ""
    year: int | None = None
    identifier: str = ""
    amazon: str = ""  # its number at Amazon, or its page there
    series: str = ""
    series_number: str = ""
    data: dict = field(default_factory=dict)

    # Which collections it is for, as in Plugin.kinds, when a file has more than one kind of thing in it.
    kind: str = ""
    key: str = ""  # its number in this file, when others say that they are in it
    box: str = ""  # the key of the box set it is in

    # The list it was on over there, such as a shelf or folder. People pick which lists to bring in.
    group: str = ""
    folder: str = ""  # the same as a key of Plugin.folders, for a service that has those
    owned: bool | None = None  # None when the tracker doesn't say
    copies: int = 1
    condition: str = ""  # a value of Item.Condition
    signed: bool = False
    signed_by: str = ""
    location: str = ""
    acquired_on: date | None = None
    store: str = ""
    price: Decimal | None = None  # for all copies
    value: Decimal | None = None  # what it is worth now, for all copies
    valued_on: date | None = None
    currency: str = ""
    notes: str = ""
    tags: list[str] = field(default_factory=list)

    # Only for a thing they had once: a value of Item.Gone, when that was, who has it and what they got for it.
    gone: str = ""
    gone_on: date | None = None
    gone_to: str = ""
    gone_for: Decimal | None = None

    # What one person made of it, not facts about the thing.
    status: Status | None = None
    reads: list[Read] = field(default_factory=list)
    read_count: int = 0
    pages_read: int | None = None  # how far they are now
    seconds_heard: int | None = None  # the same, for an audiobook
    rating: Decimal | None = None  # out of 5
    review: str = ""

    # For a series on disc or in an account. Which of its seasons someone has is in data["seasons"], as in "1" and "2".
    # In an account there is one record for the whole series, and Plugin.watched tells how far they are.
    show: bool = False
    version: str = ""  # differs once they watched more of it, and is empty when they watched nothing
    season_ratings: dict[int, Decimal] = field(default_factory=dict)

    cover: bytes = field(default=b"", repr=False)  # a picture that was in the file

    spine: bytes = field(default=b"", repr=False)  # the same, of its spine

    ids: dict[str, str] = field(default_factory=dict)  # its numbers at others, such as {"tmdb": "603"}
    source_id: str = ""  # its number at the tracker, for recognising it the next time


@dataclass
class Result:
    source: str  # the key of the plugin that read it, or spreadsheet
    records: list[Record] = field(default_factory=list)
    skipped: list[int] = field(default_factory=list)  # lines without a title
    columns: dict[str, str] = field(default_factory=dict)  # what a spreadsheet's columns were taken for
    unused: list[str] = field(default_factory=list)  # its columns that mean nothing to us

    @property
    def groups(self) -> dict[str, int]:
        """How many things are on each list, biggest first."""
        return dict(Counter(record.group for record in self.records).most_common())
