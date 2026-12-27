"""Coin books and stamp books: a place for each coin or stamp someone wants, filled by what they have."""

from itertools import groupby

from hoardstuff.plugins.features import Away, Bundle, Feature, Here, Shown, _, gettext_lazy, page

from .form import BookForm
from .laying import Laid, is_for_stamps, lay_out, name_of, new_from, show
from .places import design_for
from .printed import BOOKS, by_key


class CoinBooks(Feature):
    views = {"books": gettext_lazy("Books")}

    def takes(self, kind, data, about):
        if "printed" in data:
            data.pop("lines", None)
            return data if data["printed"] in by_key() else None
        return data if data.get("lines") else None

    def called(self, kind, name, data):
        return name_of(data, name)

    def begin(self, here):
        words = _("Start with a stamp book") if is_for_stamps(here) else _("Start with a coin book")
        return {here.view_address("books"): words}

    def view(self, here, key):
        books = sorted(here.bundles("book"), key=lambda book: book.n)  # as they were started
        return Shown("books.html", {"books": lay_out(here, books), "stamps": is_for_stamps(here)})

    # ---- one book

    @page("<n>/")
    def one(self, here: Here, n: int):
        book = here.bundle("book", n)
        [laid] = lay_out(here, [book])
        show(here, laid)
        self._offer(here, laid)
        beside = laid.of("beside")
        groups = [
            (_("Missing"), "missing", laid.of("missing")),
            (_("Newer than this book"), "new", [spot for spot in beside if spot.slot.guessed]),
            (_("Rare varieties and errors"), "beside", [spot for spot in beside if not spot.slot.guessed]),
            (_("Left out"), "left", laid.of("left")),
        ]
        context = {
            "book": book, "laid": laid, "listed": here.asked.get("show") == "missing",
            "groups": [group for group in groups if group[2]], "elsewhere": laid.of("elsewhere"),
            "stamps": is_for_stamps(here),
        }  # fmt: skip
        return Shown("book.html", context, laid.name, wide=True)

    def _offer(self, here: Here, laid: Laid) -> None:
        """Where someone goes to add what an empty place is for, or to wish for it."""
        for spot in laid.spots:
            if spot.here:
                continue
            new, label = new_from(here, laid, spot.slot), spot.slot.label
            spot.add = here.add_address(**new) if here.shelf.can_add else ""
            called = " ".join(filter(None, (new["title"], label if label not in new["title"] else "")))
            spot.wish = here.wish_address(called, new["maker"], new["year"])

    @page("<n>/count/", post=True)
    def count(self, here: Here, n: int):
        """Leaves one place out, or counts it again."""
        here.alone()
        book = here.bundle("book", n)
        known = {slot.key for slot in design_for(book, is_for_stamps(here)).slots}
        left_out = set(book.data.get("left_out", ())) & known
        if (leave := here.posted.get("leave")) in known:
            left_out.add(leave)
        left_out.discard(here.posted.get("again"))
        here.change(book, data=book.data | {"left_out": sorted(left_out)})
        return Away(f"{book.href}?show=missing")

    @page("<n>/delete/", post=True)
    def delete(self, here: Here, n: int):
        book = here.bundle("book", n, change=True)
        here.say(_("%(name)s is gone. What was in it is still in your collection.") % {"name": book})
        here.delete(book)
        return Away(here.view_address("books"))

    # ---- starting one

    @page("new/")
    def new(self, here: Here):
        """Which book to start: one of ours, or their own."""
        here.only_managers()
        stamps = is_for_stamps(here)
        if here.is_form:
            printed = by_key().get(here.posted.get("printed", ""))
            if printed is None or stamps:
                raise here.not_there()
            here.alone()
            there = (book for book in here.bundles("book") if book.data.get("printed") == printed.key)
            book = next(there, None) or here.start("book", printed.name, {"printed": printed.key})
            return Away(book.href)
        started = {book.data.get("printed"): book for book in here.bundles("book")}
        offered = [] if stamps else lay_out(here, BOOKS)
        for laid in offered:
            laid.book = started.get(laid.design.printed.key)
        groups = [(_(name), list(some)) for name, some in groupby(offered, key=lambda laid: laid.design.printed.group)]
        return Shown("start.html", {"groups": groups, "stamps": stamps}, _("Start a book"), wide=True)

    @page("own/")
    def own(self, here: Here):
        here.only_managers()
        return self._form(here, None)

    @page("<n>/edit/")
    def edit(self, here: Here, n: int):
        book = here.bundle("book", n, change=True)
        if book.data.get("printed"):
            raise here.not_there()
        return self._form(here, book)

    def _form(self, here: Here, book: Bundle | None):
        now = book.data | {"name": book.name} if book else {}
        form = BookForm(here.posted if here.is_form else None, now, stamps=is_for_stamps(here))
        if here.is_form and form.is_valid():
            said = dict(form.cleaned_data)
            name = said.pop("name")
            if book:
                here.change(book, name=name, data=book.data | said)
            else:
                book = here.start("book", name, said)
            here.say(_("Saved."))
            return Away(book.href)
        return Shown("form.html", {"form": form, "book": book}, book.name if book else _("Make your own book"))
