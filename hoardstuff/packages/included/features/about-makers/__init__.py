"""About the makers: who wrote, played, directed or painted what people have, from Wikidata."""

from datetime import date, timedelta
from urllib.parse import quote

from hoardstuff.plugins.features import (
    Around,
    Feature,
    Shown,
    SourceError,
    Told,
    Work,
    _,
    gettext_lazy,
    names_in,
    today,
)

from .wikidata import TRADES, find

AHEAD = 7  # days of birthdays on the home page, today included
MOST = 12


def by_maker(told: Told) -> str:
    return told.maker


def key(kind: str, name: str) -> str:
    """What is known goes by the kind of thing too: a singer and a writer can have one name."""
    return f"{kind} {name}"


def day_of(text: str) -> date | None:
    try:
        return date.fromisoformat(text) if len(text) == 10 else None
    except ValueError:
        return None


def coming(born: date) -> date | None:
    """Their birthday, when it is today or within a few days."""
    for ahead in range(AHEAD):
        day = today() + timedelta(days=ahead)
        if (born.month, born.day) == (day.month, day.day):
            return day
    return None


def about(name: str, known: dict) -> dict:
    """What a page says of someone."""
    page, item = known.get("page", ""), known.get("item", "")
    born, died = known.get("born", ""), known.get("died", "")
    return {
        "name": name, "about": known.get("about", ""),
        "born": day_of(born), "born_in": born[:4], "died": day_of(died), "died_in": died[:4],
        "wikipedia": f"https://en.wikipedia.org/wiki/{quote(page.replace(' ', '_'))}" if page else "",
        "wikidata": f"https://www.wikidata.org/wiki/{quote(item)}" if item else "",
    }  # fmt: skip


class AboutMakers(Feature):
    home = gettext_lazy("Birthdays this week"), gettext_lazy("Of those who made what you have")

    def look_up(self, work: Work):
        """One name that makes trouble doesn't keep the rest waiting. Three in a row are the website's own trouble."""
        wrong = 0
        for kind in TRADES:
            makers = dict.fromkeys(name for maker in work.alike(by_maker, [kind]) for name in names_in(maker))
            names = {key(kind, name): name for name in makers}
            for one in work.due("maker", names):
                try:
                    found = find(work, names[one], kind)
                except SourceError:
                    wrong += 1
                    if wrong == 3:
                        raise
                    continue
                wrong = 0
                work.learn("maker", one, found)

    def on_things(self, around: Around, things):
        makers = {thing.n: names_in(thing.maker) for thing in things if thing.kind in TRADES}
        kinds = {thing.n: thing.kind for thing in things}
        known = around.learned("maker", {key(kinds[n], name) for n, names in makers.items() for name in names})
        found = {}
        for n, names in makers.items():
            people = [about(name, known[key(kinds[n], name)]) for name in names if key(kinds[n], name) in known]
            if people:
                title = people[0]["name"] if len(names) == 1 else _("Who made it")
                shown = {"people": people, "alone": len(names) == 1}
                found[n] = Shown("thing.html", shown, title, data={"makers": [_plain(one) for one in people]})
        return found

    def on_home(self, around: Around):
        made = {}  # by kind and name: the things, theirs first
        for kind in {shelf.kind for shelf in around.shelves} & TRADES.keys():
            for maker, some in around.alike(by_maker, [kind]).items():
                for name in names_in(maker):
                    made.setdefault((key(kind, name), name), []).extend(some)
        known = around.learned("maker", [one for one, _name in made])
        people = {}  # by who it is there, since a name can be spelled in more than one way
        for (one, name), some in made.items():
            born = day_of(known.get(one, {}).get("born", ""))
            if born and coming(born):
                people.setdefault((born, known[one].get("item")), []).append((name, some))
        rows = []
        for (born, _item), spelled in people.items():
            name = max(spelled, key=lambda one: len(one[1]))[0]
            things = {thing.n: thing for _name, some in spelled for thing in some}.values()
            first = min(things, key=lambda thing: (not thing.mine, thing.n)).n
            rows.append((coming(born), -len(things), name, born, first))
        rows = sorted(rows)[:MOST]
        things = around.known(row[4] for row in rows)
        people = [
            {"name": name, "born": born, "many": -many, "thing": things[n], "href": around.made_by_address(name)}
            for _day, many, name, born, n in rows
            if n in things
        ]
        if not people:
            return None
        data = [{"name": one["name"], "born": one["born"].isoformat(), "things": one["many"]} for one in people]
        return Shown("home.html", {"people": people}, data={"makers": data})


def _plain(one: dict) -> dict:
    """The same for other programs."""
    days = {name: one[name].isoformat() if one[name] else one[f"{name}_in"] for name in ("born", "died")}
    return {name: one[name] for name in ("name", "about", "wikipedia", "wikidata")} | days
