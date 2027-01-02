"""Round years: what is 25, 50, 75 or 100 years old this year."""

from itertools import chain, zip_longest

from hoardstuff.plugins.features import Around, Feature, Shown, Told, _, gettext_lazy, ngettext, today

STEP = 25  # years. With every 10 it would be half of what people have
MOST = 12  # on the home page


def by_work(told: Told) -> tuple:
    """Two copies of the same are one."""
    return told.year, told.title.casefold(), told.maker.casefold()


def age(year: int | None) -> int:
    """How many years ago that was, when it is a round number, and otherwise nothing."""
    years = today().year - year if year else 0
    return years if years > 0 and years % STEP == 0 else 0


def in_words(years: int) -> str:
    return ngettext("%(years)s year", "%(years)s years", years) % {"years": years}


class RoundYears(Feature):
    home = gettext_lazy("Round years"), gettext_lazy("What turns 25, 50, 75 or 100 this year")

    def on_things(self, around, things):
        found = {}
        for thing in things:
            if years := age(thing.year):
                shown = {"year": thing.year, "years": years}
                found[thing.n] = Shown("thing.html", shown, _("Round years"), data=shown)
        return found

    def on_home(self, around: Around):
        kinds = []
        for kind in sorted({shelf.kind for shelf in around.shelves}):
            works = [(age(key[0]), key[1], some) for key, some in around.alike(by_work, [kind]).items() if age(key[0])]
            works.sort(key=lambda work: (-work[0], work[1]))
            # Of several copies, theirs goes before someone else's.
            kinds.append([(years, min(some, key=lambda one: (not one.mine, one.n)).n) for years, _title, some in works])
        total = sum(len(works) for works in kinds)
        if not total:
            return None
        # One of each kind in turn, so that a thousand cards of one year leave room for the rest.
        picked = [work for work in chain.from_iterable(zip_longest(*kinds)) if work][:MOST]
        known = around.known(n for _years, n in picked)
        picked.sort(key=lambda work: -work[0])
        rows = [(known[n], in_words(years), years) for years, n in picked if n in known]
        data = {"total": total, "things": [{"id": thing.n, "title": thing.called, "years": n} for thing, _w, n in rows]}
        return Shown("home.html", {"rows": rows, "more": total - len(rows)}, data=data)
