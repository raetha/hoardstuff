"""The numbers on the statistics page. Every one links to a search for the things it counts."""

import math
from datetime import date
from decimal import Decimal
from urllib.parse import urlencode

from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext as _

from hoardstuff import packages
from hoardstuff.accounts.models import User
from hoardstuff.groups.models import Group

from . import facets
from .places import BETWEEN
from .wording import of_package, said

ROWS = 7  # bars in a list before the rest is only a number
YEARS = 15  # the most years in one chart
LABELS = 8  # what fits under a small chart
# Shown for the whole page, so not again under each type.
OVERALL = ("in", "type", "whose", "place", "store", "got", "again", "box", "seasons")
# Only shown for a type when there is room, which is when it is the only one.
ALONE = ("condition", "numbered", "signed")


def money(amount, currency: str) -> str:
    """Whole amounts from a hundred up, since the cents stop mattering there."""
    if amount == int(amount) or amount >= 100:
        return f"{currency}{amount:,.0f}"
    return f"{currency}{amount:,.2f}"


def family_of(user) -> set[int]:
    """This person and everyone in a family with them, by number."""
    families = Group.objects.filter(kind=Group.Kind.FAMILY, people__user=user)
    return {user.pk, *User.objects.filter(group_memberships__group__in=families).values_list("pk", flat=True)}


def ticks(highest) -> list:
    """Round numbers for an axis, from the first above zero to one that is no lower than the highest value."""
    rough = float(highest) / 4
    size = 10 ** math.floor(math.log10(rough)) if rough > 0 else 1
    # Steps of 2.5 would make whole things look like fractions of one.
    step = max(1, next(size * n for n in ((1, 2, 2.5, 5, 10) if size >= 10 else (1, 2, 5, 10)) if size * n >= rough))
    return [step * n for n in range(1, math.ceil(float(highest) / step) + 1)]


def _month(day: date, back: int) -> date:
    """The first of the month, so many months back."""
    months = day.year * 12 + day.month - 1 - back
    return date(months // 12, months % 12 + 1, 1)


class Page:
    def __init__(self, *, scope, currency: str):
        self.scope, self.currency = scope, currency
        self.today = timezone.localdate()

    def href(self, *pairs) -> str:
        return f"{reverse('search')}?{urlencode([*self.scope, *pairs])}"

    def spent(self, items) -> Decimal:
        return sum((item.price for item in items if item.price is not None), Decimal(0))

    def money(self, amount) -> str:
        return money(amount, self.currency)

    # ---- columns over time

    def columns(self, periods, value, shown) -> dict | None:
        """A chart of (label, full name, things, address) periods, or None when they are all empty."""
        periods = list(periods)
        values = [value(things) for _, _, things, _ in periods]
        if not any(values):
            return None
        marks = ticks(max(values))
        top = Decimal(str(marks[-1]))
        apart = math.ceil(len(values) / LABELS)
        columns = [
            {
                "label": label, "name": name, "total": len(things), "href": href, "shown": shown(amount),
                "tall": f"{float(amount / top * 100):.1f}", "empty": not amount, "peak": n == values.index(max(values)),
                "spare": (len(values) - 1 - n) % apart > 0,
            }
            for n, ((label, name, things, href), amount) in enumerate(zip(periods, values, strict=True))
        ]  # fmt: skip
        marks = [
            {"shown": shown(Decimal(str(mark))), "at": f"{float(Decimal(str(mark)) / top * 100):.1f}"} for mark in marks
        ]
        return {"columns": columns, "ticks": marks}

    def months(self, items, count: int, back: int = 0):
        """The things got in each of the last months, the oldest first."""
        for n in reversed(range(back, back + count)):
            first, end = _month(self.today, n), _month(self.today, n - 1)
            got = [item for item in items if item.acquired_on and first <= item.acquired_on < end]
            last = date.fromordinal(end.toordinal() - 1)
            href = self.href(("from.got", first), ("to.got", last), ("from.price", 0))
            yield date_format(first, "M"), date_format(first, "F Y"), got, href

    def years(self, items, *more):
        """The things got in each year, with the empty ones in between."""
        known = {item.acquired_on.year for item in items if item.acquired_on}
        if not known:
            return
        for year in range(max(min(known), max(known) - YEARS + 1), max(known) + 1):
            got = [item for item in items if item.acquired_on and item.acquired_on.year == year]
            yield str(year), str(year), got, self.href(("got", year), *more)

    # ---- bars

    def bars(self, items, facet, *, scope=(), paid=(), most=ROWS, singles=False) -> dict | None:
        """A ranked list, or columns for what has an order of its own. With *singles* a pile of one thing counts too."""
        found, alone = facets.piles(items, facet), []
        if facet.key == "place":
            found = self.places(found, len(items))
        elif not facet.chosen and not facet.ordered and not singles:
            alone = [pile for pile in found if pile.total == 1]  # a row of ones says little
            found = [pile for pile in found if pile.total > 1]
        if not found or len(found) < 2 and not facet.ordered:
            return None
        chart = {"label": facet.label, "key": facet.key, "all": self.href(*scope)}
        if facet.ordered:
            known = {int(pile.key): pile for pile in found}
            step = 10 if facet.key == "decade" else 1
            steps = range(min(known), max(known) + 1, step)[-YEARS:]  # with the empty ones in between
            found = [
                known.get(n) or facets.Pile(str(n), _("%(year)ss") % {"year": n} if step == 10 else str(n))
                for n in steps
            ]
            periods = [(p.name, p.name, p.items, self.href(*scope, (facet.key, p.key))) for p in found]
            return chart | {"chart": self.columns(periods, lambda things: Decimal(len(things)), lambda n: f"{n:,.0f}")}
        rows = [
            {
                "name": pile.name, "total": pile.total, "wide": f"{pile.total / found[0].total * 100:.1f}",
                "href": self.href(*scope, (facet.key, pile.key)),
                "paid": self.money(self.spent(pile.items)) if self.spent(i for i in pile.items if i in paid) else "",
            }
            for pile in found[:most]
        ]  # fmt: skip
        return chart | {"rows": rows, "more": len(found) + len(alone) - len(rows)}

    @staticmethod
    def places(found, total: int) -> list:
        """Without the ones that say no more than a place inside them, or than how many things there are."""
        within = [(pile.name, pile.total) for pile in found]
        return [
            pile
            for pile in found
            if not any(name.startswith(f"{pile.name}{BETWEEN}") and n in (pile.total, total) for name, n in within)
            and (pile.total < total or len(found) == 1)
        ]

    # ---- charts that a type's package asks for

    def added(self, items, facet, key: str, scope) -> dict | None:
        """A number added up for each pile, such as the pieces of each theme."""
        found = [(sum(_each(item, key) for item in pile.items), pile) for pile in facets.piles(items, facet)]
        found = sorted((one for one in found if one[0]), key=lambda one: (-one[0], one[1].name.casefold()))
        if len(found) < 2:
            return None
        rows = [
            {
                "name": pile.name, "total": f"{total:,}", "wide": f"{total / found[0][0] * 100:.1f}", "paid": "",
                "href": self.href(*scope, (facet.key, pile.key)),
            }
            for total, pile in found[:ROWS]
        ]  # fmt: skip
        return {"key": facet.key, "all": self.href(*scope), "rows": rows, "more": len(found) - len(rows)}

    def _spread(self, periods) -> dict | None:
        chart = self.columns(periods, lambda things: Decimal(len(things)), lambda n: f"{n:,.0f}")
        return chart and {"chart": chart}

    def sizes(self, items, key: str, starts: list[int], scope) -> dict | None:
        """How many things have a number from each of these up to the next."""
        known = [(item.data[key], item) for item in items if _number(item, key) >= starts[0]]
        if len(known) < 2:
            return None
        periods = []
        for first, after in zip(starts, [*starts[1:], None], strict=True):
            its = [item for number, item in known if first <= number and (not after or number < after)]
            name = f"{first:,}+" if not after else _("under %(number)s") % {"number": after}
            if after and first > 1:
                name = f"{first:,}–{after - 1:,}"
            ends = [(f"from.data.{key}", first), *([(f"to.data.{key}", after - 1)] if after else [])]
            periods.append((f"{first:,}+" if first > 1 else f"<{after}", name, its, self.href(*scope, *ends)))
        return self._spread(periods)

    def released(self, items, scope) -> dict | None:
        """By year, or nothing when they are too far apart for that."""
        known = [item for item in items if item.year]
        years = {item.year for item in known}
        if len(years) < 2 or max(years) - min(years) >= YEARS:
            return None
        periods = [
            (
                str(year), str(year), [item for item in known if item.year == year],
                self.href(*scope, ("from.year", year), ("to.year", year)),
            )
            for year in range(min(years), max(years) + 1)
        ]  # fmt: skip
        return self._spread(periods)

    def asked_for(self, kind, charts, items, ways: dict, scope, paid):
        """The charts of a package, in its order. What one shows is taken out of *ways*."""
        every = dict(ways)
        for spec in charts:
            chart = None
            if way := every.get(spec.get("count")):
                ways.pop(way.key, None)
                chart = self.bars(
                    items, way, scope=scope, paid=paid, most=spec.get("most", ROWS), singles="singles" in spec
                )
            elif way := every.get(spec.get("by")):
                chart = self.added(items, way, spec["add"], scope)
            elif "spread" in spec:
                chart = self.sizes(items, spec["spread"], spec["from"], scope)
            elif "years" in spec and (chart := self.released(items, scope)):
                ways.pop("decade", None)
            if chart:
                yield {**chart, "label": said(spec.get("label") or spec.get("years"), kind) or chart["label"]}

    # ---- one type

    def section(self, kind, shelves, items, alone: bool, paid=()) -> dict:
        """*paid* are the things with a price that counts as this person's."""
        scope = [("type", kind.slug)] if not alone else []
        ways = {
            facet.key: facet
            for facet in facets.facets_of(shelves)
            if facet.key not in OVERALL and (alone or facet.key not in ALONE)
        }
        asked = packages.about_type(kind).get("statistics", {}) if kind.builtin else packages.statistics(kind.lookup)
        charts = list(self.asked_for(kind, asked.get("charts", ()), items, ways, scope, paid))
        for facet in ways.values():
            if chart := self.bars(items, facet, scope=scope):
                charts.append(chart)
        return {
            "kind": kind, "total": len(items), "href": self.href(*scope),
            "facts": self.facts(kind, items, asked.get("facts", ()), paid),
            "charts": charts if alone else charts[:8],
        }  # fmt: skip

    def subtypes(self, kind, shelves, items, alone: bool, paid=()):
        """What the packages of its subtypes add, such as the colors of Magic cards. Not for the only one there is:
        then the page of the type says it all."""
        scope = [("type", kind.slug)] if not alone else []
        ways = {facet.key: facet for facet in facets.facets_of(shelves)}
        for package in packages.SUBTYPES if kind.builtin else ():
            asked, (way, names) = package.spec.get("statistics"), next(iter(package.spec["is"].items()))
            if not asked or package.spec["of"] != kind.slug or way not in ways:
                continue
            known = {key for name in names for key in ways[way].piles_of(name)}
            its = [item for item in items if known & ways[way].read(item).keys()]
            if not its or len(its) == len(items):
                continue
            inside = [*scope, *((way, key) for key in sorted(known))]
            left = {key: facet for key, facet in ways.items() if key != way}
            charts = list(self.asked_for(kind, asked.get("charts", ()), its, left, inside, paid))
            if charts:
                yield {
                    "kind": kind, "name": of_package(package, package.spec["name"]), "total": len(its),
                    "href": self.href(*inside),
                    "facts": self.facts(kind, its, asked["facts"], paid) if "facts" in asked else [], "charts": charts,
                }  # fmt: skip

    def facts(self, kind, items, sums=(), paid=()) -> list[dict]:
        """A few things worth knowing, as (label, item, what about it). *sums* are those of the type's package."""
        found, prices = [], []
        works = len({item.work_key for item in items if item.work_key}) + sum(1 for item in items if not item.work_key)
        if works < len(items):
            found.append({"label": _("Different works"), "says": f"{works:,}"})
        for spec in sums:
            key, count = spec["sum"], _each if "copies" in spec else _number
            known = [item for item in items if isinstance(item.data.get(key), int | float)]
            if len(known) < 2:
                continue
            total = sum(count(item, key) for item in known) / spec.get("per", 1)
            most = max(known, key=lambda item: item.data[key])
            found.append({"label": said(spec["label"], kind), "says": f"{total:,.0f}"})
            found.append(
                {
                    "label": said(spec["largest"], kind), "item": most,
                    "says": said(spec["says"], kind).replace("{n}", f"{most.data[key]:,.0f}"),
                }
            )  # fmt: skip
            bought = [item for item in known if item in paid and item.data[key] > 0]
            if "paid" in spec and len(bought) > 1:
                each = self.spent(bought) / Decimal(str(sum(count(item, key) for item in bought)))
                prices.append({"label": said(spec["paid"], kind), "says": f"{self.currency}{each:,.2f}"})
        found += prices
        dated = [item for item in items if item.year]
        if len(dated) > 1:
            oldest = min(dated, key=lambda item: (item.year, item.sort_title))
            found.append({"label": _("The oldest"), "item": oldest, "says": str(oldest.year)})
        return found


def _number(item, key: str):
    value = item.data.get(key)
    return value if isinstance(value, int | float) else 0


def _each(item, key: str):
    """For what someone has twice when they have the thing twice, such as pieces."""
    return _number(item, key) * item.copies


def _apart(items, known) -> int:
    """How many of these a price is expected for: what is in a box set was mostly bought with it."""
    known = set(known)
    return sum(1 for item in items if not item.box_id or item in known)


def gather(items, shelves, *, viewer, scope, places, currency: str, by_year: bool) -> dict:
    """Everything the page shows about these things.

    *scope* is what a search needs to find the same ones. What friends paid is left out: it isn't this
    person's spending. What *places* doesn't know stays unsaid."""
    page = Page(scope=scope, currency=currency)
    family = family_of(viewer)
    ours = [item for item in items if not item.withheld and (item.belongs_to is None or item.belongs_to.pk in family)]
    priced = [item for item in ours if item.price is not None]
    valued = [item for item in ours if item.worth is not None]
    dearest = sorted(valued, key=lambda item: (-item.worth, item.sort_title, item.pk))[:ROWS]
    if len(ours) < len(items):
        whose = [("whose", facets.EVERYONE), *(("whose", pk) for pk in sorted(family))]
        page_ours = Page(scope=[*scope, *whose], currency=currency)
    else:
        page_ours = page
    year = [item for _, _, got, _ in page.months(ours, 12) for item in got]
    before = [item for _, _, got, _ in page.months(ours, 12, back=12) for item in got]
    spent, spent_before = page.spent(year), page.spent(before)

    periods = page_ours.years(priced, ("from.price", 0)) if by_year else page_ours.months(priced, 12)
    ways = {facet.key: facet for facet in facets.facets_of(shelves, places)}
    overall = [page_ours.bars(ours, ways["store"], paid=set(priced)), page.bars(items, ways["place"])]
    got = page_ours.columns(page_ours.years(ours), lambda things: Decimal(len(things)), lambda n: f"{n:,.0f}")

    kinds = {}
    for item in items:
        kinds.setdefault(item.collection.type, []).append(item)
    sections = []
    for kind, found in sorted(kinds.items(), key=lambda pair: -len(pair[1])):
        alone, its = len(kinds) == 1, [shelf for shelf in shelves if shelf.type_id == kind.pk]
        sections.append(page.section(kind, its, found, alone, set(priced)))
        sections += page.subtypes(kind, its, found, alone, set(priced))
    return {
        "total": len(items), "inside": sum(1 for item in items if item.box_id),
        "copies": sum(item.copies for item in items), "all": page.href(),
        "year": len(year), "year_since": _month(page.today, 11),
        "spent": page.money(spent), "spent_before": page.money(spent_before) if spent_before else "",
        "paid": page.money(page.spent(priced)), "priced": len(priced),
        "priced_of": _apart(ours, priced),
        "worth": page.money(sum((item.worth for item in valued), Decimal(0))), "valued": len(valued),
        "oldest": min((item.worth_on for item in valued if item.worth_on), default=None),
        "valued_of": _apart(ours, valued),
        "dearest": [{"item": item, "says": page.money(item.worth), "day": item.worth_on} for item in dearest],
        "dearest_all": page_ours.href(("from.worth", 0), ("sort", "worth")),
        "chart": page.columns(periods, page.spent, page.money), "by_year": by_year,
        "dated": any(item.acquired_on for item in priced),
        "overall": [chart for chart in overall if chart], "got": got,
        "undated": sum(1 for item in ours if not item.acquired_on and not item.box_id),
        "others_money": len(ours) < len(items),
        "sections": sections,
    }  # fmt: skip
