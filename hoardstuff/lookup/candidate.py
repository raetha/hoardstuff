from dataclasses import asdict, dataclass, field

from django.core import signing

from hoardstuff.inventory import identifiers

SALT = "hoardstuff.lookup"
MAX_AGE = 24 * 60 * 60


class BadCandidate(Exception):
    pass


@dataclass
class Candidate:
    """Something a source found. data uses the field keys of the built-in type it is for."""

    title: str
    source: str
    source_id: str = ""
    maker: str = ""
    year: int | None = None
    identifier: str = ""
    data: dict = field(default_factory=dict)
    series: str = ""
    series_number: str = ""
    cover_url: str = ""  # shown in the list of results
    cover_full: str = ""  # the largest one, when that is another address
    source_url: str = ""
    exact: bool = False  # found by its own barcode or ISBN, not by title

    @property
    def signed(self) -> str:
        return signing.dumps(asdict(self), salt=SALT, compress=True)

    @classmethod
    def unsign(cls, value: str) -> Candidate:
        try:
            return cls(**signing.loads(value, salt=SALT, max_age=MAX_AGE))
        except (signing.BadSignature, TypeError) as exc:
            raise BadCandidate from exc

    @property
    def pictures(self) -> list[str]:
        """Where its cover may be, best first."""
        found = [self.cover_full, self.cover_url]
        if identifiers.is_isbn(self.identifier):
            found.append(f"https://covers.openlibrary.org/b/isbn/{self.identifier}-L.jpg?default=false")
        return list(dict.fromkeys(url for url in found if url))

    @property
    def source_name(self) -> str:
        from . import source_name

        return source_name(self.source)

    @property
    def has_editions(self) -> bool:
        """A book as Open Library's search finds it: the work, which says nothing about the copy in hand."""
        return self.source == "openlibrary" and self.source_id.endswith("W")

    @property
    def summary(self) -> str:
        """One line that helps tell editions apart."""
        keys = ("format", "edition", "publisher", "language", "label", "country", "catalogue_number")
        return ", ".join(str(self.data[k]) for k in keys if self.data.get(k))
