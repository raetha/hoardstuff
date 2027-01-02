"""Adding things by scanning them, whatever they are: HoardStuff works out which collection each belongs in.

When there is one answer to everything, a thing is in its collection at once, and the next can be scanned. It only asks
when someone has to choose, or has the thing already. Like scanning into a place (moving_views.py), every scan is a
form that answers with a page, and with static/scan.js the camera stays open and only the answer is loaded."""

from dataclasses import dataclass, field
from urllib.parse import urlencode

from django.contrib import messages
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _

from hoardstuff import asked as given
from hoardstuff.importing import filling
from hoardstuff.lookup import everywhere

from . import arrivals, collecting, copies, history, identifiers, looking_up, looks, tags, undoing
from .access import open_collection, open_to_change, shelves_of
from .looking_up import may_scan
from .models import ADDS, Action, Item, Tag
from .places import Places

KEPT = 30  # things that were added, to undo
MOST = 6  # results to choose from. The collection's own page has the rest


@dataclass
class Answer:
    says: str = ""
    kind: str = "done"  # or "problem", or "ask" when someone has to choose
    code: str = ""
    found: list = field(default_factory=list)  # results to choose from
    shelves: list = field(default_factory=list)  # where they can go
    here: list = field(default_factory=list)  # what someone has already
    places: list = field(default_factory=list)  # whose label this is
    likely: list = field(default_factory=list)  # where it most likely goes, when it has to be looked up there
    others: list = field(default_factory=list)  # every other collection it could go in
    start: list = field(default_factory=list)  # types to start a collection of
    problems: list = field(default_factory=list)
    unknown: bool = False  # a code that no product has


@may_scan
def scan_add(request):
    scan = _Scan(request)
    answer = None
    if request.method == "POST":
        answer = scan.answer(request.POST)
    elif code := request.GET.get("q", "").strip():
        answer = scan.scanned(code[: Tag.LONGEST], ask=True)  # only looking: nothing is added by opening a page
    if request.method == "POST" and answer.kind == "done" and "X-Fragment" not in request.headers:
        messages.success(request, answer.says)
        return redirect("scan_add")
    camera = next((shelf.type for shelf in scan.adding.values() if shelf.type.camera), None)
    context = {
        "answer": answer, "log": scan.log(), "going": scan.going(), "longest": Tag.LONGEST, "labels": True,
        "small": any(shelf.type.has.issues for shelf in scan.adding.values()), "kind": camera, "any": scan.adding,
    }  # fmt: skip
    return render(request, "_scanned_in.html" if "X-Fragment" in request.headers else "scan_add.html", context)


class _Scan:
    def __init__(self, request):
        self.request, self.user = request, request.user
        self.shelves = shelves_of(request.user)
        self.adding = {pk: shelf for pk, shelf in self.shelves.items() if shelf.role in ADDS}

    def answer(self, asked) -> Answer:
        if "undo" in asked:
            return self.undo(given.number(asked["undo"]))
        if "forget" in asked:
            going = self.request.session.get("scan-into", {})
            self.request.session["scan-into"] = {kind: pk for kind, pk in going.items() if kind != asked["forget"]}
            return Answer(_("You are asked again from now on."))
        if "more" in asked:
            return self.one_more(given.number(asked["more"]))
        if "put" in asked:
            return self.put(asked)
        if asked.get("picture"):
            return self.seen(asked)
        return self.scanned(asked.get("q", ""), again="again" in asked)

    # ---- what was scanned

    def scanned(self, text: str, *, again: bool = False, ask: bool = False) -> Answer:
        tag = tags.read(text)[: Tag.LONGEST]
        if not tag:
            return Answer(_("Scan or type a barcode."), "problem")
        spots, things = tags.holders(self.user, tag, self.shelves, Places(self.user))
        if spots:
            return Answer(_("That is the label of a place."), "ask", places=spots)
        if things:
            return Answer(_("That code is on something you have already."), "ask", here=self.told(things))
        code = identifiers.parse(tag)
        if not code:
            says = _("No product has the code %(code)s.") % {"code": tag}
            return Answer(says, "ask", code=tag, unknown=True)
        here, issues = tags.with_barcode(code, self.shelves)
        here = [] if issues else here
        if not again and (own := self.own(here)):
            return Answer(_("You have this already. Is it another copy?"), "ask", code=code, here=self.told(own))
        if not self.adding:
            return Answer(_("You have no collection to add it to."), "ask", code=code, start=self.startable([]))
        meant = everywhere.what_is(code, {shelf.type.lookup for shelf in self.adding.values()})
        return self.sorted_out(code, meant, here, again=again, ask=ask)

    def sorted_out(self, code: str, meant: everywhere.Meant, here: list, *, again: bool, ask: bool) -> Answer:
        kinds = [kind for kind in meant.kinds if kind in meant.results]
        fitting = self.fitting(kinds)
        if not fitting:
            return self.by_hand(code, meant)
        kind = kinds[0]
        result, shelf = meant.results[kind], self.only(kind) if len(kinds) == 1 else None
        best = everywhere.clear(result, kind)
        if best and shelf:
            copies.find(self.user, shelf, self.of_type(shelf), [best], self.whose(shelf))
            there = [one for one in [best.owned, *best.others] if one]
            own = [one for one in there if one.collection_id == shelf.pk or one.belongs_to in (self.user, None)]
            if own and not again:
                # Another edition's barcode, or one that was added without any.
                return Answer(_("You have this already. Is it another copy?"), "ask", code=code, here=self.told(own))
            if not ask:
                return self.add(best, shelf, also=here or best.others)
        return Answer(
            self.question(result, best, fitting), "ask", code=code,
            found=self.choices(kinds, meant, best if shelf else None), shelves=fitting,
            others=self.elsewhere(code, fitting), problems=meant.problems,
        )  # fmt: skip

    def question(self, result, best, fitting) -> str:
        if best:
            if len(fitting) > 1:
                return _("Where does it go?")
            return _("This goes in %(shelf)s.") % {"shelf": fitting[0].name}
        if result.product:
            return _("That barcode is sold as “%(product)s”. Which of these is it?") % {"product": result.product}
        return _("Which of these is it?")

    def choices(self, kinds: list[str], meant: everywhere.Meant, only) -> list:
        """The results to pick from, each with the collections it can go in."""
        found = []
        for kind in kinds:
            those = [only] if only else meant.results[kind].candidates[: MOST if len(kinds) == 1 else MOST // 2]
            found += self.ready(those, self.fitting([kind]))
        return found

    def ready(self, candidates, shelves) -> list:
        copies.find_anywhere(self.user, self.shelves, candidates)
        for found in candidates:
            found.into = shelves
            found.look = looks.of(Item(collection=shelves[0], title=found.title, maker=found.maker, data=found.data))
        return candidates

    def by_hand(self, code: str, meant: everywhere.Meant) -> Answer:
        """Nobody knows it well enough to add it at once, or there is no collection for what it is."""
        name = meant.product.title if meant.product else ""
        general = self.fitting(["barcode"]) if name else []
        fitting = self.fitting(meant.kinds)
        others = self.elsewhere(code, [*fitting, *general])  # which also says of each how to add it there
        for shelf in fitting:
            if shelf.type.by_hand and name:
                shelf.adding_href += f"&{urlencode({'title': name})}"
        start = [] if fitting else self.startable(meant.kinds)
        if name:
            says = _("That barcode is sold as “%(product)s”.") % {"product": name}
        elif start:
            says = _("Nobody knows that barcode, or you have no collection for it.")
        else:
            says = _("Nobody knows the barcode %(code)s.") % {"code": code}
        return Answer(
            says, "ask", code=code, found=self.ready([meant.product], general) if general else [], shelves=general,
            likely=fitting, others=others, start=start, problems=meant.problems,
        )  # fmt: skip

    def seen(self, asked) -> Answer:
        """A card that the camera knows by its picture."""
        shelf = next((shelf for shelf in self.adding.values() if shelf.type.camera), None)
        if not shelf:
            return Answer(_("You have no collection to add it to."), "problem")
        kind = shelf.type.lookup
        _words, result = looking_up.answer(asked, kind)
        if not result or not result.candidates:
            problems = result.problems if result else []
            return Answer(
                _("No card was recognized. Try again, or type its name in its collection."),
                "problem",
                problems=problems,
            )
        shelves = self.fitting([kind])
        copies.find(self.user, shelves[0], self.of_type(shelves[0]), result.candidates, self.whose(shelves[0]))
        looking_up.own_first(result)
        found = self.ready(result.candidates[: result.likeliest or MOST], shelves)
        says = _("Is it this one?") if len(found) == 1 else _("Which of these is it?")
        return Answer(says, "ask", found=found, shelves=shelves, problems=result.problems)

    # ---- where it goes

    def fitting(self, kinds) -> list:
        """The collections this person may add these kinds of things to. One that they chose for all comes alone."""
        found = []
        for kind in kinds:
            chosen = self.chosen(kind)
            found += [chosen] if chosen else [shelf for shelf in self.adding.values() if shelf.type.lookup == kind]
        return found

    def only(self, kind: str):
        found = self.fitting([kind])
        return found[0] if len(found) == 1 else None

    def chosen(self, kind: str):
        shelf = self.adding.get(self.request.session.get("scan-into", {}).get(kind))
        return shelf if shelf and shelf.type.lookup == kind else None

    def going(self) -> list[dict]:
        kinds = self.request.session.get("scan-into", {})
        return [{"kind": kind, "shelf": shelf} for kind in kinds if (shelf := self.chosen(kind))]

    def of_type(self, shelf) -> dict:
        return {pk: one for pk, one in self.shelves.items() if one.type_id == shelf.type_id}

    def elsewhere(self, code: str, without) -> list:
        there = {shelf.pk for shelf in without}
        return [shelf for shelf in looking_up.could_hold(self.shelves, code, "") if shelf.pk not in there]

    def startable(self, kinds) -> list:
        return [kind for kind in collecting.offered_to(self.user) if kind.builtin and kind.lookup in kinds]

    def whose(self, shelf):
        """Whose a thing is that this person adds: their own, unless the collection is everyone's."""
        return None if shelf.joint or len(shelf.people) == 1 else self.user

    def own(self, things) -> list:
        """Those that would be there twice: their own, and what is everyone's."""
        return [thing for thing in things if thing.belongs_to in (self.user, None)]

    def told(self, things) -> list:
        Places(self.user).tell(*things)
        copies.tell_whose(self.user, *things)
        for thing in things:
            thing.can_count = thing.can_change(self.user) and not thing.box_id and not copies.has_own_photo(thing)
        return things

    # ---- adding it

    def put(self, asked) -> Answer:
        number, _mark, into = asked["put"].partition(":")
        found = looking_up.unsigned(asked.get(f"candidate-{given.number(number)}", ""))
        shelf = open_collection(self.user, given.number(into), *ADDS)
        if "always" in asked:
            kinds = self.request.session.get("scan-into", {})
            self.request.session["scan-into"] = kinds | {shelf.type.lookup: shelf.pk}
        finish = asked.get(f"finish-{given.number(number)}", "")
        many = given.how_many(asked.get(f"copies-{given.number(number)}"), copies.MOST)
        return self.add(found, shelf, finish=finish if finish in found.finishes else "", many=many)

    def add(self, found, shelf, *, finish: str = "", many: int = 1, also=()) -> Answer:
        there, whose = None, self.whose(shelf)
        if found.finishes:
            there = copies.in_finish(self.user, shelf, found, finish, whose)
        elif shelf.type.has.one_card:
            copies.find(self.user, shelf, {}, [found], whose)
            there = found.owned if found.one_more else None
        if there:
            return self.one_more(there.pk, many)
        with history.doing(self.user, Action.Kind.ADD) as done:
            item = Item(collection=shelf, added_by=self.user, owner=whose)
            arrivals.take_in(item, found, finish=finish, copies=many)
        filling.complete_soon(item, found, by=self.user)
        self.note(item, done)
        says = _("%(called)s is in %(shelf)s now.") % {"called": item.called, "shelf": shelf.name}
        others = [one for one in also if one.belongs_to not in (self.user, None)]
        if others:
            has = _("%(person)s has it too, in %(place)s.")
            says += " " + has % {"person": others[0].belongs_to, "place": others[0].collection.name}
        return Answer(says)

    def one_more(self, pk: int, many: int = 1) -> Answer:
        thing = open_to_change(self.user, pk)
        if thing.box_id or copies.has_own_photo(thing):
            return Answer(_("That can't be counted. Add it separately."), "problem")
        with history.doing(self.user, Action.Kind.ADD, thing) as done:
            copies.count_more(thing, many)
        self.note(thing, done)
        says = _("That makes %(copies)s copies of %(title)s.")
        return Answer(says % {"copies": thing.copies, "title": thing.called})

    # ---- what was added, newest first, in the session: [thing, the action it was]

    def entries(self) -> list:
        return [entry for entry in self.request.session.get("scanned-in", []) if len(entry) == 2]

    def note(self, item, done) -> None:
        if done.action:
            self.request.session["scanned-in"] = [[item.pk, done.action.pk], *self.entries()][:KEPT]

    def undo(self, pk: int) -> Answer:
        entry = next((entry for entry in self.entries() if entry[1] == pk), None)
        action = Action.objects.filter(pk=pk, by=self.user).first() if entry else None
        if not action:
            return Answer(_("That can't be undone any more."), "problem")
        name = Item.everything.filter(pk=entry[0]).values_list("title", flat=True).first()
        outcome, _done = undoing.undo(self.user, list(action.changes.select_related("action")), action=action)
        if not outcome.changed:
            return Answer(f"{_("That can't be undone any more.")} {outcome.rest}".strip(), "problem")
        self.request.session["scanned-in"] = [other for other in self.entries() if other != entry]
        return Answer(_("Adding %(called)s is undone.") % {"called": name})

    def log(self) -> list[dict]:
        entries = self.entries()
        things = Item.objects.filter(pk__in=[pk for pk, _action in entries], collection__in=list(self.shelves))
        known = {}
        for thing in things:
            thing.collection = self.shelves[thing.collection_id]
            known[thing.pk] = thing
        return [{"item": known[pk], "action": action} for pk, action in entries if pk in known]
