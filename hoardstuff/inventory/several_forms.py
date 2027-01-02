"""What someone fills in to change or remove several things at once."""

from django import forms
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff import extras
from hoardstuff.lists.keeping import open_lists
from hoardstuff.tracking.models import WORDS

from . import copies, details, places, removing, several
from .forms import YEARS, ListField, NewPlaceField
from .models import Item
from .places import Places

LEAVE = gettext_lazy("Leave as it is")
NOTHING = "-"  # in a list to pick from, for emptying it


class ChangeForm(forms.Form):
    """What to change. Whatever is left empty stays as it is on every thing."""

    def __init__(self, *args, things, user, empties=False, **kwargs):
        """With *empties*, every detail can be emptied, whether or not anything has it now."""
        super().__init__(*args, **kwargs)
        self.user, self.seen, self.empties = user, Places(user), empties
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
                offered = [(value, shown or field.choice(value)) for value, shown in options.items()]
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
        if (now or self.empties) and field.kind not in ("choice", "tick") and field.path != "copies":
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
