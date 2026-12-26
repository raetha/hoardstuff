from dataclasses import asdict, dataclass, field, replace

from django.core import signing

from hoardstuff.inventory import identifiers, seasons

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
    amazon: str = ""  # its number at Amazon, for this very edition
    data: dict = field(default_factory=dict)
    series: str = ""
    series_number: str = ""
    cover_url: str = ""  # shown in the list of results
    cover_full: str = ""  # the largest one, when that is another address
    source_url: str = ""
    exact: bool = False  # found by its own barcode or ISBN, not by title
    # A game that came out for several, before anyone said which they have: {platform: year or None}.
    platforms: dict = field(default_factory=dict)
    # How a card came, before anyone said which way theirs is, such as foil: values of the type's Finish. Else empty.
    finishes: list = field(default_factory=list)
    show: bool = False  # a series, before anyone said which seasons they have
    whole: bool = False  # a set with every season there is
    # What it is an expansion or add-on of, each as {"title", "source_id"}. One can go with several games.
    extends: list = field(default_factory=list)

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
    def credit(self) -> str:
        from . import credit

        return credit(self.source)

    @property
    def how_to_tell(self) -> str:
        """What to look for on the thing itself, when it is easily taken for another edition."""
        from . import how_to_tell

        return how_to_tell(self)

    @property
    def how_to_tell_finish(self) -> str:
        from . import how_to_tell_finish

        return how_to_tell_finish(self)

    @property
    def has_editions(self) -> bool:
        """Only the work is known, not the copy in hand: a book as Open Library's search finds it, or a game
        that came out for several platforms."""
        from . import has_editions

        return bool(self.platforms) or has_editions(self)

    @property
    def called(self) -> str:
        return ", ".join(filter(None, (self.title, seasons.named(self.data.get(seasons.FIELD)))))

    def with_seasons(self, numbers: list[str]) -> Candidate:
        """A set with these seasons of the series. For a single one its source_id says which, so that a refresh
        finds that season's picture and year again."""
        only = f"@{numbers[0]}" if len(numbers) == 1 else ""
        return replace(
            self, source_id=f"{self.source_id}{only}", data={**self.data, seasons.FIELD: numbers}, show=False,
        )  # fmt: skip

    def on(self, platform: str) -> Candidate:
        """This game on one platform. Its source_id says which, so a refresh finds that one again."""
        return replace(
            self, source_id=f"{self.source_id}@{platform}", year=self.platforms.get(platform) or self.year,
            data={**self.data, "platform": platform}, platforms={},
        )  # fmt: skip

    @property
    def summary(self) -> str:
        """One line that helps tell editions apart."""
        keys = (
            "release",
            "platform",
            "finish",
            "rarity",
            "format",
            "edition",
            "publisher",
            "language",
            "label",
            "country",
            "catalogue_number",
        )
        return ", ".join([*(str(self.data[k]) for k in keys if self.data.get(k)), *self.platforms])
