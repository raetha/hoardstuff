"""What the book trackers have in common."""

from .record import Status

BOOK_FORMATS = [  # the first that is found in what a tracker says
    ("Audiobook", ("audi", "cassette", "mp3")),
    ("Ebook", ("kindle", "ebook", "e-book", "nook", "digital", "epub")),
    ("Hardcover", ("hard", "library binding", "leather")),
    ("Paperback", ("paper", "softcover", "mass market")),
]


def book_format(value: str) -> str:
    value = value.lower()
    return next((name for name, words in BOOK_FORMATS if any(word in value for word in words)), "")


BOOK_STATUSES = {  # what most trackers call them
    "to-read": Status.WANTED,
    "currently-reading": Status.READING,
    "read": Status.READ,
    "did-not-finish": Status.STOPPED,
}
