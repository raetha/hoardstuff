"""Adding things by scanning them, whatever they are: HoardStuff works out which collection each belongs in.

When there is one answer to everything, a thing is in its collection at once, and the next can be scanned. It only asks
when someone has to choose, or has the thing already. Like scanning into a place (moving_views.py), every scan is a
form that answers with a page, and with static/scan.js the camera stays open and only the answer is loaded.

A thing without a barcode can be shown to the plugin that recognizes pictures. And what has no collection yet can wait
here (hoardstuff/scans) until there is one, or until an administrator has added the type that it needs."""

from dataclasses import dataclass, field
from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from hoardstuff import asked as given
from hoardstuff.accounts import guesses
from hoardstuff.accounts.access import admin_required
from hoardstuff.importing import filling
from hoardstuff.lookup import everywhere
from hoardstuff.market import catalog
from hoardstuff.scans import waiting
from hoardstuff.scans.models import Scan
from hoardstuff.seeing import naming

from . import (
    arrivals,
    collecting,
    copies,
    covers,
    history,
    identifiers,
    looking_up,
    looks,
    picture_views,
    tags,
    undoing,
)
from .access import open_collection, open_to_change, shelves_of
from .looking_up import may_scan
from .models import ADDS, Action, Item, Tag
from .places import Places

KEPT = 30  # things that were added, to undo
MOST = 6  # results to choose from. The collection's own page has the rest
PHOTOS = 60  # that one person can have looked at in a quarter of an hour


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
    scan: Scan | None = None  # a photo, or something that waited
    missing: list = field(default_factory=list)  # types that an administrator can add for it
    name: str = ""  # what it is, as far as anyone can tell
    can_wait: bool = False

    @property
    def then(self) -> str:
        """What a page needs to come back to this, once something was made or added."""
        return urlencode({"scan": self.scan.pk} if self.scan else {"q": self.code})


@may_scan
def scan_add(request):
    scan = _Scan(request)
    answer = None
    if request.method == "POST":
        answer = scan.answer(request.POST)
    elif code := request.GET.get("q", "").strip():
        answer = scan.scanned(code[: Tag.LONGEST], ask=True)  # only looking: nothing is added by opening a page
    elif "scan" in request.GET:
        answer = scan.again(given.number(request.GET["scan"]))
    if request.method == "POST" and answer.kind == "done" and "X-Fragment" not in request.headers:
        messages.success(request, answer.says)
        return redirect("scan_add")
    camera = next((shelf.type for shelf in scan.adding.values() if shelf.type.camera), None)
    context = {
        "answer": answer, "log": scan.log(), "going": scan.going(), "longest": Tag.LONGEST, "labels": True,
        "small": any(shelf.type.has.issues for shelf in scan.adding.values()), "kind": camera, "any": scan.adding,
        "waiting": waiting.of(request.user), "names": naming.can(), "could_name": request.user.is_staff,
    }  # fmt: skip
    return render(request, "_scanned_in.html" if "X-Fragment" in request.headers else "scan_add.html", context)


def scan_photo(request, pk):
    """The photo of something that someone scanned, for them alone."""
    return picture_views.send(get_object_or_404(Scan.objects.exclude(photo=""), pk=pk, person=request.user).photo)


@admin_required
@require_POST
def scan_refuse(request):
    """A type that people asked for stays away, at least for now."""
    waiting.refuse(request.POST.get("type", ""))
    messages.success(request, _("You don't see that any more, until someone asks again."))
    return redirect("home")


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
        if photo := self.request.FILES.get("photo"):
            return self.photographed(photo)
        if "ask" in asked or "keep" in asked:
            return self.wait(asked)
        if "drop" in asked:
            self.waits(given.number(asked["drop"])).delete()
            return Answer(_("It doesn't wait here any more."))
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
        missing = [] if fitting or start else catalog.missing_for(meant.kinds, meant.shop)
        if name:
            says = _("That barcode is sold as “%(product)s”.") % {"product": name}
        elif start or missing:
            says = _("Nobody knows that barcode, or you have no collection for it.")
        else:
            says = _("Nobody knows the barcode %(code)s.") % {"code": code}
            start = [] if self.adding else self.startable()
        return Answer(
            says, "ask", code=code, found=self.ready([meant.product], general) if general else [], shelves=general,
            likely=fitting, others=others, start=start, problems=meant.problems, missing=missing, name=name,
            can_wait=not fitting,
        )  # fmt: skip

    # ---- without a barcode

    def photographed(self, file) -> Answer:
        """A photo of the thing itself. It stays here while someone decides where it goes."""
        if not naming.can():
            return Answer(_("This server can't recognize photos. Scan or type a barcode."), "problem")
        if guesses.count(f"photo:{self.user.pk}") > PHOTOS:
            return Answer(_("That were many photos. Wait a few minutes."), "problem")
        if file.size > covers.MAX_BYTES:
            return Answer(_("This photo is too large."), "problem")
        try:
            photo = covers.read(file.read())
        except covers.BadPicture as exc:
            return Answer(_("This photo can't be used: %(why)s.") % {"why": exc}, "problem")
        name, photo = covers.keep(photo)
        return self.looked(Scan.objects.create(person=self.user, photo=name), photo)

    def looked(self, scan: Scan, photo) -> Answer:
        things = naming.what_is(photo)
        kinds, called = naming.kinds_of(things), naming.called(things)
        fitting = self.fitting(kinds)
        others = [shelf for shelf in self.adding.values() if shelf not in fitting]
        for shelf in (*fitting, *others):
            shelf.adding_href = f"{reverse('item_new', args=[shelf.pk])}?{urlencode({'scan': scan.pk})}"
            shelf.finds = not shelf.type.by_hand
        start = [] if fitting else self.startable(kinds)
        missing = [] if fitting or start else catalog.missing_for(kinds, things=things)
        if not (fitting or start or missing or self.adding):
            start = self.startable()
        if called:
            says = _("This looks like: %(things)s.") % {"things": called}
        else:
            says = _("It isn't clear what this is.")
        return Answer(
            says, "ask", scan=scan, likely=fitting, others=others, start=start, missing=missing, name=called,
            can_wait=not scan.kept,
        )  # fmt: skip

    # ---- what waits

    def waits(self, pk: int) -> Scan:
        return get_object_or_404(Scan, pk=pk, person=self.user)

    def again(self, pk: int) -> Answer:
        """Something that waited, or a photo after a collection was made for it."""
        scan = self.waits(pk)
        if not scan.photo:
            answer = self.scanned(scan.code, ask=True)
            answer.scan, answer.can_wait = scan, False
            return answer
        photo = covers.opened_as(scan.photo)
        if not photo or not naming.can():
            others = list(self.adding.values())
            for shelf in others:
                shelf.adding_href = f"{reverse('item_new', args=[shelf.pk])}?{urlencode({'scan': scan.pk})}"
            return Answer(scan.name or _("Where does it go?"), "ask", scan=scan, likely=others)
        return self.looked(scan, photo)

    def wait(self, asked) -> Answer:
        """Keeps it for later, and asks for the type it needs."""
        scan = self.waits(given.number(asked["scan"])) if asked.get("scan") else None
        code, name = identifiers.parse(asked.get("code", "")) or "", asked.get("name", "")
        if not scan and not code:
            raise PermissionDenied
        entry = catalog.entry(asked["ask"]) if "ask" in asked else None
        scan = waiting.keep(self.user, code=code, scan=scan, name=name)
        if entry and entry.is_type and not entry.on:
            waiting.ask(scan, entry)
            says = _("Whoever runs this server is asked for %(type)s. This waits below until then.")
            return Answer(says % {"type": entry.name})
        return Answer(_("It waits below until you go on with it."))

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

    def startable(self, kinds=None) -> list:
        """The types to start a collection of for these kinds of things, or all there are."""
        offered = [kind for kind in collecting.offered_to(self.user) if kind.builtin]
        return offered if kinds is None else [kind for kind in offered if kind.lookup in kinds]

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
        waiting.found_its_place(self.user, item)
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
