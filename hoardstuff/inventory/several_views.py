"""The pages for changing several things at once: tick them, then say what changes. several.py does the work.

What was ticked travels in the page as one field, not in the session, so that two tabs can't mix up their things."""

from django import forms
from django.contrib import messages
from django.http import QueryDict
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext
from django.views.decorators.http import require_POST

from hoardstuff import extras
from hoardstuff.asked import numbers
from hoardstuff.lists.keeping import Lists, open_lists, put, seen_by
from hoardstuff.tracking.models import WORDS

from . import copies, details, history, places, removing, several
from .access import shelve
from .finding import Found
from .forms import YEARS, ListField, NewPlaceField
from .models import Action, Item
from .places import Places
from .wording import said

SHOWN = 300  # things to tick on one page
LEAVE = gettext_lazy("Leave as it is")
NOTHING = "-"  # in a list to pick from, for emptying it


def _back(asked: QueryDict) -> str:
    """The page someone came from: a collection, a list, or a search."""
    for key, page in (("in", "collection"), ("list", "list")):
        if len(asked) == 1 and len(found := asked.getlist(key)) == 1 and found[0].isdecimal() and len(found[0]) < 19:
            return reverse(page, args=[found[0]])
    return f"{reverse('search')}?{asked.urlencode()}"


def pick(request):
    """Everything that a search finds, to tick. A collection and a list get here as a search for what is in them."""
    found = Found(request.user, request.GET)
    items = sorted(found.items, key=lambda item: (item.sort_title, item.pk))
    whole = Item.objects.select_related("box", "owner").in_bulk([item.pk for item in items[:SHOWN]])
    shown = [whole[item.pk] for item in items[:SHOWN] if item.pk in whole]
    places_seen = Places(request.user)
    for item in shown:
        item.collection = found.shelves[item.collection_id]
        item.theirs = not item.can_change(request.user)
        item.can_tell = item.theirs and not item.box_id and places_seen.can_tell(item)
    copies.tell_whose(request.user, *shown)
    asked = request.GET.copy()
    asked.pop("page", None)
    context = {
        "query": found.query, "items": shown, "total": len(items), "more": len(items) - len(shown),
        "chips": found.chips(found.choices()), "asked": asked.urlencode(), "back": _back(asked),
        "hidden": [(key, value) for key, values in asked.lists() if key != "q" for value in values],
        "most": several.MOST, "too_many": len(items) > several.MOST,
    }  # fmt: skip
    return render(request, "several.html", context)


class ChangeForm(forms.Form):
    """What to change. Whatever is left empty stays as it is on every thing."""

    def __init__(self, *args, things, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user, self.seen = user, Places(user)
        theirs = [thing for thing in things if thing.can_change(user)]
        shelves = several.collections_with(theirs)
        self.known = {field.path.replace("data.", "data_", 1): field for field in several.alike(shelves)}
        for name, field in self.known.items():
            self._ask(name, field, several.now(theirs, field))
        self.owners = {str(who.pk) if who else "everyone": who for who in several.owners_of(shelves, user)}
        if self.owners:
            names = [(key, str(who) if who else _("Everyone's")) for key, who in self.owners.items()]
            self.fields["owner"] = forms.ChoiceField(
                label=_("Whose it is"), required=False, choices=[("", LEAVE), *names]
            )
        self.tells = sum(not one.can_change(user) and not one.box_id and self.seen.can_tell(one) for one in things)
        if theirs or self.tells:
            self._ask_where()
        self.lists, self.there, self.has_lists = [], {}, extras.is_on("lists")
        if self.has_lists:
            self.lists, self.there = open_lists(user), several.lists_with(user, things)
            self.fields["list_in"] = forms.CharField(required=False, max_length=200)  # a label can be longer
        if self.there:
            offered = [(key, getattr(one, "label", str(one))) for key, one in self.there.items()]
            self.fields["list_out"] = forms.ChoiceField(
                label=_("Take them out of a list"), required=False, choices=[("", LEAVE), *offered]
            )
        said_of = {thing.collection.type.has.progress for thing in things}
        if len(said_of) == 1 and (words := WORDS.get(said_of.pop())):
            self.fields["status"] = forms.ChoiceField(
                label=_("How far you are"), required=False, help_text=_("Only you see this."),
                choices=[("", LEAVE), *words.items(), (NOTHING, _("Nothing"))],
            )  # fmt: skip

    def _ask(self, name: str, field, now: str) -> None:
        label, plain = several.label(field), {"label": several.label(field), "required": False}
        match field.kind:
            case "choice" | "tick":
                options = {"yes": _("Yes"), "no": _("No")} if field.kind == "tick" else dict.fromkeys(field.options)
                if field.path == "condition":
                    options = dict(Item.Condition.choices)
                offered = [(value, shown or said(value)) for value, shown in options.items()]
                if field.kind == "choice":
                    offered.append((NOTHING, _("Nothing")))
                made = forms.ChoiceField(choices=[("", LEAVE), *offered], **plain)
            case "number" if field.path == "year":
                made = forms.IntegerField(**plain, **YEARS)
            case "number" if field.path == "copies":
                made = forms.IntegerField(min_value=1, max_value=copies.MOST, **plain)
            case "number":
                made = forms.FloatField(widget=forms.NumberInput(attrs={"step": "any"}), **plain)
            case "money":
                made = forms.DecimalField(min_value=0, max_digits=10, decimal_places=2, **plain)
            case "date":
                made = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), **plain)
            case "list":
                made = ListField(max_length=2000, **plain)
            case "long":
                made = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}), **plain)
            case _:
                longest = {"series": 200, "signed_by": 200, "store": 120, "maker": 300}.get(field.path, 500)
                made = forms.CharField(max_length=longest, **plain)

        if now and field.kind != "long":
            made.help_text = _("Now: %(values)s") % {"values": now}
        if field.path in ("price", "value"):
            made.help_text = f"{_('For each of them, all its copies together.')} {made.help_text}".strip()
        self.fields[name] = made
        if field.kind in ("list", "long"):
            hows = [("add", _("Add this")), ("set", _("Only this, instead"))]
            hows += [("out", _("Take this out"))] if field.kind == "list" else []
            self.fields[f"how-{name}"] = forms.ChoiceField(
                choices=hows, required=False, label=_("What to do with it: %(label)s") % {"label": label}
            )
        if now and field.kind not in ("choice", "tick") and field.path != "copies":
            self.fields[f"empty-{name}"] = forms.BooleanField(
                required=False, label=_("Empty it"),
                widget=forms.CheckboxInput(attrs={"aria-label": _("Empty it: %(label)s") % {"label": label}}),
            )  # fmt: skip

    def _ask_where(self) -> None:
        kept = [(str(place.pk), place.path) for place in self.seen]
        holder = places.usual_holder(self.user)
        self.fields["place"] = forms.ChoiceField(
            label=_("Where it is"), required=False, choices=[("", LEAVE), *kept, (NOTHING, _("No place"))]
        )
        self.fields["place_new"] = NewPlaceField(
            label=_("A new place in there"),
            help_text=_("Such as Study > Shelf 2. Only you see it, unless the place above is your family's.")
            if holder == self.user
            else _("Such as Study > Shelf 2. Everyone in %(holder)s sees it, unless the place above is only yours.")
            % {"holder": holder},
        )

    def _rows(self, *parts: str) -> list[dict]:
        return [
            {
                "field": self[name],
                "how": self[f"how-{name}"] if f"how-{name}" in self.fields else None,
                "empty": self[f"empty-{name}"] if f"empty-{name}" in self.fields else None,
            }
            for name, field in self.known.items()
            if field.part in parts
        ]

    def yours(self) -> list[dict]:
        return self._rows("copy", "own")

    def what_it_is(self) -> list[dict]:
        return self._rows("thing", "details")

    def clean(self):
        cleaned = super().clean()
        for name in self.known:
            if cleaned.get(f"empty-{name}") and cleaned.get(name) not in (None, "", []):
                self.add_error(name, _("Fill it in or empty it, not both."))
        if cleaned.get("place") == NOTHING and cleaned.get("place_new"):
            self.add_error("place_new", _("Choose a place or no place, not both."))
        return cleaned

    def _new(self) -> list[several.New]:
        found = []
        for name, field in self.known.items():
            value, how = self.cleaned_data.get(name), "set"
            if field.kind == "tick":
                value = {"yes": True, "no": False}.get(value)
            elif self.cleaned_data.get(f"empty-{name}") or value == NOTHING and field.kind == "choice":
                found.append(several.New(field, None))
                continue
            if value in (None, "", []) and value is not False:
                continue
            if f"how-{name}" in self.fields:
                how = self.cleaned_data[f"how-{name}"] or "add"
            if field.path.startswith("data."):
                value = details.tidy(field, value)
                if value is None:
                    continue
            elif isinstance(value, str):
                value = value.replace("\r\n", "\n").strip()
            found.append(several.New(field, value, how))
        return found

    def changes(self) -> several.Changes:
        """Makes a new place if one is named."""
        cleaned = self.cleaned_data
        found = several.Changes(self._new())
        if cleaned.get("place") or cleaned.get("place_new"):
            found.put, found.place = True, self.seen.get(cleaned["place"])
            if cleaned["place_new"]:
                holder = places.usual_holder(self.user)
                found.place = places.from_text(cleaned["place_new"], holder, inside=found.place)
        if cleaned.get("owner"):
            found.give, found.owner = True, self.owners[cleaned["owner"]]
        return found


class RemoveSeveralForm(forms.Form):
    why = forms.ChoiceField(choices=[(value, label) for value, label, _ in removing.RemoveForm.WHY])
    on = forms.DateField(
        required=False, label=gettext_lazy("When"), widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    )
    to = forms.CharField(required=False, max_length=120, label=gettext_lazy("Who has them now"))

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("why") == removing.BIN and cleaned.get("to"):
            self.add_error(
                "why", _("Say whether you sold them, gave them away or lost them, or clear who has them now.")
            )
        return cleaned

    @property
    def reasons(self) -> list[dict]:
        labels = {
            removing.BIN: (_("They shouldn't be here"), _("A mistake, say. They wait in the bin for %(days)s days.")),
            Item.Gone.SOLD: (_("I sold them"), ""),
            Item.Gone.GIVEN: (_("I gave them away"), ""),
            Item.Gone.LOST: (_("They're lost"), _("Or broken, or thrown away.")),
        }
        chosen = self["why"].value()
        return [
            {"value": value, "label": label, "about": about and about % {"days": removing.KEPT.days},
             "on": value == chosen}
            for value, (label, about) in labels.items()
        ]  # fmt: skip


@require_POST
def change(request):
    """What to do with the ticked things, and doing it."""
    asked = QueryDict(request.POST.get("asked", ""))
    do = request.POST.get("do", "")
    if "items" in request.POST:
        wanted = numbers(request.POST["items"].split(","))
    elif "all" in request.POST:
        wanted = [item.pk for item in Found(request.user, asked).items]
    else:
        wanted = numbers(request.POST.getlist("item"))
    again = f"{reverse('several')}?{asked.urlencode()}"
    if len(wanted) > several.MOST:
        messages.error(request, _("That is more than %(most)s things. Narrow it down.") % {"most": several.MOST})
        return redirect(again)
    things = several.open_all(request.user, wanted)
    if not things:
        messages.error(request, _("Tick what to change."))
        return redirect(again)
    form = ChangeForm(request.POST if do == "change" else None, things=things, user=request.user)
    start = {"why": removing.BIN, "on": timezone.localdate()}
    leaving = RemoveSeveralForm(request.POST if do == "remove" else None, initial=start)
    if do == "change" and form.is_valid():
        if _change(request, form, things):
            return redirect(_back(asked))
    elif do == "remove" and leaving.is_valid():
        _remove(request, leaving.cleaned_data, things)
        return redirect(_back(asked))
    elif do == "move":
        with history.doing(request.user, Action.Kind.MOVE, *things) as doing:
            target, outcome = several.move(request.user, [t.pk for t in things], request.POST.get("to", ""))
        if target:
            done = ngettext(
                "%(total)s thing is in %(name)s now.", "%(total)s things are in %(name)s now.", outcome.changed
            )
            _tell(request, outcome, done, doing, name=target.name)
            return redirect(_back(asked))
        messages.error(request, _("Choose where to move them."))
    can = [thing for thing in things if thing.can_change(request.user)]
    context = {
        "things": things, "total": len(things), "can": len(can), "theirs": len(things) - len(can),
        "items": ",".join(str(thing.pk) for thing in things), "asked": asked.urlencode(), "again": again,
        "form": form, "leaving": leaving, "targets": several.targets_of(request.user, things),
        "takes_along": any(thing.collection.type.additions for thing in things),
        "boxes": any(thing.contents.all() for thing in can), "open": do,
    }  # fmt: skip
    return render(request, "several_change.html", context)


def _tell(request, outcome, done: str, doing, **values) -> None:
    if outcome.changed:
        history.tell(request, f"{done % {'total': outcome.changed, **values}} {outcome.rest}".strip(), doing)
    else:
        messages.error(request, f"{_('Nothing changed.')} {outcome.rest}".strip())


def _change(request, form: ChangeForm, things) -> bool:
    """Whether there was anything to do."""
    changes, cleaned, user = form.changes(), form.cleaned_data, request.user
    named, out, status = cleaned.get("list_in", "").strip(), cleaned.get("list_out"), cleaned.get("status")
    if not (changes or named or out or status):
        messages.error(request, _("Fill in what to change."))
        return False
    with history.doing(user, Action.Kind.EDIT, *(things if changes else ())) as doing:
        said = _do(form, things, changes, named, out, status, doing.beside)
    if said and doing.action:
        said[-1] = (*said[-1], doing)  # one button, for all of it
    for level, text, *done in said:
        history.tell(request, text, *(done or [None]), level=level)
    return True


def _do(form: ChangeForm, things, changes, named: str, out, status, beside) -> list[tuple]:
    """Does all that was asked for, and gives what there is to say about it."""
    user, says = form.user, []
    if changes:
        outcome = several.change(user, [thing.pk for thing in things], changes)
        done = ngettext("%(total)s thing changed.", "%(total)s things changed.", outcome.changed)
        if outcome.changed:
            says.append((messages.SUCCESS, f"{done % {'total': outcome.changed}} {outcome.rest}".strip()))
        else:
            says.append((messages.ERROR, f"{_('Nothing changed.')} {outcome.rest}".strip()))
    if named and (found := Lists(user, shared=True).named(named)):
        beside.watch_list(found, things)
        new = put(found, [thing.pk for thing in things], by=user)
        done = ngettext("%(new)s thing added to %(list)s.", "%(new)s things added to %(list)s.", new)
        says.append((messages.SUCCESS, done % {"new": new, "list": found} + seen_by(found, user)))
    if out:
        beside.watch_list(form.there[out], things)
        gone = several.take_out(user, form.there[out], things)
        done = ngettext("%(total)s thing is out of %(list)s.", "%(total)s things are out of %(list)s.", gone)
        says.append((messages.SUCCESS, done % {"total": gone, "list": form.there[out]}))
    if status:
        beside.watch_yours(things)
        noted = several.say_how_far(user, things, "" if status == NOTHING else status)
        done = ngettext(
            "How far you are is noted on %(total)s thing.", "How far you are is noted on %(total)s things.", noted
        )
        says.append((messages.SUCCESS, done % {"total": noted}))
    return says


def _remove(request, said: dict, things) -> None:
    with history.doing(request.user, Action.Kind.REMOVE, *things) as doing:
        outcome = several.remove(request.user, [t.pk for t in things], said["why"], on=said["on"], to=said["to"])
    if said["why"] == removing.BIN:
        done = ngettext(
            "%(total)s thing is in the bin for %(days)s days.", "%(total)s things are in the bin for %(days)s days.",
            outcome.changed,
        )  # fmt: skip
        _tell(request, outcome, done, doing, days=removing.KEPT.days)
    else:
        done = ngettext(
            "%(total)s thing is marked as %(gone)s.", "%(total)s things are marked as %(gone)s.", outcome.changed
        )
        _tell(request, outcome, done, doing, gone=Item.Gone(said["why"]).label.lower())


@require_POST
def put_back(request):
    """Puts back the ticked things of what was removed."""
    seen, back = removing.Removed(request.user), 0
    here = "let_go" if "let_go" in request.POST else "bin"
    wanted = numbers(request.POST.getlist("item"))[: several.MOST]
    found = Item.everything.filter(pk__in=wanted, collection__in=list(seen.shelves)).select_related("owner")
    things = shelve(found, seen.shelves)
    with history.doing(request.user, Action.Kind.BACK, *things) as doing:
        for thing in things:
            there = thing.binned_at if here == "bin" else thing.gone and not thing.binned_at
            if there and thing.can_change(request.user):
                removing.put_back(thing)
                back += 1
    if back:
        done = ngettext("%(total)s thing put back.", "%(total)s things put back.", back) % {"total": back}
        history.tell(request, done, doing)
    else:
        messages.error(request, _("Tick what to put back."))
    return redirect(here)
