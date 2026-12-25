"""What the services for comics have in common."""

import re

from hoardstuff.lookup.comics import read, series

from .record import Record

# not shown from here
COMIC_FORMATS = [  # the first that is found in what a service says
    ("Digital", ("digital", "ebook", "cbz", "cbr", "pdf", "web")),
    ("Hardcover", ("hard", "omnibus", "absolute", "hc")),
    ("Paperback", ("trade", "tpb", "paperback", "softcover", "graphic novel", "digest", "gn")),
    (
        "Single issue",
        ("issue", "comic", "floppy", "one-shot", "one shot", "annual", "limited", "ongoing", "print"),
    ),
]
# shown again
# What a shop's title ends in: "(English Edition)", or the series again, which can have a year in it.
ENDING = re.compile(r"\s*\((?:[^()]|\([^()]*\))*\)$")
# "Batman (2016-) #50", "Saga Vol. 1", "Hawkeye Vol. 1: My Life as a Weapon"
NUMBERED = re.compile(r"(?:#|\bvol(?:ume)?\b\.?)\s*\d", re.IGNORECASE)
NAME = re.compile(r"\bvol(?:ume)?\b\.?\s*\d+\s*:\s*(.+)$", re.IGNORECASE)


def comic_format(value: str) -> str:
    value = value.lower()
    return next((name for name, words in COMIC_FORMATS if any(re.search(rf"\b{word}", value) for word in words)), "")


def comic_title(series: str, number: str, form: str = "", name: str = "") -> str:
    """What to call one: "Batman #12", or "Saga Vol. 2" for a book that collects several."""
    if form in ("Paperback", "Hardcover"):
        title = f"{series} Vol. {number}" if number else series
        return f"{title}: {name}" if name and name.casefold() != series.casefold() else title
    return f"{series} #{number}" if number else series


def number_comic(record: Record) -> None:
    """Takes the series and number out of a title, for a list that has them nowhere else."""
    title = record.title[:500]
    while (shorter := ENDING.sub("", title)) != title and NUMBERED.search(shorter):
        title = shorter
    if not NUMBERED.search(title):
        return
    meant = read(title)[0]
    if not meant.number:
        return
    book = "#" not in title
    name = NAME.search(title)
    record.title = comic_title(meant.name, meant.number, "Paperback" if book else "", name[1] if name else "")
    record.series, record.series_number = series(meant.name, meant.began), meant.number
