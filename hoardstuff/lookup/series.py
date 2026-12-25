"""Everything a source lists in one series, and which of someone's things are in it."""

import re
import unicodedata
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date

# What publishers and shops put behind a title: "Small Gods: A Discworld Novel", "Alien - Director's Cut".
TAIL = r"\s*[:\-–]\s+[^:]*\b(novel|edition|book|volume|vol|part|cut|version|remastered|hd|4k)\b[^:]*$"
SORT_OF_SERIES = (
    r"\s+(book |film |novel |video game )?(series|collection|franchise|trilogy|saga|cycle|novels|books|films)\s*$"
)
LONGEST = 300  # letters of a title or name that are looked at, since a source can send any number
MOST = 500  # things in one series that are kept


def _letters(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.casefold())
    return "".join(letter for letter in text if letter.isalnum())


def plain_title(title: str) -> str:
    """Only its letters and digits, without an article in front."""
    return _letters(re.sub(r"^(the|an?)\s+(?=\S)", "", title.strip().casefold()))


def plain_name(name: str) -> str:
    """A series' name without what only some sources add, so "The Dune saga" is "Dune".

    A year stays: "Ms. Marvel (2014)" and "Ms. Marvel (2016)" are two runs of a comic."""
    name = " ".join(name[:LONGEST].split())
    name = re.sub(r"\((?!\d{4}\))[^)]*\)", " ", name)
    return plain_title(re.sub(SORT_OF_SERIES, "", name, flags=re.IGNORECASE))


def _titles(title: str, series: str) -> list[str]:
    """What it may be called in a list, the surest first."""
    title = " ".join(title[:LONGEST].split())
    bare = re.sub(r"\([^)]*\)|\[[^]]*\]", " ", title).strip() or title
    found = [title, bare, re.sub(TAIL, "", bare, flags=re.IGNORECASE)]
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
    """What a source says is in a series."""

    name: str
    members: list[Member] = field(default_factory=list)
    source_id: str = ""
    source_url: str = ""
    source: str = ""

    def as_json(self) -> list[dict]:
        empty = asdict(Member(""))
        return [{k: v for k, v in asdict(m).items() if v != empty[k] or k == "title"} for m in self.members]

    def tidy(self) -> WholeSeries:
        """Each thing once and in order. Where most have a number, the ones without stand beside the series."""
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
    if not whole or whole[-1] - whole[0] >= MOST:
        return None
    first = 1 if whole[0] <= 10 else whole[0]
    members = [Member(f"Number {n}", source_id=f"#{n}", number=str(n)) for n in range(first, whole[-1] + 1)]
    return WholeSeries(name, members)
