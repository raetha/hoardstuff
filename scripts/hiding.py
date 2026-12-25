"""Keeps keys out of what a script prints."""

import os
import sys
from urllib.parse import quote, quote_plus

SECRET = ("_KEY", "_TOKEN", "_SECRET", "_ID")


class Hiding:
    """Passes on what is written, without the keys. GitHub hides its secrets in a log too, but not one that was
    written another way, as in an address, and everyone can read the logs of a public repository."""

    def __init__(self, out, keys):
        self.out = out
        forms = {form for key in keys if key for form in (key, quote(key, safe=""), quote_plus(key), repr(key)[1:-1])}
        self.forms = sorted(forms, key=len, reverse=True)

    def write(self, text: str) -> int:
        for form in self.forms:
            text = text.replace(form, "***")
        return self.out.write(text)

    def __getattr__(self, name):
        return getattr(self.out, name)


def hide_keys() -> None:
    """From here on, no key from the environment is printed or logged."""
    keys = [
        value.strip() for name, value in os.environ.items() if name.startswith("HOARDSTUFF_") and name.endswith(SECRET)
    ]
    sys.stdout, sys.stderr = Hiding(sys.stdout, keys), Hiding(sys.stderr, keys)
