"""What a barcode is on, when nobody said what kind of thing it is.

The number itself tells books and comics. Sources that know barcodes, such as those for music, are asked next, and only
then what a shop calls the thing: the free ones answer few questions a day. The packages of the types say how shops
class theirs (`sold_as`), so a type from the marketplace is known here as well."""

import re
from dataclasses import dataclass, field

from hoardstuff.inventory import features, identifiers, seasons

from . import Result, _sources, find, product_title, simple, sold_as
from .candidate import Candidate


@dataclass
class Meant:
    kinds: list[str] = field(default_factory=list)  # what it can be, as a type's `lookup`, also without a collection
    results: dict[str, Result] = field(default_factory=dict)  # for each that was asked and knew something
    product: Candidate | None = None  # what a shop calls it
    shop: tuple[str, str] = ("", "")  # its words, and how it sorts it
    problems: list[str] = field(default_factory=list)

    def ask(self, kind: str, code: str, *, shops: bool = True) -> bool:
        """Whether anything is found for it as this kind of thing."""
        result = find(kind, code, shops=shops)
        self.problems = list(dict.fromkeys([*self.problems, *result.problems]))
        if result.candidates:
            self.results[kind] = result
            self.kinds = list(dict.fromkeys([*self.kinds, kind]))
        return bool(result.candidates)


def what_is(code: str, held: set[str]) -> Meant:
    """*held* are the kinds that someone has a collection for. Others are only named, and not looked up."""
    issues = features.looked_up_as("issues")
    if len(code) > 13:
        return _with_ones_own(code, issues, held)
    if identifiers.is_isbn(code):
        return _with_ones_own(code, _kinds_of_isbn(code, issues & held), held)
    meant = Meant()
    for kind in sorted(features.looked_up_as("barcodes") & held - issues):
        if meant.ask(kind, code, shops=False):
            return meant
    shop = find("barcode", code)
    meant.problems += [problem for problem in shop.problems if problem not in meant.problems]
    meant.product = next(iter(shop.candidates), None)
    meant.kinds, meant.shop = shop.sold_as, shop.shop
    for kind in shop.sold_as:
        if kind in held:
            meant.ask(kind, code)
    if not meant.product:
        # The big barcode of a comic is on all issues of a series, and no shop has it.
        for kind in sorted(held - features.looked_up_as("barcodes")) + sorted(issues & held):
            if _sources("by_identifier", kind) and meant.ask(kind, code, shops=False):
                break
    return meant


def _with_ones_own(code: str, kinds, held: set[str]) -> Meant:
    """For a number that only things of these kinds have."""
    meant = Meant(sorted(kinds))
    for kind in meant.kinds:
        if kind in held:
            meant.ask(kind, code)
    return meant


def _kinds_of_isbn(code: str, issues: set[str]) -> set[str]:
    """A graphic novel has an ISBN like any book. What it is about tells it, and it only matters to those who keep
    comics apart."""
    books = features.looked_up_as("isbn")
    if issues:
        for kind in books:
            for found in find(kind, code).candidates:
                about = " ".join([found.title, *map(str, found.data.get("subjects") or [])])
                if comics := issues & {*sold_as(about)}:
                    return comics
    return books


def clear(result: Result, kind: str) -> Candidate | None:
    """The one it is, when that needs nobody to choose: its source knows the barcode, or only one is called exactly what
    the shop calls it."""
    if result.certain:
        found = result.candidates[0]
    else:
        alike = _called(result, kind) if result.product else []
        if len(alike) != 1:
            return None
        found = alike[0]
    return None if found.platforms or found.show or found.finishes else found


def _called(result: Result, kind: str) -> list[Candidate]:
    name = product_title(result.product, kind)
    if features.of(kind, "").set_number:
        # The same number with "-2" behind it is another version, and shops never say that.
        return [one for one in result.candidates if str(one.data.get("set_number") or "") in (name, f"{name}-1")]
    if features.of(kind, "").seasons and seasons.from_shop(result.product)[0] != result.product:
        return []  # which seasons are in it is for someone to check
    alike = [one for one in result.candidates if simple(one.title) == simple(name)]
    told = {int(year) for year in re.findall(r"\b(?:19|20)\d\d\b", result.product)} if len(alike) > 1 else set()
    return [one for one in alike if one.year in told] or alike
