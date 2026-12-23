"""What the services for comics have in common."""

import re

COMIC_FORMATS = [  # the first that is found in what a service says
    ("Digital", ("digital", "ebook", "cbz", "cbr", "pdf", "web")),
    ("Hardcover", ("hard", "omnibus", "absolute", "hc")),
    ("Paperback", ("trade", "tpb", "paperback", "softcover", "graphic novel", "digest", "gn")),
    ("Single issue", ("issue", "comic", "floppy", "one-shot", "one shot", "annual", "limited", "ongoing", "print")),
]


def comic_format(value: str) -> str:
    value = value.lower()
    return next((name for name, words in COMIC_FORMATS if any(re.search(rf"\b{word}", value) for word in words)), "")


def comic_title(series: str, number: str, form: str = "", name: str = "") -> str:
    """What to call one: "Batman #12", or "Saga Vol. 2" for a book that collects several."""
    if form in ("Paperback", "Hardcover"):
        title = f"{series} Vol. {number}" if number else series
        return f"{title}: {name}" if name and name.casefold() != series.casefold() else title
    return f"{series} #{number}" if number else series
