"""Everything a source lists in one series, and which of someone's things are in it."""

import re
import unicodedata
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date

# What publishers and shops put behind a title: "Small Gods: A Discworld Novel", "Alien - Director's Cut".
# Each of these is looked for in a time that only grows with the text. Two repeats that can take the same letters would
# make it grow much faster (docs/architecture.md, "What one person can use up").
TAIL_STARTS = re.compile(r"[:\-–]\s")
IN_TAIL = re.compile(r"\b(novel|edition|book|volume|vol|part|cut|version|remastered|hd|4k)\b", re.IGNORECASE)
SORT_OF_SERIES = re.compile(
    r" (book |film |novel |video game )?(series|collection|franchise|trilogy|saga|cycle|novels|books|films)$",
    re.IGNORECASE,
)
CLOSES = {"(": ")", "[": "]"}
LONGEST = 300  # letters of a title or name that are looked at, since a source can send any number
MOST = 2000  # things in one series that are kept. The largest theme of LEGO has about 1,500
RUN = 500  # numbers in a row that are worth counting, when no source lists them
# Kinds whose things are known by a number: a card's in its set, a comic's in its run, a LEGO set's own. Many of
# them share a title, such as the lands of a set of Magic cards, so there a title says little.
NUMBERED = ("cards", "comics", "lego")


def _letters(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.casefold())
    return "".join(letter for letter in text if letter.isalnum())


def plain_title(title: str) -> str:
    """Only its letters and digits, without an article in front."""
    return _letters(re.sub(r"^(the|an?)\s+(?=\S)", "", title.strip().casefold()))


def _without_brackets(text: str, *, years: bool = False) -> str:
    """Without what is in brackets, or with *years* all but a year in them. A bracket that never closes stays."""
    left, at = [], 0
    for opened in re.finditer(r"[(\[]", text):
        start, end = opened.start(), text.find(CLOSES[opened[0]], opened.end())
        if start < at or end < 0 or (years and (opened[0] == "[" or re.fullmatch(r"\d{4}", text[start + 1 : end]))):
            continue
        left.append(text[at:start])
        at = end + 1
    return " ".join([*left, text[at:]])


def _without_tail(text: str) -> str:
    """Without an end such as ": A Novel" or " - Special Edition"."""
    tail = TAIL_STARTS.search(text, max(text.rfind(":"), 0))
    return text[: tail.start()] if tail and IN_TAIL.search(text, tail.end()) else text


def plain_name(name: str) -> str:
    """A series' name without what only some sources add, so "The Dune saga" is "Dune".

    A year stays: "Ms. Marvel (2014)" and "Ms. Marvel (2016)" are two runs of a comic."""
    name = " ".join(name[:LONGEST].split())
    return plain_title(SORT_OF_SERIES.sub("", _without_brackets(name, years=True).rstrip()))


def _titles(title: str, series: str) -> list[str]:
    """What it may be called in a list, the surest first."""
    title = " ".join(title[:LONGEST].split())
    bare = _without_brackets(title).strip() or title
    found = [title, bare, _without_tail(bare)]
    before, colon, after = bare.partition(":")
    if colon and plain_name(before) == plain_name(series):
        found.append(after)
    return list(dict.fromkeys(key for text in found if (key := plain_title(text))))


def _makers(text: str) -> set[str]:
    return {key for name in re.split(r"[,;&]|\band\b", text) if (key := _letters(name))}


def _number(text: str) -> float | None:
    found = re.search(r"\d+(\.\d+)?", text or "")
    return float(found[0]) if found else None


def number_key(text: str) -> float | str:
    """What to compare numbers by. "Book 3" is 3, while a card's "TG12" or "LOB-005" is only the same as itself."""
    plain = re.fullmatch(
        r"(?:#|no\.?|nr\.?|book|part|vol(?:ume)?\.?)?\s*(\d+(?:\.\d+)?)", (text or "").strip(), re.IGNORECASE
    )
    return float(plain[1]) if plain else _letters(text or "")


def number_of(kind: str, text: str) -> float | str:
    """number_key for a kind in NUMBERED, however people write the number."""
    text = (text or "").strip()
    if kind == "lego":
        return text.casefold().removesuffix("-1")  # -1 is the set as it first came out, which few people write
    if kind == "cards":
        text = text.partition("/")[0]  # "4/102"
        text = re.sub(r"(?<=-)[A-Za-z]{2}(?=\d{3}$)", "", text)  # LOB-EN005 is LOB-005, in English
    return number_key(text)


def _in_order(number: str) -> tuple:
    """Puts 9 before 10, and what has letters in front, such as TG12, after all that only have a number."""
    found = re.match(r"(\D*)(\d*)(.*)", number or "", re.DOTALL)
    return bool(found[1]), found[1], int(found[2] or 0), found[3]


@dataclass
class Member:
    """One thing in a series, whether anyone has it or not."""

    title: str
    source_id: str = ""  # its number at the source, as in Candidate
    number: str = ""  # its place in the series
    maker: str = ""
    date: str = ""  # when it came out: a year, or a whole date such as 1995-12-15
    announced: bool = False  # it is known not to be out, though nobody says when it will be
    beside: bool = False  # it belongs to the series but isn't counted, such as a map or a companion
    cover_url: str = ""
    source_url: str = ""
    part: str = ""  # of a large series, such as a subtheme of LEGO

    @property
    def key(self) -> str:
        """What it is known by here."""
        return self.source_id or plain_title(self.title)

    @property
    def year(self) -> int | None:
        return int(self.date[:4]) if re.match(r"\d{4}", self.date) else None

    @property
    def place(self) -> float | None:
        return _number(self.number)

    @property
    def coming(self) -> bool:
        return self.announced or self.date > date.today().isoformat()[: len(self.date)]


@dataclass
class WholeSeries:
    """What a source says is in a series, or was made by one maker."""

    name: str
    members: list[Member] = field(default_factory=list)
    source_id: str = ""
    source_url: str = ""
    source: str = ""
    kind: str = ""  # of collection, which says how its things are told apart
    by: str = ""  # "maker" when it is everything of one maker, such as an artist or a theme

    def as_json(self) -> list[dict]:
        empty = asdict(Member(""))
        return [{k: v for k, v in asdict(m).items() if v != empty[k] or k == "title"} for m in self.members]

    def tidy(self) -> WholeSeries:
        """Each thing once and in order. Where most have a number, the ones without stand beside the series."""
        if self.by or self.kind in NUMBERED:
            every = {member.key: member for member in reversed(self.members) if member.title}
            self.members = sorted(
                every.values(),
                key=lambda m: (m.beside, m.date or "9999", m.title) if self.by else (m.beside, *_in_order(m.number)),
            )[:MOST]
            return self
        found: dict[tuple, Member] = {}
        for member in self.members:
            key = (plain_title(member.title), member.year)
            if member.title and (key not in found or member.number and not found[key].number):
                found[key] = member
        members = list(found.values())
        numbered = [member for member in members if member.place is not None]
        by_number = len(numbered) * 2 > len(members)
        for member in members:
            member.beside = member.beside or by_number and member.place is None
        members.sort(
            key=lambda m: (
                m.beside, m.place if by_number and m.place is not None else 0, m.announced, m.date or "9999", m.title,
            )
        )  # fmt: skip
        self.members = members[:MOST]
        return self

    def matches(self, things) -> dict[int, list]:
        """Which things are which member, by its place in the list.

        *things* are items or lookup results. The source's own number is the surest, then the title, and then
        the number in the series, for a translation or another spelling."""
        if self.by or self.kind in NUMBERED:
            return self._matches_exactly(things)
        ids = {member.source_id: at for at, member in enumerate(self.members) if member.source_id}
        titles = defaultdict(list)
        for at, member in enumerate(self.members):
            titles[plain_title(member.title)].append(at)
        found, left = defaultdict(list), []
        for thing in things:
            at = self._place_of(thing, ids, titles)
            if at is None:
                left.append(thing)
            else:
                found[at].append(thing)
        numbers = {
            key: at for at, m in enumerate(self.members) if at not in found and (key := number_key(m.number)) != ""
        }
        for thing in left:
            if self._names(thing) and (at := numbers.get(number_key(thing.series_number))) is not None:
                found[at].append(thing)
        return dict(found)

    def _matches_exactly(self, things) -> dict[int, list]:
        """For numbered things: the source's number, then its own, and a title only for one without a number. For
        what a maker made: the title, since a source counts an album once and each of its editions apart."""
        ids, numbers, titles = {}, {}, defaultdict(list)
        for at, member in enumerate(self.members):
            ids.setdefault(member.source_id, at)
            titles[plain_title(member.title)].append(at)
            if member.number:
                numbers.setdefault(number_of(self.kind, member.number), at)
        found = defaultdict(list)
        for thing in things:
            at = ids.get(thing.source_id.partition("@")[0]) if thing.source and thing.source == self.source else None
            if at is None and (self.by or self._names(thing)):
                at = self._by_number(thing, numbers, titles) if self.kind in NUMBERED else self._by_title(thing, titles)
            if at is not None:
                found[at].append(thing)
        return dict(found)

    def _by_number(self, thing, numbers: dict, titles: dict) -> int | None:
        data = thing.data or {}
        if self.kind == "comics" and data.get("format") in ("Paperback", "Hardcover"):
            return None  # volume 1 of the books isn't issue 1
        number = data.get("set_number") if self.kind == "lego" else thing.series_number
        if number:
            at = numbers.get(number_of(self.kind, str(number)))
            if at is not None or self.kind != "cards" or "-" not in str(number):
                return at  # but the first Yu-Gi-Oh! cards had other numbers in Europe, such as LOB-E008
        same = titles.get(plain_title(thing.title), [])
        return same[0] if len(same) == 1 else None

    def _by_title(self, thing, titles: dict) -> int | None:
        for title in _titles(thing.title, self.name):
            if same := titles.get(title):
                return min(same, key=lambda at: self._years_apart(thing, at))
        return None

    def _names(self, thing) -> bool:
        """Whether the thing says that it is in this series."""
        return bool(thing.series) and plain_name(thing.series) == plain_name(self.name)

    def _place_of(self, thing, ids: dict, titles: dict) -> int | None:
        source_id = thing.source_id.partition("@")[0]
        same_source = bool(self.source and thing.source == self.source)
        if same_source and source_id in ids:
            return ids[source_id]
        for title in _titles(thing.title, self.name):
            for at in sorted(titles.get(title, []), key=lambda at: self._years_apart(thing, at)):
                if same_source and self.members[at].source_id:
                    continue  # the source knows it as something else, such as a remake
                if self._names(thing) or self._same_maker(thing, self.members[at]):
                    return at
        return None

    def _years_apart(self, thing, at: int) -> int:
        year = self.members[at].year
        return abs(thing.year - year) if thing.year and year else 9999

    def _same_maker(self, thing, member: Member) -> bool:
        """For a thing that doesn't say which series it is in, since many titles are used more than once."""
        if thing.maker and member.maker:
            return bool(_makers(thing.maker) & _makers(member.maker))
        if thing.year and member.year:
            return abs(thing.year - member.year) <= 1
        # Nothing else is known, but "Catan: Seafarers" says enough by itself, where "Season Pass" doesn't.
        name, title = plain_name(self.name), plain_title(member.title)
        return bool(name) and title != name and title.startswith(name)


def numbers_between(name: str, numbers) -> WholeSeries | None:
    """The series as far as the numbers of someone's things tell, for one that no source lists.

    It starts at 1, unless they only have ones from far on in a long run."""
    keys = [number_key(number) for number in numbers]
    whole = sorted({int(key) for key in keys if isinstance(key, float) and key and key.is_integer()})
    if not whole or whole[-1] - whole[0] >= RUN:
        return None
    first = 1 if whole[0] <= 10 else whole[0]
    members = [Member(f"Number {n}", source_id=f"#{n}", number=str(n)) for n in range(first, whole[-1] + 1)]
    return WholeSeries(name, members)
