"""Things and collections that someone removed. They wait in the bin for a while, or stay as sold, given away or lost.

`Item.objects`, a collection's `items` and `Collection.objects` leave all of these out, so nothing that lists, counts
or shares things has to think of them. Only this module writes the columns that say so."""

import logging
from datetime import date, timedelta
from decimal import Decimal
from itertools import batched

from django import forms
from django.db import transaction
from django.db.models import F, Q
from django.http import Http404
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext

from hoardstuff import jobs
from hoardstuff.together import held

from . import additions, boxes, copies, history, private
from .access import open_collection, shelve, shelves_of
from .models import JOINED, Collection, Item

log = logging.getLogger(__name__)
KEPT = timedelta(days=30)
BIN = "bin"


# ---- one thing or collection


def wait_as_joined(item: Item) -> None:
    """For a copy that is counted with another one from now on: see copies.join()."""
    item.write(gone=JOINED, gone_on=timezone.localdate())


def _in_it(thing):
    """What is in a box set, also when it was removed. What is in the bin already stays there as it is."""
    return Item.everything.filter(box=thing) if isinstance(thing, Item) else Item.objects.none()


@transaction.atomic
def put_in_bin(thing, *, by) -> None:
    """What is in a box set goes along, at the very same time: that tells it from what was removed before."""
    said = {"binned_at": timezone.now(), "binned_by": by}
    _in_it(thing).filter(binned_at=None).update(**said)
    thing.write(**said)


@transaction.atomic
def put_all_in_bin(items, *, by) -> None:
    """The same for many things at once, none of which is in there yet."""
    said = {"binned_at": timezone.now(), "binned_by": by}
    for some in batched((item.pk for item in items), 500, strict=False):
        Item.everything.filter(Q(pk__in=some) | Q(box__in=some), binned_at=None).update(**said)


@transaction.atomic
def take_all_out(items) -> None:
    """The opposite, for things that aren't in a box."""
    together = {}
    for item in items:
        together.setdefault(item.binned_at, []).append(item.pk)
    for when, numbers in together.items():
        for some in batched(numbers, 500, strict=False):
            there = Item.everything.filter(Q(pk__in=some) | Q(box__in=some), binned_at=when)
            there.update(binned_at=None, binned_by=None)


@transaction.atomic
def let_go(item: Item, how: str, *, on=None, to: str = "", got=None) -> None:
    """Marks it as sold, given away or lost. What is in a box set goes along, and something that goes by itself is no
    longer in its box."""
    _in_it(item).filter(binned_at=None).update(gone=how, gone_on=on, gone_to=to)
    alone = {"box": None} if item.box_id else {}
    item.write(gone=how, gone_on=on, gone_to=to, gone_for=got, **alone)


def was_gone(item: Item, how: str, *, on=None, to: str = "", got=None) -> None:
    """Notes how one went that comes back from an export. What was in its box then still is."""
    item.write(gone=how, gone_on=on, gone_to=to, gone_for=got)


@transaction.atomic
def put_back(thing) -> None:
    """Out of the bin, as it was: something that was sold is then sold again. Or else someone has it again."""
    if not thing.binned_at:
        let_go(thing, "")
        return
    here = {"binned_at": None, "binned_by": None}
    _in_it(thing).filter(binned_at=thing.binned_at).update(**here)
    thing.write(**here)
    if isinstance(thing, Item) and thing.box_id:
        # The box may have gone somewhere else in the meantime, be gone itself, or be in another one now.
        box = thing.box
        history.watch(box)
        if box.binned_at or box.gone != thing.gone or box.box_id:
            thing.write(box=None)
        elif thing.follow(box):
            thing.save()


@transaction.atomic
def as_it_was(item: Item, was: dict | None, *, by) -> None:
    """Undoes what the other functions did. *was* is what history.py kept as `removed`."""
    was = was or {}
    if item.binned_at and "bin" not in was:
        put_back(item)
    how, on, got = was.get("how", ""), was.get("on"), was.get("got")
    said = {"gone_on": on and date.fromisoformat(on), "gone_to": was.get("to", ""), "gone_for": got and Decimal(got)}
    if how != item.gone or how and any(getattr(item, name) != value for name, value in said.items()):
        let_go(item, how, on=said["gone_on"], to=said["gone_to"], got=said["gone_for"])
    if "bin" in was and not item.binned_at:
        put_in_bin(item, by=by)


@jobs.every(minutes=60)
def empty_bin() -> None:
    """Deletes what has waited long enough."""
    old = Q(binned_at__lt=timezone.now() - KEPT)
    for model in (Item, Collection):
        with transaction.atomic():
            found = list(held(model.everything.filter(old)).values_list("pk", flat=True))
            for some in batched(found, 500, strict=False):
                model.everything.filter(pk__in=some).delete()
        if total := len(found):
            log.info("deleted %s from the bin: %s", model._meta.verbose_name_plural, total)
    with transaction.atomic():
        for one in held(Item.joined.filter(gone_on__lt=timezone.localdate() - KEPT))[:500]:
            one.delete()


# ---- what someone sees of it


def until(thing):
    """When it is deleted for good."""
    return thing.binned_at + KEPT


class Removed:
    """What one person can see of what was removed: in the bin, what they may change, and of what was let go, what
    they may know the price of. Nobody else hears of it."""

    def __init__(self, user):
        self.user = user
        self.shelves = shelves_of(user)

    def _ready(self, items) -> list[Item]:
        items = shelve(items, self.shelves)
        for item in items:
            item.can_put_back = item.can_change(self.user)
            item.can_delete = may_delete(item, self.user)
        copies.tell_whose(self.user, *items)
        return items

    def binned(self) -> list[Item]:
        found = Item.everything.filter(collection__in=list(self.shelves), binned_at__isnull=False)
        found = found.exclude(box__binned_at=F("binned_at"))  # it went with its box
        found = found.select_related("owner", "binned_by").order_by("-binned_at", "sort_title", "pk")
        return [item for item in self._ready(found) if item.can_put_back]

    def let_go(self):
        found = Item.everything.filter(private.known_to(self.user, self.shelves.values()), binned_at=None)
        found = found.filter(collection__in=list(self.shelves), box=None).exclude(gone="").select_related("owner")
        return found.order_by("-gone_on", "sort_title", "pk")

    def shown(self, page) -> None:
        page.object_list = self._ready(page.object_list)

    def collections(self) -> list[Collection]:
        """Only their own: nobody else could have removed them, and nobody else can bring them back."""
        found = Collection.everything.filter(owner=self.user, binned_at__isnull=False).select_related("type")
        return list(found.order_by("-binned_at", "name", "pk"))


def open_removed(user, pk: int) -> Item:
    """A removed thing, for someone who may see it. Others are told it doesn't exist."""
    item = Item.everything.filter(pk=pk).select_related("owner").first()
    if item is None or not (item.binned_at or item.gone):
        raise Http404
    item.collection = open_collection(user, item.collection_id)
    if not (item.can_change(user) if item.binned_at else private.knows(item, user)):
        raise Http404
    return item


def may_delete(item: Item, user) -> bool:
    """For good, before its time is up. Like moving it, that is for its owner: a manager can only put it in the bin."""
    return bool(item.binned_at) and item.can_move(user)


# ---- asking why


class RemoveForm(forms.Form):
    """What happened to a thing. Also changes what was said about one that was let go already."""

    WHY = [
        (
            BIN,
            gettext_lazy("It shouldn't be here"),
            gettext_lazy("A mistake, say. It waits in the bin for %(days)s days."),
        ),
        (Item.Gone.SOLD, gettext_lazy("I sold it"), ""),
        (Item.Gone.GIVEN, gettext_lazy("I gave it away"), ""),
        (Item.Gone.LOST, gettext_lazy("It's lost"), gettext_lazy("Or broken, or thrown away.")),
    ]

    why = forms.ChoiceField(choices=[(value, label) for value, label, _ in WHY])
    count = forms.IntegerField(min_value=1, label=gettext_lazy("How many of them"))
    on = forms.DateField(
        required=False, label=gettext_lazy("When"), widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    )
    to = forms.CharField(required=False, max_length=120, label=gettext_lazy("Who has it now"))
    got = forms.DecimalField(
        required=False, min_value=0, max_digits=10, decimal_places=2, label=gettext_lazy("What you got for it"),
    )  # fmt: skip

    keep = forms.BooleanField(required=False, label=gettext_lazy("Keep what is in it, each on its own"))
    along = forms.BooleanField(required=False, label=gettext_lazy("What goes with it goes too"))

    def __init__(self, *args, item: Item, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.item, self.with_it = item, [] if item.gone else additions.that_go_along(item, user)
        self.initial = {
            "why": item.gone or BIN, "on": item.gone_on if item.gone else timezone.localdate(),
            "to": item.gone_to, "got": item.gone_for, "count": 1,
        }  # fmt: skip
        if item.gone or not (inside := item.contents.count()):
            del self.fields["keep"]
        else:
            self.fields["keep"].help_text = ngettext(
                "%(inside)s thing in this box. Without this, they go too.",
                "%(inside)s things in this box. Without this, they go too.",
                inside,
            ) % {"inside": inside}
        if self.with_it:
            self.fields["along"].help_text = ", ".join(one.called for one in self.with_it)
        else:
            del self.fields["along"]
        if item.gone or item.copies < 2 or item.box_id:
            del self.fields["count"]
        else:
            self.fields["count"].max_value = item.copies
            self.fields["count"].widget.attrs["max"] = item.copies
            self.fields["count"].help_text = _("You have %(copies)s that are the same.") % {"copies": item.copies}

    @property
    def reasons(self) -> list[dict]:
        chosen = self["why"].value()
        return [
            {"value": v, "label": label, "about": about and about % {"days": KEPT.days}, "on": v == chosen}
            for v, label, about in self.WHY
        ]

    def clean_count(self):
        if self.cleaned_data["count"] > self.item.copies:
            raise forms.ValidationError(_("There are only %(copies)s.") % {"copies": self.item.copies})
        return self.cleaned_data["count"]

    def clean_on(self):
        on = self.cleaned_data["on"]
        if on and on > timezone.localdate():
            raise forms.ValidationError(_("That day is still to come."))
        return on

    def clean(self):
        cleaned = super().clean()
        told = cleaned.get("to") or cleaned.get("got") is not None
        if cleaned.get("why") == BIN and told and not self.item.gone:
            # Said about a sale, which the bin would throw away.
            self.add_error(
                "why", _("Say whether you sold it, gave it away or lost it, or clear what you filled in below.")
            )
        return cleaned

    @transaction.atomic
    def save(self, *, by) -> Item:
        """Returns what was removed, which is a thing of its own when some copies stay."""
        said, item = self.cleaned_data, self.item
        if said.get("keep"):
            boxes.empty(item)
        if said.get("count", item.copies) < item.copies:
            item = copies.set_apart(item, by=by, count=said["count"]) or item
        along = self.with_it if said.get("along") and item.pk == self.item.pk else []
        history.watch(*along)
        for one in along:
            if said["why"] == BIN:
                put_in_bin(one, by=by)
            else:
                let_go(one, said["why"], on=said["on"], to=said["to"])
        if said["why"] == BIN:
            put_in_bin(item, by=by)
        else:
            let_go(item, said["why"], on=said["on"], to=said["to"], got=said["got"])
        return item
