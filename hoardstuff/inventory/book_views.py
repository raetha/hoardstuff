"""Coin books and stamp books: starting one, looking at it, and saying what has a place in it."""

from itertools import groupby
from urllib.parse import urlencode

from django import forms
from django.contrib import messages
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_POST

from hoardstuff.bundles import keeping as bundles
from hoardstuff.bundles.kinds import BOOK
from hoardstuff.bundles.models import Bundle

from . import looks, printed_books, slots
from .access import open_collection
from .models import ADDS, CHANGES_ALL


def _open(request, pk: int, *roles: str):
    shelf = open_collection(request.user, pk, *roles)
    if not shelf.type.has.places:
        raise Http404
    shelf.stamps = shelf.type.has.places == "stamps"
    return shelf


def _to_books(shelf):
    return redirect(f"{reverse('collection', args=[shelf.pk])}?view=books")


class BookForm(forms.Form):
    name = forms.CharField(label=gettext_lazy("Name"), max_length=Bundle.LONGEST)
    maker = forms.CharField(
        label=gettext_lazy("Country"), max_length=BOOK.keeps["maker"]["text"], required=False,
        help_text=gettext_lazy("Only things from there fill a place. Leave empty for any."),
    )  # fmt: skip
    face_value = forms.CharField(
        label=gettext_lazy("Face value"), max_length=BOOK.keeps["face_value"]["text"], required=False,
        help_text=gettext_lazy("Such as 1 cent. Leave empty for any."),
    )  # fmt: skip
    lines = forms.CharField(
        max_length=BOOK.keeps["lines"]["text"], widget=forms.Textarea(attrs={"rows": 10, "spellcheck": "false"})
    )

    def __init__(self, *args, stamps: bool, **kwargs):
        super().__init__(*args, **kwargs)
        self.stamps, lines = stamps, self.fields["lines"]
        if stamps:
            lines.label = _("Stamps with a place in it")
            lines.help_text = _(
                "One on each line: a catalogue number, a number and a name, or a year and a name, such as 1840 Penny "
                "Black. A row of numbers goes in one line, such as 1-40."
            )
        else:
            lines.label = _("Coins with a place in it")
            lines.help_text = _(
                "One on each line, such as 1909-S VDB. A row of years goes in one line, with its mint marks if it has "
                "any: 1950-1965, 1950-1965 P D, or 1999-today. Put a ? in front of a rarity, so that it doesn't count."
            )

    def clean_lines(self):
        lines = self.cleaned_data["lines"]
        if not slots.read(lines, stamps=self.stamps):
            raise forms.ValidationError(_("Give at least one."))
        return lines


def start(request, pk):
    """Which book to start: one of ours, or their own."""
    shelf = _open(request, pk, *CHANGES_ALL)
    if request.method == "POST":
        printed = printed_books.by_key().get(request.POST.get("printed", ""))
        if printed is None or shelf.stamps:
            raise Http404
        with transaction.atomic():
            type(shelf).objects.select_for_update().get(pk=pk)  # so that two clicks don't start two
            there = (one for one in bundles.of_kind(BOOK, shelf) if one.says("printed") == printed.key)
            book = next(there, None) or bundles.start(BOOK, shelf, printed.name, {"printed": printed.key})
        return redirect("book", pk, book.pk)
    started = {book.says("printed"): book for book in bundles.of_kind(BOOK, shelf)}
    offered = [] if shelf.stamps else slots.lay_out(request.user, shelf, printed_books.BOOKS)
    for laid in offered:
        laid.printed = laid.design.printed
        laid.started = started.get(laid.printed.key)
    groups = [(_(name), list(some)) for name, some in groupby(offered, key=lambda laid: laid.printed.group)]
    context = {"shelf": shelf, "groups": groups, "wall_style": looks.wall_style(shelf.wall)}
    return render(request, "book_start.html", context)


def edit(request, pk, book=None):
    """A book of one's own: what it is called, and what has a place in it."""
    shelf = _open(request, pk, *CHANGES_ALL)
    row = get_object_or_404(bundles.of_kind(BOOK, shelf), pk=book) if book else None
    if row and row.says("printed"):
        raise Http404
    name = row.name if row else ""
    form = BookForm(request.POST or None, initial=row and row.data | {"name": name}, stamps=shelf.stamps)
    if request.method == "POST" and form.is_valid():
        said = dict(form.cleaned_data)
        called = said.pop("name")
        if row:
            bundles.change(row, name=called, data=row.data | said)
        else:
            row = bundles.start(BOOK, shelf, called, said)
        messages.success(request, _("Saved."))
        return redirect("book", pk, row.pk)
    return render(request, "book_form.html", {"form": form, "shelf": shelf, "book": row, "name": name})


def _new(shelf, laid, slot) -> dict:
    """What is known of a coin or stamp that isn't there yet."""
    design = laid.design
    if slot.title and slot.title != slot.face_value:
        title = f"{design.coin}: {slot.title}" if design.printed and design.coin else slot.title
    else:
        title = design.coin or " ".join(filter(None, (slot.face_value, slot.maker))) or laid.name
    if shelf.stamps and not slot.title:
        title = f"{laid.name} {slot.number}".strip()
    return {
        "title": title, "maker": slot.maker or design.maker, "year": slot.year,
        "data.face_value": slot.face_value or design.face_value,
        "data.mint_mark": slot.mint or ("P" if slot.marked else ""),
        "data.variety": slot.variety, "data.catalogue_number": slot.number,
    }  # fmt: skip


def one(request, pk, book):
    shelf = _open(request, pk)
    row = get_object_or_404(bundles.of_kind(BOOK, shelf), pk=book)
    row.collection = shelf
    [laid] = slots.lay_out(request.user, shelf, [row])
    slots.show(request.user, shelf, laid)
    can_add = shelf.role in ADDS
    for spot in laid.layout.spots:
        spot.item = next(iter([*spot.items, *spot.others]), None)
        if spot.items:
            continue
        new = {name: value for name, value in _new(shelf, laid, spot.slot).items() if value}
        spot.add = f"{reverse('item_new', args=[pk])}?{urlencode(new)}" if can_add else ""
        called = " ".join(filter(None, (new["title"], spot.slot.label if spot.slot.label not in new["title"] else "")))
        wish = {"title": called, "maker": new.get("maker"), "year": new.get("year"), "type": shelf.type.slug}
        spot.wish = f"{reverse('wish_start')}?{urlencode({name: value for name, value in wish.items() if value})}"
    layout = laid.layout
    groups = [
        (_("Missing"), "missing", layout.of("missing")),
        (_("Newer than this book"), "new", [spot for spot in layout.of("beside") if spot.slot.guessed]),
        (_("Rare varieties and errors"), "beside", [spot for spot in layout.of("beside") if not spot.slot.guessed]),
        (_("Left out"), "left", layout.of("left")),
    ]
    context = {
        "shelf": shelf, "book": row, "laid": laid, "layout": layout, "can_add": can_add,
        "can_change": shelf.role in CHANGES_ALL, "listed": request.GET.get("show") == "missing",
        "groups": [group for group in groups if group[2]], "wall_style": looks.wall_style(shelf.wall),
        "elsewhere": layout.of("elsewhere"),
    }  # fmt: skip
    return render(request, "book.html", context)


@require_POST
def count(request, pk, book):
    """Leaves one place out, or counts it again."""
    shelf = _open(request, pk, *ADDS)
    with transaction.atomic():
        row = get_object_or_404(bundles.of_kind(BOOK, shelf).select_for_update(), pk=book)
        row.collection = shelf
        known = {slot.key for slot in slots.design(row).slots}
        left_out = set(row.data.get("left_out", ())) & known
        if (leave := request.POST.get("leave")) in known:
            left_out.add(leave)
        left_out.discard(request.POST.get("again"))
        bundles.change(row, data=row.data | {"left_out": sorted(left_out)})
    return redirect(f"{reverse('book', args=[pk, book])}?show=missing")


@require_POST
def delete(request, pk, book):
    shelf = _open(request, pk, *CHANGES_ALL)
    row = get_object_or_404(bundles.of_kind(BOOK, shelf), pk=book)
    name = str(row)
    row.delete()
    messages.success(request, _("%(name)s is gone. What was in it is still in your collection.") % {"name": name})
    return _to_books(shelf)
