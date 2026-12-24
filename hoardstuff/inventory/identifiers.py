"""Barcodes and ISBNs: telling them from titles, and one way of writing each."""

import re


def _check_digit_ok(digits: str) -> bool:
    """The check digit EAN-8, UPC-A and EAN-13 (so ISBN-13) share."""
    total = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(reversed(digits[:-1]), start=1))
    # Counting from the right, the digit next to the check digit weighs 3.
    return (10 - total % 10) % 10 == int(digits[-1])


def _isbn10_to_13(isbn: str) -> str | None:
    values = [10 if c == "X" else int(c) for c in isbn]
    if sum(v * (10 - i) for i, v in enumerate(values)) % 11:
        return None
    body = "978" + isbn[:9]
    total = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(body))
    return body + str((10 - total % 10) % 10)


def parse(value: str) -> str | None:
    """The identifier in *value*, or None when it isn't a valid barcode or ISBN.

    ISBN-10 becomes ISBN-13, and a UPC written as an EAN-13 loses its leading zero, so the same
    thing scanned two ways is still found. The small barcode of two or five digits beside a comic's says
    which issue it is, so it is kept. Beside an ISBN it is only a price."""
    compact = re.sub(r"[\s-]", "", value).upper()
    if found := re.fullmatch(r"(\d{12,13}?)(\d{5}|\d{2})", compact):
        if (main := parse(found[1])) and len(found[1]) in (12, 13):
            return main if is_isbn(main) else main + found[2]
    if re.fullmatch(r"\d{9}[\dX]", compact):
        return _isbn10_to_13(compact)
    if re.fullmatch(r"\d{8}|\d{12}|\d{13}", compact) and _check_digit_ok(compact):
        return compact[1:] if len(compact) == 13 and compact[0] == "0" else compact
    return None


def tidy(value: str) -> str:
    """What to store: the parsed identifier, or whatever was typed (a set or catalogue number)."""
    return parse(value) or value.strip()


def is_isbn(identifier: str) -> bool:
    return len(identifier) == 13 and identifier.startswith(("978", "979"))


def isbn10(identifier: str) -> str:
    """The older, shorter form of an ISBN. Those that start with 979 have none."""
    if not (is_isbn(identifier) and identifier.isdecimal() and identifier.startswith("978")):
        return ""
    body = identifier[3:12]
    check = -sum(int(digit) * (10 - i) for i, digit in enumerate(body)) % 11
    return body + ("X" if check == 10 else str(check))
