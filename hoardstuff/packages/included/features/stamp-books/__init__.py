"""Stamp books: a place for each stamp someone wants, filled by what they have."""

from hoardstuff.plugins.features import Away, Bundle, Feature, Here, Shown, _, gettext_lazy, page

from .form import BookForm
from .laying import Laid, lay_out, new_from, show
from .places import design_for


class StampBooks(Feature):
    views = {"books": gettext_lazy("Books")}

    def takes(self, kind, data, about):
        return data if data.get("lines") else None

    def begin(self, here):
        return {here.view_address("books"): _("Start with a stamp book")}

    def view(self, here, key):
        books = sorted(here.bundles("book"), key=lambda book: book.n)  # as they were started
        return Shown("books.html", {"books": lay_out(here, books)})

    @page("<n>/")
    def one(self, here: Here, n: int):
        book = here.bundle("book", n)
        [laid] = lay_out(here, [book])
        show(here, laid)
        self._offer(here, laid)
        groups = [
            (_("Missing"), "missing", laid.of("missing")),
            (_("Rare varieties and errors"), "beside", laid.of("beside")),
            (_("Left out"), "left", laid.of("left")),
        ]
        context = {
            "book": book, "laid": laid, "listed": here.asked.get("show") == "missing",
            "groups": [group for group in groups if group[2]], "elsewhere": laid.of("elsewhere"),
        }  # fmt: skip
        return Shown("book.html", context, book.name, wide=True)

    def _offer(self, here: Here, laid: Laid) -> None:
        """Where someone goes to add what an empty place is for, or to wish for it."""
        for spot in laid.spots:
            if spot.here:
                continue
            new, label = new_from(laid, spot.slot), spot.slot.label
            spot.add = here.add_address(**new) if here.shelf.can_add else ""
            called = " ".join(filter(None, (new["title"], label if label not in new["title"] else "")))
            spot.wish = here.wish_address(called, new["maker"], new["year"])

    @page("<n>/count/", post=True)
    def count(self, here: Here, n: int):
        """Leaves one place out, or counts it again."""
        here.alone()
        book = here.bundle("book", n)
        known = {slot.key for slot in design_for(book).slots}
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

    @page("new/")
    def new(self, here: Here):
        here.only_managers()
        return self._form(here, None)

    @page("<n>/edit/")
    def edit(self, here: Here, n: int):
        return self._form(here, here.bundle("book", n, change=True))

    def _form(self, here: Here, book: Bundle | None):
        now = book.data | {"name": book.name} if book else {}
        form = BookForm(here.posted if here.is_form else None, initial=now)
        if here.is_form and form.is_valid():
            said = dict(form.cleaned_data)
            name = said.pop("name")
            if book:
                here.change(book, name=name, data=book.data | said)
            else:
                book = here.start("book", name, said)
            here.say(_("Saved."))
            return Away(book.href)
        return Shown("form.html", {"form": form, "book": book}, book.name if book else _("Start a stamp book"))
