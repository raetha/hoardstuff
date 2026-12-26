"""The insurance report: what someone has, what it cost and what it is worth now, on paper.

It holds what is theirs or everyone's, and their family's if they want. Never what a friend has, nor anything that
this person may not know."""

from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from django.shortcuts import render
from django.utils import timezone
from django.utils.translation import gettext as _

from hoardstuff import lookup, siteconfig
from hoardstuff.asked import numbers

from . import private, statistics, values
from .access import shelve, shelves_of
from .models import Item
from .places import Places

UNSAID = ("number", "list")  # kinds of fields that seldom tell which one it is, such as pages or genres
ROOMS = 2  # how many steps of a place make a heading, such as Home › Study


@dataclass
class Line:
    """One thing in the report."""

    item: Item
    counts: Decimal | None  # what it adds to the sum: its worth, or else what was paid
    about: list[str]
    basis: str = ""  # where its worth comes from
    spot: str = ""  # where in the room it is


@dataclass
class Room:
    name: str
    lines: list[Line] = field(default_factory=list)
    small: list[Line] = field(default_factory=list)  # worth too little to name

    @property
    def total(self) -> Decimal:
        return sum((line.counts for line in (*self.lines, *self.small) if line.counts is not None), Decimal(0))

    @property
    def small_total(self) -> Decimal:
        return sum((line.counts for line in self.small if line.counts is not None), Decimal(0))


def _about(item) -> list[str]:
    """What an insurer needs to tell which one it is."""
    # A bare number, such as of pages or players, says nothing here.
    named = [f for f in item.collection.fields if f.get("report") or f.get("column") and f["kind"] not in UNSAID]
    own = [", ".join(v) if isinstance(v, list) else v for v in (item.data.get(field["key"]) for field in named)]
    short = [str(value) for value in own if value and value != item.maker]
    found = [", ".join(str(part) for part in (item.maker, item.year, *short) if part)]
    if item.identifier:
        found.append(_("Number %(identifier)s") % {"identifier": item.identifier})
    if item.signed:
        found.append(_("Signed by %(people)s") % {"people": item.signed_by} if item.signed_by else _("Signed"))
    if item.condition:
        found.append(item.get_condition_display())
    if item.holds:
        found.append(_("In it: %(titles)s") % {"titles": ", ".join(item.holds)})
    return [text for text in found if text]


def _basis(item, day: Callable[[object], str]) -> str:
    if item.value is not None:
        return _("Own estimate, %(day)s") % {"day": day(item.valued_on)} if item.valued_on else _("Own estimate")
    if item.market:
        return f"{lookup.source_name(item.market.source)}, {day(timezone.localdate(item.market.found_at))}"
    return ""


def _line(item, by: str) -> Line:
    from django.utils.formats import date_format

    counts = item.worth if item.worth is not None else item.price
    trail = [place.name for place in item.where.trail] if item.where else []
    if by == "room":
        spot = " › ".join(trail[ROOMS:])
    else:
        spot = " › ".join(trail)
    return Line(item, counts, _about(item), _basis(item, lambda day: date_format(day, "j M Y")), spot)


def _heading(item, by: str) -> str:
    if by == "collection":
        return item.collection.name
    return " › ".join(place.name for place in item.where.trail[:ROOMS]) if item.where else ""


def _least(text: str) -> Decimal | None:
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    return value if value.is_finite() and value > 0 else None


def things(user, shelves: dict, family: bool) -> list[Item]:
    """What belongs in it, without what this person may not know."""
    items = shelve(Item.objects.filter(collection__in=shelves).select_related("owner"), shelves)
    private.withhold(user, *items)
    theirs = statistics.family_of(user) if family else {user.pk}
    items = [i for i in items if not i.withheld and (i.belongs_to is None or i.belongs_to.pk in theirs)]
    values.tell(user, *items)
    Places(user).tell(*items)
    return _in_boxes(items)


def _in_boxes(items) -> list[Item]:
    """What is in a box set was mostly bought with it. Without a price of its own it is named under its box, rather
    than as one more thing that nobody put a price on."""
    known = {item.pk: item for item in items}
    left = []
    for item in items:
        item.holds = []
    for item in sorted(items, key=lambda item: item.pk):
        if item.box_id in known and item.worth is None and item.price is None:
            known[item.box_id].holds.append(item.called)
        else:
            left.append(item)
    return left


def report(request):
    asked = request.GET
    everything = shelves_of(request.user)
    named = set(numbers(asked.getlist("in"))) & everything.keys()
    shelves = {pk: shelf for pk, shelf in everything.items() if not named or pk in named}
    by = "collection" if asked.get("by") == "collection" else "room"
    least = _least(asked.get("least", ""))
    items = things(request.user, shelves, "family" in asked)

    rooms = {}
    for item in items:
        name = _heading(item, by)
        room = rooms.setdefault(name, Room(name))
        line = _line(item, by)
        # What nobody put a price on is named all the same: it may well be worth something.
        (room.small if least and line.counts is not None and line.counts < least else room.lines).append(line)
    for room in rooms.values():
        room.lines.sort(key=lambda line: (line.counts is None, -(line.counts or 0), line.item.sort_title))
    # What has no place comes last.
    found = sorted(rooms.values(), key=lambda room: (not room.name, room.name.casefold()))

    worth = [item.worth for item in items if item.worth is not None]
    paid = [item.price for item in items if item.worth is None and item.price is not None]
    context = {
        "oldest": min((item.worth_on for item in items if item.worth_on), default=None),
        "rooms": found, "by": by, "least": asked.get("least", "") if least else "", "limit": least, "named": named,
        "photos": "plain" not in asked, "family": "family" in asked,
        "has_family": len(statistics.family_of(request.user)) > 1, "shelves": list(everything.values()),
        "total": len(items), "today": timezone.localdate(), "several": len({i.belongs_to for i in items}) > 1,
        "worth": sum(worth, Decimal(0)), "worth_of": len(worth), "paid": sum(paid, Decimal(0)), "paid_of": len(paid),
        "sum": sum(worth, Decimal(0)) + sum(paid, Decimal(0)), "unknown": len(items) - len(worth) - len(paid),
        "currency": siteconfig.get("currency"),
    }  # fmt: skip
    return render(request, "report.html", context)
