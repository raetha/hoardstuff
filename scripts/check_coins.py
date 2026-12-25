#!/usr/bin/env python3
"""Whether this year's coins still have to be looked up for the coin books: python3 scripts/check_coins.py

Says what to do and ends with 1 when it is time, which is from March on: by then the first coins of a year are out.
.github/workflows/coins.yml turns that into an issue. Nothing here can tell by itself which coins a mint makes."""

# ruff: noqa: E501  (the text of an issue, where a line break shows)

import re
import sys
from datetime import date
from pathlib import Path

BOOKS = Path(__file__).resolve().parent.parent / "hoardstuff/inventory/printed_books.py"
FIRST_MONTH = 3
WHAT = """The coin books that come with HoardStuff were last checked for the coins of {checked}. Look up {years}:

1. **Coins that go on by themselves** (lines with `today`): were they made, at the same mints and with the same design? If not, end the line at the last year that was.
2. **New designs**: quarters, half dollars, dimes and dollars that changed. Add lines, or a book when a new series starts.
3. **Coins that ended or came back**, such as the cent (made for circulation until 2025) and the Roosevelt dime (another design in 2026).
4. **Countries that joined the euro.**
5. **Rarities** that collectors have found since.

Take only facts, from two sources that agree, such as the US Mint's own news and a table of how many were made. Then set `CHECKED` in `hoardstuff/inventory/printed_books.py` to {last}. Never change a line of coins that are there already. The steps are in `docs/development.md`, "Coins of a new year"."""


def due(today: date, checked: int) -> str:
    """What to look up, or nothing."""
    last = today.year if today.month >= FIRST_MONTH else today.year - 1
    if checked >= last:
        return ""
    years = " and ".join(map(str, range(checked + 1, last + 1)))
    return WHAT.format(checked=checked, years=years, last=last)


def main() -> int:
    checked = int(re.search(r"^CHECKED = (\d{4})", BOOKS.read_text(encoding="utf-8"), re.MULTILINE)[1])
    print(due(date.today(), checked) or f"The coin books are checked up to {checked}.")
    return bool(due(date.today(), checked))


if __name__ == "__main__":
    sys.exit(main())
