"""One reader for each tracker we know the files of."""

import io
import re
from collections.abc import Callable
from dataclasses import dataclass
from xml.etree import ElementTree

from hoardstuff.inventory import identifiers

from .files import BadFile, Table, amount, day, plain, rating, whole, year
from .record import Read, Record, Result, Status


@dataclass
class Reader:
    source: str
    needs: set[str]  # the headings that only this tracker's file has together
    row: Callable[[dict, int], Record]

    def read(self, table: Table) -> Result:
        result = Result(self.source)
        for line, row in table.rows:
            record = self.row(row, line)
            if record.title:
                result.records.append(record)
            else:
                result.skipped.append(line)
        return result


def filled(**data) -> dict:
    return {key: value for key, value in data.items() if value not in (None, "")}


def listed(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


BOOK_FORMATS = [  # the first that is found in what a tracker says
    ("Audiobook", ("audi", "cassette", "mp3")),
    ("Ebook", ("kindle", "ebook", "e-book", "nook", "digital", "epub")),
    ("Hardcover", ("hard", "library binding", "leather")),
    ("Paperback", ("paper", "softcover", "mass market")),
]


def book_format(value: str) -> str:
    value = value.lower()
    return next((name for name, words in BOOK_FORMATS if any(word in value for word in words)), "")


STATUSES = {
    "to-read": Status.WANTED,
    "currently-reading": Status.READING,
    "read": Status.READ,
    "did-not-finish": Status.STOPPED,
}


def split_series(title: str) -> tuple[str, str, str]:
    """Goodreads writes "Dune (Dune Chronicles, #1)", with any further series after a semicolon."""
    match = re.fullmatch(r"(.+?)\s*\(([^()]+?),?\s*#([\d.–-]+)(?:;[^()]*)?\)", title)
    return match.groups() if match else (title, "", "")


def goodreads(row: dict, line: int) -> Record:
    title, series, number = split_series(row["Title"])
    shelf = row["Exclusive Shelf"]
    copies = whole(row.get("Owned Copies", "")) or 0
    finished = day(row.get("Date Read", ""))
    makers = [row.get("Author", ""), *listed(row.get("Additional Authors", ""))]
    return Record(
        title=title,
        line=line,
        maker=", ".join(re.sub(r"\s+", " ", maker) for maker in makers if maker),
        year=year(row.get("Original Publication Year", "")) or year(row.get("Year Published", "")),
        identifier=identifiers.tidy(row.get("ISBN13") or row.get("ISBN", "")),
        series=series,
        series_number=number,
        data=filled(
            format=book_format(row.get("Binding", "")),
            publisher=row.get("Publisher", ""),
            published=row.get("Year Published", ""),
            pages=whole(row.get("Number of Pages", "")),
        ),
        group=shelf,
        # Few people fill this in, so none doesn't mean that they don't have it.
        owned=True if copies else None,
        copies=copies or 1,
        acquired_on=day(row.get("Original Purchase Date", "")),
        store=row.get("Original Purchase Location", ""),
        notes=plain(row.get("Private Notes", "")),
        tags=[tag for tag in listed(row.get("Bookshelves", "")) if tag != shelf],
        status=STATUSES.get(shelf),
        reads=[Read(finished=finished)] if finished else [],
        read_count=whole(row.get("Read Count", "")) or 0,
        rating=rating(row.get("My Rating", "")),
        review=plain(row.get("My Review", "")),
        source_id=row["Book Id"],
    )


def storygraph(row: dict, line: int) -> Record:
    # Several reads are separated by commas, and each is one day or a first and a last.
    reads = []
    for dates in listed(row.get("Dates Read", "")):
        found = [day(part) for part in re.findall(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", dates)]
        if found and all(found):
            reads.append(Read(found[0] if len(found) > 1 else None, found[-1]))
    last = day(row.get("Last Date Read", ""))
    status = row["Read Status"]
    # A book without an ISBN has StoryGraph's own number here.
    isbn = identifiers.parse(row["ISBN/UID"]) or ""
    return Record(
        title=row["Title"],
        line=line,
        maker=row.get("Authors", ""),
        identifier=isbn,
        data=filled(format=book_format(row.get("Format", ""))),
        group=status,
        owned=True if row.get("Owned?", "").lower() in ("yes", "true", "1") else None,
        tags=listed(row.get("Tags", "")),
        status=STATUSES.get(status),
        reads=reads or ([Read(finished=last)] if last else []),
        read_count=whole(row.get("Read Count", "")) or 0,
        rating=rating(row.get("Star Rating", "")),
        review=plain(row.get("Review", "")),
        source_id=row["ISBN/UID"],
    )


GRADES = [  # Discogs' grades, best first
    ("new", ("mint (m)",)),
    ("fine", ("near mint",)),
    ("good", ("very good",)),
    ("worn", ("good", "fair")),
    ("damaged", ("poor",)),
]


def discogs(row: dict, line: int) -> Record:
    form = row.get("Format", "")
    grade = row.get("Collection Media Condition", "").lower()
    sleeve = row.get("Collection Sleeve Condition", "")
    notes = [row.get("Collection Notes", ""), f"Sleeve: {sleeve}" if sleeve else ""]
    return Record(
        title=row["Title"],
        line=line,
        # Artists who share a name are told apart by a number: "Nirvana (2)".
        maker=re.sub(r"\s\(\d+\)(?=,|$)", "", row["Artist"]),
        year=year(row.get("Released", "")),
        data=filled(
            format=music_format(form),
            label=row.get("Label", ""),
            catalogue_number=row.get("Catalog#", ""),
            discs=whole(match[1]) if (match := re.match(r"(\d+)\s*x", form)) else None,
        ),
        group=row.get("CollectionFolder", ""),
        owned=True,
        condition=next((value for value, words in GRADES if any(word in grade for word in words)), ""),
        notes="\n".join(note for note in notes if note),
        rating=rating(row.get("Rating", "")),
        source_id=row["release_id"],
    )


def music_format(value: str) -> str:
    value = value.lower()
    names = [('7" single', '7"'), ("LP", "lp"), ("LP", '12"'), ("LP", '10"'), ("LP", "vinyl"), ("CD", "cd")]
    names += [("Cassette", "cass"), ("Digital", "file"), ("Digital", "digital")]
    return next((name for name, word in names if word in value), "")


def bgg(row: dict, line: int) -> Record:
    lists = [
        ("own", "Owned"),
        ("preordered", "Preordered"),
        ("wishlist", "Wish list"),
        ("wanttobuy", "Want to buy"),
        ("want", "Want in trade"),
        ("wanttoplay", "Want to play"),
        ("prevowned", "Previously owned"),
    ]
    kinds = {"standalone": "Base game", "expansion": "Expansion", "accessory": "Accessory"}
    weight = rating(row.get("avgweight", ""))
    return Record(
        title=row["objectname"],
        line=line,
        year=year(row.get("version_yearpublished", "")) or year(row.get("yearpublished", "")),
        identifier=identifiers.parse(row.get("barcode", "")) or "",
        data=filled(
            format=kinds.get(row.get("itemtype", ""), ""),
            min_players=whole(row.get("minplayers", "")) or None,
            max_players=whole(row.get("maxplayers", "")) or None,
            minutes=whole(row.get("playingtime", "")) or None,
            min_age=whole(row.get("bggrecagerange", "")) or None,
            complexity=f"{weight:.1f}" if weight else "",
        ),
        group=next((name for key, name in lists if row.get(key) == "1"), "Other"),
        owned=row.get("own") == "1",
        copies=whole(row.get("quantity", "")) or 1,
        location=row.get("invlocation", ""),
        acquired_on=day(row.get("acquisitiondate", "")),
        store=row.get("acquiredfrom", ""),
        price=amount(row.get("pricepaid", "")),
        currency=row.get("pp_currency", ""),
        notes="\n".join(plain(row[key]) for key in ("comment", "conditiontext", "privatecomment") if row.get(key)),
        rating=rating(row.get("rating", ""), out_of=10),
        source_id=row["objectid"],
    )


READERS = [
    Reader("goodreads", {"Book Id", "Title", "Exclusive Shelf"}, goodreads),
    Reader("storygraph", {"Title", "ISBN/UID", "Read Status"}, storygraph),
    Reader("discogs", {"Artist", "Title", "release_id"}, discogs),
    Reader("bgg", {"objectname", "objectid", "own"}, bgg),
]


CAST_SHOWN = 12


def read_dvd_profiler(content: bytes) -> Result:
    """DVD Profiler's XML. Invelos publishes no description of it, so everything but the title may be missing.

    Python's parser never fetches what a file refers to, and stops at text that grows out of proportion."""
    result, count = Result("dvd-profiler"), 0
    try:
        parser = ElementTree.iterparse(io.BytesIO(content), events=("start", "end"))
        root = next(parser)[1]
        if root.tag not in ("Collection", "DVD"):
            raise BadFile("The only XML files that can be read are DVD Profiler's.")
        inside = 1  # how many elements the next one is inside of
        film = 0 if root.tag == "DVD" else 1  # MediaTypes has a DVD element too, deeper down
        for event, element in parser:
            inside += 1 if event == "start" else -1
            if event == "end" and element.tag == "DVD" and inside == film:
                count += 1
                if element.findtext("Title", "").strip():
                    result.records.append(dvd(element, count))
                else:
                    result.skipped.append(count)
                element.clear()  # a big collection's file is far bigger than what we keep of it
    except (ElementTree.ParseError, LookupError, ValueError) as exc:
        raise BadFile("This XML file is damaged. Try exporting it again.") from exc
    if not count:
        raise BadFile("There are no films in this file.")
    return result


def dvd(element: ElementTree.Element, line: int) -> Record:
    def text(path: str) -> str:
        return (element.findtext(path) or "").strip()

    def texts(path: str) -> list[str]:
        return [found.text.strip() for found in element.findall(path) if found.text and found.text.strip()]

    def names(people: list[ElementTree.Element]) -> str:
        found = (" ".join(filter(None, map(p.get, ("FirstName", "MiddleName", "LastName")))) for p in people)
        return ", ".join(dict.fromkeys(name for name in found if name))

    media = {found.tag for found in element.findall("MediaTypes/*") if (found.text or "").strip().lower() == "true"}
    formats = [("UltraHD", "4K Ultra HD"), ("BluRay", "Blu-ray"), ("DVD", "DVD")]
    price = element.find("PurchaseInfo/PurchasePrice")
    list_name = text("CollectionType") or "Owned"
    review = element.find("Review")
    paid = amount(price.text or "") if price is not None else None
    return Record(
        title=text("Title"),
        line=line,
        maker=names([c for c in element.findall("Credits/Credit") if c.get("CreditSubtype") == "Director"]),
        year=year(text("ProductionYear")),
        # Its own ID can carry a number for the country after the barcode.
        identifier=identifiers.parse(text("UPC")) or "",
        data=filled(
            format=next((name for tag, name in formats if tag in media), ""),
            runtime=whole(text("RunningTime")) or None,
            cast=names(element.findall("Actors/Actor")[:CAST_SHOWN]),
            genre=", ".join(texts("Genres/Genre")),
            studio=", ".join(texts("Studios/Studio")),
            certificate=text("Rating"),
            region=", ".join(texts("Regions/Region")),
            discs=len(element.findall("Discs/Disc")) or None,
            summary=plain(text("Overview")),
        ),
        group=list_name,
        owned=list_name not in ("Ordered", "Wish List"),
        acquired_on=day(text("PurchaseInfo/PurchaseDate")),
        store=text("PurchaseInfo/PurchasePlace"),
        price=paid or None,  # it writes 0 when nothing was entered
        currency=price.get("DenominationType", "") if paid else "",
        notes=plain(text("Notes")),
        rating=rating(review.get("Film", ""), out_of=10) if review is not None else None,
        source_id=text("ID"),
    )
