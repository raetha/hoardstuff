"""What a collection can be narrowed by above its things, beside its sections: the year, for what is kept by year, and
a type's fields with `pick`, such as a coin's mint mark. The choices are what things in it have, so there is none that
finds nothing. Everyone who sees the collection sees them, so a private field never is one."""

from collections import Counter
from dataclasses import dataclass

from django.db.models import Q
from django.utils.translation import gettext as _

from hoardstuff import kept

from .facets import plain
from .models import Item
from .wording import said

BY_YEAR = ("coin", "stamp")  # shapes
ANY = "_any"  # in an address: whatever it says, as long as it says something


@kept.until_changed(most=200)
def _written(shelf: int, path: str) -> dict:
    """The values that are there, with how often."""
    values = Item.objects.filter(collection=shelf).order_by().values_list(path, flat=True)
    return dict(Counter(value for value in values.iterator(chunk_size=5000) if value))


@dataclass
class Pick:
    name: str  # in an address
    label: str
    options: list[tuple[str, str]]
    chosen: str
    fits: Q

    @property
    def asked(self) -> dict[str, str]:
        """The same as a search. See facets.py."""
        if self.name == "year" and self.chosen:
            return {"from.year": self.chosen, "to.year": self.chosen}
        return {self.name: self.chosen} if self.chosen not in ("", ANY) else {}


def picks_of(shelf, given) -> list[Pick]:
    """What can be picked in this collection, and what is. *given* is the query of its page."""
    found = []
    if shelf.type.shape in BY_YEAR and (years := _written(shelf.pk, "year")):
        chosen = given.get("year", "")
        chosen = chosen if chosen in map(str, years) else ""
        options = [(str(year), str(year)) for year in sorted(years)]
        found.append(Pick("year", _("Year"), options, chosen, Q(year=chosen) if chosen else Q()))
    for field in shelf.fields:
        if not field.get("pick") or field.get("private"):
            continue
        path, ways, names = f"data__{field['key']}", {}, {}
        for value, times in _written(shelf.pk, path).items():
            ways.setdefault(plain(str(value)), []).append(value)
            names.setdefault(plain(str(value)), Counter())[str(value)] += times
        if not ways:
            continue
        name = f"data.{field['key']}"
        chosen = given.get(name, "")
        chosen = chosen if chosen in ways or chosen == ANY else ""
        options = sorted(((key, said(known.most_common(1)[0][0])) for key, known in names.items()), key=lambda o: o[1])
        values = [value for some in ways.values() for value in some] if chosen == ANY else ways.get(chosen)
        fits = Q(**{f"{path}__in": values}) if chosen else Q()
        found.append(Pick(name, said(field["label"]), [(ANY, _("Has one")), *options], chosen, fits))
    return found
