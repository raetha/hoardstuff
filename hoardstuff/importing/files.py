"""Opening files people upload, and reading the values in them."""

import csv
import html
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

LONGEST_VALUE = 2_000_000  # Python's own limit of 131,072 is shorter than some book reviews
TAGS = re.compile(r"</?(?:a|b|blockquote|div|em|i|li|ol|p|s|span|strong|u|ul)(?:\s[^<>]*)?>", re.IGNORECASE)


class BadFile(Exception):
    """The message is shown to the person."""


@dataclass
class Table:
    headings: list[str]
    rows: list[tuple[int, dict[str, str]]]  # each with its line in the file


def decode(content: bytes) -> str:
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ["utf-16"]
    else:
        encodings = ["utf-8-sig", "cp1252"]
    for encoding in encodings:
        try:
            text = content.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\0" not in text:
            return text
    raise BadFile("This isn't a text file. Export your list as CSV, or as XML from DVD Profiler.")


def open_table(content: bytes) -> Table:
    text = decode(content)
    first = text.lstrip().partition("\n")[0]
    delimiter = max(",;\t", key=first.count)
    csv.field_size_limit(LONGEST_VALUE)
    lines = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    headings, rows = None, []
    try:
        for values in lines:
            values = [clean(value) for value in values]
            if not any(values):
                continue
            if headings is None:
                headings = values
            else:
                rows.append((lines.line_num, {h: v for h, v in zip(headings, values, strict=False) if h}))
    except csv.Error as exc:
        raise BadFile(f"The file can't be read past line {lines.line_num}.") from exc
    if not rows:
        raise BadFile("There is nothing in this file below its headings.")
    return Table([h for h in headings if h], rows)


def clean(value: str) -> str:
    """Without the ="..." some trackers put around numbers to stop Excel from changing them."""
    value = value.strip()
    wrapped = re.fullmatch(r'="?(.*?)"?', value, re.DOTALL) if value.startswith('="') else None
    return wrapped[1].strip() if wrapped else value


def plain(value: str) -> str:
    """Text without the HTML some trackers keep in reviews. A lone < is left alone."""
    value = re.sub(r"<br\s*/?>|</p>", "\n", value, flags=re.IGNORECASE)
    value = TAGS.sub("", value)
    return re.sub(r"\n{3,}", "\n\n", html.unescape(value)).strip()


def whole(value: str) -> int | None:
    match = re.match(r"\d+", value.replace(",", ""))
    return int(match[0]) if match else None


def year(value: str) -> int | None:
    match = re.search(r"\b(1\d{3}|20\d{2})\b", value)
    return int(match[1]) if match else None


def amount(value: str) -> Decimal | None:
    """The number in a price, whichever way its decimals are written."""
    match = re.search(r"\d[\d.,\s']*", value)
    if not match:
        return None
    digits = re.sub(r"[\s']", "", match[0]).rstrip(".,")
    decimals = re.search(r"[.,](\d{1,2})$", digits)
    number = re.sub(r"[.,]", "", digits[: decimals.start()] if decimals else digits)
    try:
        return Decimal(f"{number or 0}.{decimals[1] if decimals else 0}").quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def rating(value: str, out_of: int = 5) -> Decimal | None:
    """A rating out of 5. Trackers write 0 for none."""
    try:
        number = Decimal(value) * 5 / out_of
    except InvalidOperation:
        return None
    return number.quantize(Decimal("0.01")) if number.is_finite() and 0 < number <= 5 else None


def day(value: str, form: str | None = None) -> date | None:
    """A date written year first, or as *form* says. Any time after it is ignored."""
    match = re.match(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)", value)
    try:
        if match:
            return date(*map(int, match.groups()))
        return datetime.strptime(re.sub("[-.]", "/", value.partition(" ")[0]), form).date() if form else None
    except ValueError:
        return None


def day_form(values: list[str]) -> str | None:
    """Which way round a column writes its days and months, when its values can only mean one."""
    values = [value for value in values if value and not day(value)]
    fits = [form for form in ("%m/%d/%Y", "%d/%m/%Y") if values and all(day(value, form) for value in values)]
    return fits[0] if len(fits) == 1 else None
