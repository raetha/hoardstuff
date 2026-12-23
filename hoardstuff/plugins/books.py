"""What the book trackers have in common."""

from .record import Status

BOOK_FORMATS = [  # the first that is found in what a tracker says
    ("Audiobook", ("audi", "cassette", "mp3")),
    ("Ebook", ("kindle", "ebook", "e-book", "nook", "digital", "electronic", "epub")),
    ("Hardcover", ("hard", "cloth", "library binding", "leather")),
    ("Paperback", ("paper", "softcover", "soft cover", "pocket", "mass market")),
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


# What sources call languages: ISO 639-1, and the older codes libraries use.
LANGUAGES = {
    "en": "English", "eng": "English", "de": "German", "ger": "German", "fr": "French", "fre": "French",
    "es": "Spanish", "spa": "Spanish", "it": "Italian", "ita": "Italian", "nl": "Dutch", "dut": "Dutch",
    "pt": "Portuguese", "por": "Portuguese", "sv": "Swedish", "swe": "Swedish", "da": "Danish", "dan": "Danish",
    "no": "Norwegian", "nor": "Norwegian", "fi": "Finnish", "fin": "Finnish", "pl": "Polish", "pol": "Polish",
    "ru": "Russian", "rus": "Russian", "ja": "Japanese", "jpn": "Japanese", "zh": "Chinese", "chi": "Chinese",
    "ko": "Korean", "kor": "Korean", "la": "Latin", "lat": "Latin", "ara": "Arabic", "cze": "Czech",
    "gre": "Greek", "heb": "Hebrew", "hun": "Hungarian", "tur": "Turkish", "ukr": "Ukrainian",
}  # fmt: skip


def language(code: str) -> str:
    """Its name, or the code itself for one that isn't in the list."""
    return LANGUAGES.get(code, code)
