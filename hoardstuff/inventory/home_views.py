"""The first page: someone's shelves, and what is going on with their things, in the order they like.

It is made of parts. Each collection is one, and so are the SECTIONS. What a person arranged is in `User.home`:
`order` has the keys of the parts and `hidden` the ones to leave out. A part it doesn't know, such as a new
collection, comes last and shows."""

from dataclasses import dataclass
from datetime import timedelta

from django.contrib import messages
from django.db.models import Count
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff import mail
from hoardstuff.backups import schedule
from hoardstuff.groups.views import invitations_for
from hoardstuff.lending import loans
from hoardstuff.lending.views import news
from hoardstuff.plugins import Status
from hoardstuff.tracking.accounts import signs
from hoardstuff.tracking.models import Personal

from . import boxes, collecting, looks
from .models import HERE, Collection, Item
from .views import _collections, _offered

ON_SHELF = 60
FACING = 12  # things that show their cover in a section
LATELY = timedelta(days=30)

SECTIONS = {
    "going": (gettext_lazy("In progress"), gettext_lazy("What you are reading, watching or playing")),
    "lately": (gettext_lazy("Added lately"), gettext_lazy("What came in the last 30 days")),
    "loans": (gettext_lazy("On loan"), gettext_lazy("What you lent, and what you have from others")),
}


@dataclass
class Part:
    key: str
    shown: bool
    shelf: Collection | None = None  # None for a section

    @property
    def name(self):
        return self.shelf.name if self.shelf else SECTIONS[self.key][0]

    @property
    def about(self):
        return "" if self.shelf else SECTIONS[self.key][1]

    @property
    def wall_style(self) -> str:
        return looks.wall_style(self.shelf.wall) if self.shelf else ""


def _key(shelf) -> str:
    return f"shelf-{shelf.pk}"


def _parts(order, hidden, shelves) -> list[Part]:
    """Every part there is, in this order. The others follow as on a page that nobody arranged: the shelves by name,
    with what is on loan below them."""
    known = {"going": None, "lately": None} | {_key(shelf): shelf for shelf in shelves} | {"loans": None}
    keys = dict.fromkeys([key for key in order if key in known] + list(known))
    return [Part(key, key not in hidden, known[key]) for key in keys]


def _arranged(user, shelves) -> list[Part]:
    return _parts(user.home.get("order", ()), user.home.get("hidden", ()), shelves)


# ---- what is in each part


def _fill(shelves, user) -> None:
    held = Item.objects.filter(collection__in=[shelf.pk for shelf in shelves], box=None).order_by()
    totals = dict(held.values_list("collection_id").annotate(total=Count("pk")))
    for shelf in shelves:
        shelf.total = totals.get(shelf.pk, 0)
        shelf.role = shelf.role_of(user)
        shelf.wall_style = looks.wall_style(shelf.wall)
        shelf.shown = list(shelf.items.filter(box=None).order_by("sort_title", "pk")[:ON_SHELF])
        for item in shelf.shown:
            item.collection = shelf
    boxes.tell(*(item for shelf in shelves for item in shelf.shown))
    signs(user, shelves)


def _going(user, shelves: dict) -> list[Personal]:
    """What this person is in the middle of. It can be in a box."""
    here = {f"item__{name}": value for name, value in HERE.items()}
    found = Personal.objects.filter(user=user, status=Status.READING, item__collection__in=list(shelves), **here)
    found = list(found.select_related("item").order_by("-changed_at", "-pk")[:FACING])
    for one in found:
        one.item.collection = shelves[one.item.collection_id]
    return found


def _lately(shelves: dict) -> list[Item]:
    found = Item.objects.filter(collection__in=list(shelves), box=None, added_at__gte=timezone.now() - LATELY)
    found = list(found.order_by("-added_at", "-pk")[:ON_SHELF])
    for item in found:
        item.collection = shelves[item.collection_id]
    boxes.tell(*found)
    return found


def _on_loan(user, shelves: dict) -> list:
    """What is out and what they have from others, with what has to go back first in front."""
    lent, borrowed = loans.lent_by(user, shelves), loans.borrowed_by(user, shelves)
    for loan in lent:
        loan.seen = True
    for loan in borrowed:
        loan.mine = True
        if not loan.seen:
            loan.item.cover = ""  # they can't open the picture either
    found = {loan.pk: loan for loan in lent + borrowed}.values()
    return sorted(found, key=lambda loan: (loan.due_on is None, loan.due_on or loan.lent_on, loan.pk))[:FACING]


def home(request):
    user = request.user
    everything = list(_collections(user))
    off = collecting.turned_off(user)
    collected = [shelf for shelf in everything if shelf.type_id not in off]
    parts = _arranged(user, collected)
    shown = [part for part in parts if part.shown]
    _fill([part.shelf for part in shown if part.shelf], user)
    for part in shown:
        if part.key == "going":
            part.has = _going(user, {shelf.pk: shelf for shelf in collected})
        elif part.key == "lately":  # not from the shelves they left out
            part.has = _lately({one.shelf.pk: one.shelf for one in shown if one.shelf})
        elif part.key == "loans":  # what is out matters even if they turned its type off
            part.has = _on_loan(user, {shelf.pk: shelf for shelf in everything})
    context = {
        "parts": [part for part in shown if part.shelf or part.has],
        "left_out": [part.shelf for part in parts if part.shelf and not part.shown],
        "hidden": [shelf for shelf in everything if shelf.type_id in off],
        "invitations": invitations_for(user), "loan_news": news(user, everything),
        "unconfirmed": not user.email and mail.ready(),
    }  # fmt: skip
    if user.is_staff:
        context["backup_worry"] = schedule.worry()
    if not collected:
        context["types"] = _offered(user)
    return render(request, "home.html", context)


# ---- arranging it


def _moved(keys: list[str], move: str) -> str:
    """Moves a part one place, and gives its key. *move* is the direction and the key, such as "up:lately"."""
    way, _colon, key = move.partition(":")
    if key in keys:
        at = keys.index(key)
        to = max(0, at - 1) if way == "up" else at + 1
        keys.insert(to, keys.pop(at))
    return key


def arrange(request):
    """The parts in a list. Without scripts, a button that moves one brings the page back in the new order. Nothing
    is kept until someone saves."""
    user = request.user
    everything = list(_collections(user))
    off = collecting.turned_off(user)
    collected = [shelf for shelf in everything if shelf.type_id not in off]
    context = {}
    if "reset" in request.POST:
        user.home = {}
        user.save(update_fields=["home"])
        messages.success(request, _("Your home page is back to how it started."))
        return redirect("home_arrange")
    if request.method == "POST":
        keys, ticked = request.POST.getlist("part"), request.POST.getlist("show")
        if "move" in request.POST:
            way = request.POST["move"].partition(":")[0]
            context = {"moved": _moved(keys, request.POST["move"]), "way": way}
        parts = _parts(keys, set(keys) - set(ticked), collected)
        if "move" not in request.POST:
            # The collections of a type that is turned off aren't in the list, but keep what was said about them.
            away = {_key(shelf) for shelf in everything if shelf.type_id in off}
            order, hidden = (
                [part.key for part in parts] + [key for key in user.home.get("order", ()) if key in away],
                [part.key for part in parts if not part.shown]
                + [key for key in user.home.get("hidden", ()) if key in away],
            )
            user.home = {"order": order, "hidden": hidden}
            user.save(update_fields=["home"])
            messages.success(request, _("Your home page is arranged."))
            return redirect("home")
    else:
        parts = _arranged(user, collected)
    return render(request, "home_arrange.html", {"parts": parts, **context})
