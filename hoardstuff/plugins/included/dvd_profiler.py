from xml.etree.ElementTree import Element

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.plugins import (
    BadFile,
    Plugin,
    Record,
    Result,
    amount,
    day,
    filled,
    identifier,
    plain,
    rating,
    seasons_in,
    whole,
    year,
)

CAST_SHOWN = 12


class DvdProfiler(Plugin):
    key, name, kinds = "dvd-profiler", "DVD Profiler", ("screen",)
    about = gettext_lazy("Your discs, with where, when and for how much you bought them.")
    file_help = gettext_lazy("In the Windows program: File, then Export Profile Data, as XML.")

    def recognises(self, file):
        return file.root in ("Collection", "DVD")

    def read_file(self, file):
        """Invelos publishes no description of its file, so everything but the title may be missing."""
        result, count = Result(self.key), 0
        for count, film in enumerate(file.elements("DVD"), start=1):
            if (film.findtext("Title") or "").strip():
                result.records.append(record_of(film, count))
            else:
                result.skipped.append(count)
        if not count:
            raise BadFile(_("There are no films in this file."))
        return result


def record_of(element: Element, line: int) -> Record:
    def text(path: str) -> str:
        return (element.findtext(path) or "").strip()

    def texts(path: str) -> list[str]:
        return [found.text.strip() for found in element.findall(path) if found.text and found.text.strip()]

    def names(people: list[Element]) -> list[str]:
        found = (" ".join(filter(None, map(p.get, ("FirstName", "MiddleName", "LastName")))) for p in people)
        return list(dict.fromkeys(name for name in found if name))

    media = {found.tag for found in element.findall("MediaTypes/*") if (found.text or "").strip().lower() == "true"}
    formats = [("UltraHD", "4K Ultra HD"), ("BluRay", "Blu-ray"), ("DVD", "DVD")]
    price = element.find("PurchaseInfo/PurchasePrice")
    list_name = text("CollectionType") or "Owned"
    review = element.find("Review")
    paid = amount(price.text or "") if price is not None else None
    title, seasons, _held = seasons_in(text("Title"))
    return Record(
        title=title,
        line=line,
        key=text("ID"),
        # Without a description of the file, this goes by what other programs that read it look for.
        box=text("BoxSet/Parent"),
        maker=", ".join(names([c for c in element.findall("Credits/Credit") if c.get("CreditSubtype") == "Director"])),
        year=year(text("ProductionYear")),
        # Its own ID can carry a number for the country after the barcode.
        identifier=identifier(text("UPC")) or "",
        data=filled(
            seasons=seasons,
            format=next((name for tag, name in formats if tag in media), ""),
            runtime=whole(text("RunningTime")) or None,
            cast=names(element.findall("Actors/Actor")[:CAST_SHOWN]),
            genre=texts("Genres/Genre"),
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
