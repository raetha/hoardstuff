from itertools import zip_longest

from django import forms
from django.core.validators import MinValueValidator
from django.utils import timezone
from django.utils.text import Truncator, slugify
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff import extras, lookup, packages, siteconfig
from hoardstuff.accounts.models import User
from hoardstuff.as_opened import AsOpened
from hoardstuff.groups.models import Group

from . import amazon, artwork, covers, cropping, details, looks, places, private, seasons, sections, spines
from .collecting import free_slug
from .models import Collection, CollectionType, Item, Membership, PersonalType, Place
from .wording import said

YEARS = {"min_value": 1, "max_value": 2999}


def _choose(field, choices) -> forms.ChoiceField:
    """The same field as a list to pick from."""
    return forms.ChoiceField(label=field.label, help_text=field.help_text, choices=choices, required=False)


class CollectionForm(AsOpened, forms.ModelForm):
    class Meta:
        model = Collection
        fields = ["name", "type", "wall", "view", "sections", "joint", "not_for_lending"]
        labels = {
            "name": gettext_lazy("Name"),
            "type": gettext_lazy("What's in it"),
            "wall": gettext_lazy("Wall colour"),
            "joint": gettext_lazy("It belongs to all of us"),
            "not_for_lending": gettext_lazy("Not for lending"),
            "view": gettext_lazy("Opens as"),
            "sections": gettext_lazy("Divided by"),
        }
        help_texts = {
            "view": gettext_lazy("Each person can still pick another view."),
            "sections": gettext_lazy(
                "With more than one of these in it, the collection opens with a choice between them."
            ),
            "joint": gettext_lazy("Things in it are everyone's, unless they have someone's name on them."),
            "not_for_lending": gettext_lazy(
                "Nobody can ask to borrow things in it. You can still note who has something."
            ),
        }
        widgets = {"wall": forms.RadioSelect}

    def __init__(self, *args, kinds=(), groups=(), **kwargs):
        """*kinds* are the types to pick from. *groups* are the ones to share it with."""
        super().__init__(*args, **kwargs)
        self.fields["type"].queryset = CollectionType.objects.filter(pk__in=[kind.pk for kind in kinds])
        self.fields["type"].choices = [(kind.pk, said(kind.name, kind)) for kind in kinds]
        self.fields["wall"].choices = Collection._meta.get_field("wall").choices
        if self.instance.pk:
            # Items hold their type's fields, so a collection keeps the type it started with.
            del self.fields["type"]
            kind = self.instance.type
            called = looks.views_of(kind)
            usual = called[kind.usual_view]
            own = _("As usual for this type: %(usual)s")
            views = [("", own % {"usual": usual}), *((view, called[view]) for view in CollectionType.View.values)]
            self.fields["view"].choices = views
            by = dict(sections.ways(kind, self.instance.fields))
            usual = by.get(kind.sections, _("Nothing"))
            by = [("", own % {"usual": usual}), (sections.NOTHING, _("Nothing")), *by.items()]
            self.fields["sections"] = _choose(self.fields["sections"], by)
            if not extras.is_on("loans"):
                del self.fields["not_for_lending"]
        else:
            del self.fields["view"], self.fields["sections"]
            del self.fields["joint"], self.fields["not_for_lending"]
            if groups:
                self.groups = {str(group.pk): group for group in groups}
                self.fields["group"] = forms.ChoiceField(
                    label=_("Who it's for"), required=False, choices=[("", _("Only me")), *self.groups.items()]
                )

    def share(self) -> None:
        """Shares a new collection with the group picked for it. A family's belongs to all of them."""
        group = self.groups[self.cleaned_data["group"]] if self.cleaned_data.get("group") else None
        if group:
            self.instance.memberships.create(group=group, role=Membership.Role.MEMBER)
            self.instance.joint = group.is_family
            self.instance.save(update_fields=["joint"])


class ShareForm(forms.Form):
    """Shares with one group or one person: "g3" or "u12"."""

    who = forms.ChoiceField(label=gettext_lazy("Person or group"))
    role = forms.ChoiceField(choices=Membership.Role, label=gettext_lazy("What they can do"))

    def __init__(self, *args, collection, **kwargs):
        super().__init__(*args, **kwargs)
        shares = list(collection.memberships.all())
        shared = [s.group_id for s in shares if s.group_id]
        groups = Group.objects.filter(people__user=collection.owner_id).exclude(pk__in=shared)
        taken = [collection.owner_id, *(s.user_id for s in shares if s.user_id)]
        people = self.whom(collection.owner).exclude(pk__in=taken).order_by("name")
        self.found = {f"g{group.pk}": group for group in groups} | {f"u{person.pk}": person for person in people}
        halves = ((_("Groups"), "g"), (_("People"), "u"))
        offered = [(name, [(k, str(v)) for k, v in self.found.items() if k[0] == letter]) for name, letter in halves]
        self.fields["who"].choices = [("", _("Choose who")), *(half for half in offered if half[1])]

    @staticmethod
    def whom(owner):
        return User.objects.to_pick(owner)

    def save(self, collection) -> str:
        who = self.found[self.cleaned_data["who"]]
        target = {"group": who} if isinstance(who, Group) else {"user": who}
        collection.memberships.update_or_create(**target, defaults={"role": self.cleaned_data["role"]})
        return str(who)


class ListField(forms.CharField):
    """Several short values, typed with commas between them."""

    def prepare_value(self, value):
        return ", ".join(value) if isinstance(value, list) else value

    def to_python(self, value):
        if isinstance(value, list):  # from a program, where one can have a comma in it
            return list(dict.fromkeys(text for one in value if (text := " ".join(str(one).split()))))
        return details.split(super().to_python(value))


class SeasonsField(forms.CharField):
    """The seasons of a series: "1-3, 5"."""

    def prepare_value(self, value):
        return seasons.shown(value).replace("–", "-").replace(" and ", ", ") if isinstance(value, list) else value

    def to_python(self, value):
        try:
            return seasons.parse(value if isinstance(value, list) else super().to_python(value))
        except seasons.BadSeasons as exc:
            raise forms.ValidationError(_("Give the numbers, such as 2, or 1-3, 5.")) from exc


class PlaceField(forms.TypedChoiceField):
    """One of the places someone sees, or none."""

    def __init__(self, seen: places.Places, *, empty: str, but=(), **kwargs):
        offered = [("", empty), *((place.pk, place.path) for place in seen if place not in but)]
        super().__init__(choices=offered, coerce=seen.get, empty_value=None, required=False, **kwargs)


class NewPlaceField(forms.CharField):
    """A place typed out: "Study > Shelf 2"."""

    def __init__(self, **kwargs):
        super().__init__(required=False, max_length=300, **kwargs)

    def clean(self, value):
        value = super().clean(value)
        try:
            places.split(value)
        except places.BadPlace as exc:
            raise forms.ValidationError(str(exc)) from exc
        return value


def _read_picture(upload):
    if upload.size > covers.MAX_BYTES:
        raise forms.ValidationError(_("That picture is larger than 12 MB."))
    try:
        return covers.read(upload.read())
    except covers.BadPicture as exc:
        raise forms.ValidationError(_("This picture can't be used: %(why)s.") % {"why": exc}) from exc


class PictureForm(forms.Form):
    picture = forms.FileField()
    caption = forms.CharField(max_length=120, required=False)

    def clean_picture(self):
        return _read_picture(self.cleaned_data["picture"])


class CopyPhotoForm(forms.Form):
    """A photo of someone's own copy of a card, and where the card is in it, as far as the page found that."""

    SIDES = [("front", gettext_lazy("The front")), ("back", gettext_lazy("The back"))]
    ONE, ALL = "one", "all"
    CORNERS = ("one", "two", "three", "four")

    picture = forms.FileField()
    side = forms.ChoiceField(choices=SIDES, initial="front", widget=forms.RadioSelect)
    which = forms.ChoiceField(
        choices=[(ONE, gettext_lazy("One of them")), (ALL, gettext_lazy("All of them"))],
        initial=ONE, required=False, widget=forms.RadioSelect,
    )  # fmt: skip

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in self.CORNERS:
            for axis in "xy":
                self.fields[f"{name}_{axis}"] = forms.FloatField(
                    min_value=0, max_value=100, required=False, widget=forms.HiddenInput
                )

    def clean_picture(self):
        return _read_picture(self.cleaned_data["picture"])

    @property
    def corners(self) -> list[tuple[float, float]]:
        """In percent. Empty when the page didn't look for them."""
        found = [(self.cleaned_data.get(f"{name}_x"), self.cleaned_data.get(f"{name}_y")) for name in self.CORNERS]
        return [] if any(place is None for corner in found for place in corner) else found


class CutForm(forms.Form):
    """The four corners of the spine in a picture, in percent from its left and its top."""

    CORNERS = [
        ("one", gettext_lazy("Top left corner")), ("two", gettext_lazy("Top right corner")),
        ("three", gettext_lazy("Bottom right corner")), ("four", gettext_lazy("Bottom left corner")),
    ]  # fmt: skip
    over = forms.BooleanField(label=gettext_lazy("Turn it upside down"), required=False)

    def __init__(self, *args, picture=None, corners=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.picture = picture
        for i, (name, _label) in enumerate(self.CORNERS):
            for axis, label in enumerate((gettext_lazy("From the left"), gettext_lazy("From the top"))):
                self.fields[f"{name}_{'xy'[axis]}"] = forms.FloatField(
                    label=label, min_value=0, max_value=100, initial=round(corners[i][axis], 1) if corners else None,
                    widget=forms.NumberInput(attrs={"step": 0.1, "autocomplete": "off", "inputmode": "decimal"}),
                )  # fmt: skip

    @property
    def corners(self):
        return [{"label": label, "fields": [self[f"{name}_x"], self[f"{name}_y"]]} for name, label in self.CORNERS]

    @property
    def outline(self) -> str:
        """The corners for the drawing over the picture, or nothing while they aren't all there."""
        if self.is_bound and any(name != "over" for name in self.errors if name in self.fields):
            return ""
        return " ".join(",".join(str(float(field.value())) for field in corner["fields"]) for corner in self.corners)

    def clean(self):
        given = super().clean()
        if self.errors:
            return given
        corners = [(given[f"{name}_x"], given[f"{name}_y"]) for name, _label in self.CORNERS]
        try:
            self.part = self.cut(corners)
        except covers.BadPicture as exc:
            raise forms.ValidationError(_("This part can't be used: %(why)s.") % {"why": exc}) from exc
        return given

    def cut(self, corners):
        return spines.straighten(self.picture, corners, over=self.cleaned_data["over"])


class ArtCutForm(CutForm):
    """The same for art, or for its frame. It stays the way up that it is."""

    over = None

    def cut(self, corners):
        self.is_whole = artwork.is_whole(corners)
        return self.picture if self.is_whole else cropping.flat(self.picture, corners)


class ItemForm(AsOpened, forms.ModelForm):
    """The fields every item has, plus the ones its collection adds."""

    not_compared = ("place_new",)
    cover_file = forms.FileField(
        label=gettext_lazy("Cover picture"), required=False, widget=forms.FileInput(attrs={"accept": "image/*"})
    )

    class Meta:
        model = Item
        fields = [
            "title", "maker", "year", "identifier", "series", "series_number", "amazon",
            "owner", "condition", "copies", "acquired_on", "store", "price", "value", "valued_on",
            "signed", "signed_by", "notes",
        ]  # fmt: skip
        widgets = {
            "notes": forms.Textarea(attrs={"rows": 3}),
            "acquired_on": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "valued_on": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, *args, shelf: Collection, seen: places.Places, owners=(), only=None, **kwargs):
        """*seen* are the places to pick from, and *owners* the people it may be given to, None for everyone.
        Fewer than two owners leaves nothing to ask. A program sends *only* some of the fields, by their names here.
        The rest stays as it is, and isn't among them."""
        super().__init__(*args, **kwargs)
        self.specs = shelf.fields
        self.known = {field.path: field for field in details.fields_of(shelf)}
        for name in [name for name in self.Meta.fields if name not in self.known]:
            del self.fields[name]
        for name, field in self.fields.items():
            field.label = self.known[name].called if name in self.known else field.label
        if "signed_by" in self.fields:
            self.fields["signed"].label = _("It's signed")
        # Longer than what is kept of it, since a copied address has all sorts of things behind the number.
        self.fields["amazon"] = forms.CharField(
            label=self.fields["amazon"].label, required=False, max_length=2000,
            help_text=_("Paste the address of its page there. Leave empty for the one HoardStuff finds, if any."),
        )  # fmt: skip
        self.fields["price"].help_text = _("For all copies together.")
        self.fields["value"].help_text = _("For all copies together. It counts before any market price.")
        self.fields["valued_on"].help_text = _("Today, unless you say otherwise.")
        self.fields["value"].validators.append(MinValueValidator(0))
        self.fields["value"].widget.attrs["min"] = 0
        self.fields["year"] = forms.IntegerField(label=_("Year"), required=False, **YEARS)
        if self.instance.box_id:
            owners = ()
            self.fields["price"].help_text = _("Only if you know what this part cost. The box has a price of its own.")
        self.fields["copies"].min_value = 1
        self.fields["copies"].widget.attrs["min"] = 1
        if len(owners) > 1:
            field = self.fields["owner"]
            field.queryset = User.objects.filter(pk__in=[person.pk for person in owners if person])
            field.label, field.empty_label, field.required = _("Whose it is"), _("Everyone's"), None not in owners
            self.initial["owner"] = getattr(self.instance.belongs_to, "pk", None)
        else:
            del self.fields["owner"]
        self.seen = seen
        if self.instance.box_id:
            del self.fields["copies"]
        elif seen.can_put(self.instance):
            self._ask_where()
        its_kind = self._its_kind(shelf)
        for spec in self.specs:
            field = self._make(its_kind(spec), shelf.type)
            field.initial = (self.instance.data or {}).get(spec["key"])
            if spec.get("hint"):
                field.help_text = said(spec["hint"], shelf.type)
            if spec.get("only") and not field.initial:
                field.only = ",".join(spec["only"])  # app.js hides it for the other formats
            if spec.get("of") and not field.initial:
                way, names = next(iter(spec["of"].items()))  # and this one for the other kinds, such as other games
                field.of_way, field.of = way.replace("data.", "data_"), ",".join(map(packages.plain, names))
            self.fields[f"data_{spec['key']}"] = field
        if only is not None:
            self.fields = {name: field for name, field in self.fields.items() if name in only}
            return
        self._say_what_the_source_says()
        self.suggestions = self._suggest(shelf)

    def _its_kind(self, shelf):
        """Leaves a thing whose kind is known only the choices of that, such as the finishes of its game."""

        def says(way: str):
            if way == "maker":
                return self.data.get("maker") or self.initial.get("maker")
            return (self.instance.data or {}).get(way.removeprefix("data."))

        found = packages.subtype(shelf.type.slug, says) if shelf.type.builtin else None
        choices = found.spec.get("choices", {}) if found else {}

        def fitting(spec: dict) -> dict:
            if spec["key"] not in choices:
                return spec
            has = (self.instance.data or {}).get(spec["key"])
            options = [*choices[spec["key"]]["options"]]
            return {**spec, "options": [*options, *([has] if has and has not in options else [])]}

        return fitting

    def _ask_where(self):
        self.fields["place"] = PlaceField(self.seen, label=said(details.PLACE.label), empty=_("Not said"))
        here = self.seen.get(self.instance.place_id)
        self.initial["place"] = here.pk if here else ""
        if self.seen.hides(self.instance):
            self.fields["place"].help_text = _("It's somewhere you can't see. That stays, unless you choose a place.")
        holder = places.usual_holder(self.seen.user)
        who = (
            _("Only you see it")
            if holder == self.seen.user
            else _("Everyone in %(holder)s sees it") % {"holder": holder}
        )
        self.fields["place_new"] = NewPlaceField(
            label=_("A new place in there"),
            help_text=_(
                "Such as Study > Shelf 2. %(who)s, unless you chose a place above: then it's whoever sees that."
            )
            % {"who": who},
        )

    def _say_what_the_source_says(self):
        source = lookup.source_name(self.instance.source)
        for path in set(self.instance.edited) & set(self.instance.synced) & set(self.known):
            field = self.fields[path.replace("data.", "data_", 1)]
            says = Truncator(self.known[path].shown(self.instance.synced[path])).chars(160)
            there = _("%(source)s says: %(value)s") % {"source": source, "value": says}
            field.help_text = f"{field.help_text} {there}".strip()

    def _suggest(self, shelf) -> dict[str, list[str]]:
        """What was typed here before, so a store or series is written the same way every time."""
        found = {}
        for name in ("store", "series"):
            items = shelf.items.filter(private.known_to(self.seen.user, [shelf])) if name == "store" else shelf.items
            used = items.exclude(**{name: ""}).order_by(name).values_list(name, flat=True).distinct()
            if values := list(used[:200]):
                found[name] = values
                self.fields[name].widget.attrs["list"] = f"known-{name}"
        return found

    @staticmethod
    def _make(spec: dict, kind) -> forms.Field:
        label = said(spec["label"], kind) + (f" ({said(spec['unit'], kind)})" if spec.get("unit") else "")
        match spec["kind"]:
            case "number":
                return forms.FloatField(label=label, required=False, widget=forms.NumberInput(attrs={"step": "any"}))
            case "choice":
                options = [(one, said(one, kind)) for one in spec.get("options", [])]
                return forms.ChoiceField(label=label, required=False, choices=[("", ""), *options])
            case "date":
                return forms.DateField(label=label, required=False, widget=forms.DateInput(attrs={"type": "date"}))
            case "list" if spec.get("spans"):
                return SeasonsField(label=label, required=False, max_length=200)
            case "list":
                return ListField(label=label, required=False, max_length=2000, help_text=_("Commas between them."))
            case "long":
                return forms.CharField(label=label, required=False, widget=forms.Textarea(attrs={"rows": 5}))
            case _:
                return forms.CharField(label=label, required=False, max_length=500)

    def common(self):
        return [self[name] for name in ("title", "maker", "year", "identifier", "series", "series_number", "amazon")]

    def specific(self):
        return [self[name] for name in self.fields if name.startswith("data_")]

    def mine(self):
        names = [path for path, field in self.known.items() if field.part == "copy" and path in self.fields]
        return [self[name] for name in ("place", "place_new", *names) if name in self.fields]

    def clean_amazon(self):
        text = self.cleaned_data["amazon"]
        if not text or text == self.instance.amazon:
            return text
        found = amazon.parse(text)
        if not found:
            raise forms.ValidationError(
                _(
                    "Open the product at Amazon and copy the whole address from the top of the browser. "
                    "A short link won't do."
                )
            )
        # A number that someone typed is for the Amazon that this server uses.
        site = amazon.country(siteconfig.get("amazon_site")) or "com"
        return found if "/" in found else f"amazon.{site}/dp/{found}"

    def clean_cover_file(self):
        upload = self.cleaned_data["cover_file"]
        return _read_picture(upload) if upload else None

    def clean(self):
        cleaned = super().clean()
        # Values of fields that were removed are kept, in case the field comes back.
        data = dict(self.instance.data or {})
        for spec in self.specs:
            if f"data_{spec['key']}" not in self.fields:
                continue
            value = details.tidy(self.known[f"data.{spec['key']}"], cleaned.get(f"data_{spec['key']}"))
            if value is None:
                data.pop(spec["key"], None)
            else:
                data[spec["key"]] = value
        self.instance.data = data
        if not {"value", "valued_on"} & self.fields.keys():
            return cleaned
        if cleaned.get("value", self.instance.value) is None:
            cleaned["valued_on"] = None
        elif not cleaned.get("valued_on") or "value" in self.changed_data and "valued_on" not in self.changed_data:
            cleaned["valued_on"] = timezone.localdate()
        return cleaned

    def put(self) -> None:
        """Puts the thing where the form says, making a new place if it names one. The caller saves it."""
        if "place" not in self.fields:
            return
        place, new = self.cleaned_data["place"], self.cleaned_data.get("place_new")
        if new:
            place = places.from_text(new, places.usual_holder(self.seen.user), inside=place)
        if place or not self.seen.hides(self.instance):
            self.instance.place = place


class PlaceForm(AsOpened, forms.ModelForm):
    """A place: what it's called, what it's inside, and who sees it."""

    class Meta:
        model = Place
        fields = ["name", "note"]
        labels = {"name": gettext_lazy("Name"), "note": gettext_lazy("Address or note")}
        help_texts = {"note": gettext_lazy("If it helps you find it. Only people who see the place see this.")}

    def __init__(self, *args, seen: places.Places, **kwargs):
        super().__init__(*args, **kwargs)
        self.seen, user, here = seen, seen.user, self.instance
        within = set(seen.within(here)) if here.pk else set()
        self.fields["parent"] = PlaceField(
            seen, label=_("Inside"), empty=_("Nothing, it stands on its own"), but=within
        )
        self.initial.setdefault("parent", here.parent_id or "")
        families = Group.objects.filter(kind=Group.Kind.FAMILY, people__user=user)
        self.holders = {str(family.pk): family for family in families} | {"me": user}
        names = [
            (key, _("Everyone in %(who)s") % {"who": who} if key != "me" else _("Only me"))
            for key, who in self.holders.items()
        ]
        self.fields["holder"] = forms.ChoiceField(
            label=_("Who sees it"), choices=names, help_text=_("Inside another place, it's whoever sees that one.")
        )
        holder = (here.family or here.user) if here.pk else places.usual_holder(user)
        self.initial["holder"] = "me" if holder == user else str(holder.pk)

    def clean_name(self):
        try:
            names = places.split(self.cleaned_data["name"])
        except places.BadPlace as exc:
            raise forms.ValidationError(str(exc)) from exc
        if len(names) != 1:
            raise forms.ValidationError(_("Give one name, and choose what it's inside below."))
        return names[0]

    def clean(self):
        cleaned = super().clean()
        if self.errors:
            return cleaned
        parent, holder = cleaned["parent"], self.holders[cleaned["holder"]]
        whose = parent.whose if parent else Place.held_by(holder)
        if self.instance.pk and self.instance.whose != whose and not self.seen.manages(self.instance):
            raise forms.ValidationError(_("Only someone who manages the family can change who sees this place."))
        same = Place.objects.filter(parent=parent, name__iexact=cleaned["name"], **whose).exclude(pk=self.instance.pk)
        if same.exists():
            self.add_error("name", _("There is already a %(name)s there.") % {"name": cleaned["name"]})
        return cleaned

    def save(self, commit=True):
        places.move(self.instance, self.cleaned_data["parent"], self.holders[self.cleaned_data["holder"]])
        return super().save(commit)


class FieldRows:
    """For a form that edits a list of fields, one row each."""

    KINDS = [
        ("text", gettext_lazy("Text")),
        ("number", gettext_lazy("Number")),
        ("choice", gettext_lazy("Pick from a list")),
        ("list", gettext_lazy("Several, with commas")),
        ("date", gettext_lazy("Date")),
        ("long", gettext_lazy("Long text")),
    ]
    MOST = 40
    PARTS = ("key", "label", "kind", "options", "private", "column")
    ROWS = "rows"  # all of them count as one field for as_opened.py
    key_prefix = ""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved = [{**f, "options": ", ".join(f.get("options", []))} for f in self.instance.fields]

    def _compared(self) -> list[str]:
        return [*super()._compared(), self.ROWS]

    def _said_now(self, name: str):
        return self._plain(self._saved) if name == self.ROWS else super()._said_now(name)

    def _said_typed(self, name: str):
        return self._plain(self.field_rows()) if name == self.ROWS else super()._said_typed(name)

    def _leave(self, name: str) -> None:
        if name != self.ROWS:
            super()._leave(name)
            return
        for i, part in enumerate(self.PARTS):
            self.data.setlist(f"field_{part}", [row[i] for row in self._plain(self._saved)])

    def _ask_about(self, name: str) -> None:
        if name != self.ROWS:
            super()._ask_about(name)
            return
        fields = ", ".join(row["label"] for row in self._saved) or _("none")
        says = _("Someone changed the fields while you had this open, to: %(fields)s. Save again to keep yours.")
        self.add_error(None, says % {"fields": fields})

    def _plain(self, rows: list[dict]) -> list[list[str]]:
        """What a browser sends for each row."""
        return [["1" if (said := row.get(part)) is True else said or "" for part in self.PARTS] for row in rows]

    def field_rows(self) -> list[dict]:
        """The rows to show: what was typed, or what is saved."""
        if not self.is_bound:
            return self._saved
        posted = zip_longest(*(self.data.getlist(f"field_{part}") for part in self.PARTS), fillvalue="")
        return [
            {"key": k, "label": lb, "kind": kd, "options": o, "private": p == "1", "column": c == "1"}
            for k, lb, kd, o, p, c in posted
            if lb.strip()
        ]

    def clean(self):
        cleaned = super().clean()
        known = {f["key"] for f in self.instance.fields}
        fields, used = [], set()
        for row in self.field_rows():
            label = row["label"].strip()[:60]
            if row["kind"] not in dict(self.KINDS):
                raise forms.ValidationError(_("Unknown kind of field."))
            # A saved field keeps its key when it is renamed, and with it the values people entered.
            fresh = self.key_prefix + (slugify(label).replace("-", "_") or "field")
            key = row["key"] if row["key"] in known else fresh
            base, n = key, 2
            while key in used or (row["key"] not in known and key in known):
                key, n = f"{base}_{n}", n + 1
            used.add(key)
            field = {"key": key, "label": label, "kind": row["kind"]}
            if row["kind"] == "choice":
                options = list(dict.fromkeys(o.strip() for o in row["options"].split(",") if o.strip()))
                if not options:
                    self.add_error(None, _("Give “%(label)s” some choices, separated by commas.") % {"label": label})
                field["options"] = options
            if row["private"]:
                field["private"] = True
            if row["column"] and row["kind"] != "long":
                field["column"] = True
            fields.append(field)
        if len(fields) > self.MOST:
            self.add_error(None, _("You can add up to %(most)s fields.") % {"most": self.MOST})
        self.instance.fields = fields
        return cleaned


class OwnFieldsForm(FieldRows, AsOpened, forms.ModelForm):
    """Fields a person adds to a type for their own collections."""

    # Keys of a type's own fields never have a hyphen, so these can't meet one, or be filled by a lookup.
    key_prefix = "my-"

    class Meta:
        model = PersonalType
        fields = []

    def save(self, commit=True):
        saved = super().save(commit)
        private.file_again(Collection.everything.filter(owner=saved.user, type=saved.type).select_related("type"))
        return saved


class TypeForm(FieldRows, AsOpened, forms.ModelForm):
    class Meta:
        model = CollectionType
        fields = ["name", "noun", "maker_label", "shape", "view", "sections", "lookup", "additions", "signable"]
        labels = {
            "name": gettext_lazy("Name"),
            "noun": gettext_lazy("One of them is a…"),
            "maker_label": gettext_lazy("Who made it"),
            "shape": gettext_lazy("Its shape"),
            "view": gettext_lazy("A collection opens as"),
            "sections": gettext_lazy("Divided by"),
            "lookup": gettext_lazy("Fill details in from"),
            "additions": gettext_lazy("What goes with one of them is called"),
            "signable": gettext_lazy("People collect signed ones"),
        }
        help_texts = {
            "name": gettext_lazy("For example Fountain pens."),
            "noun": gettext_lazy("For example pen. Used on buttons, as in “Add a pen”."),
            "maker_label": gettext_lazy("For example Mint, Artist or Brand. Leave empty for “Made by”."),
            "additions": gettext_lazy(
                "For things that belong with another one, such as Lenses with a camera. They then show on its page, "
                "and under it in the collection. Leave empty if there are none."
            ),
            "sections": gettext_lazy(
                "Such as by brand: with several, a collection opens with a choice between them. "
                "To divide it by a field below, save the type first."
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        offered = [(key, label) for key, label in self.fields["lookup"].choices if self._is_offered(key)]
        self.fields["lookup"].choices = offered
        self.fields["view"].choices = [("", _("What suits its shape")), *CollectionType.View.choices]
        by = [("", _("Nothing")), *sections.ways(self.instance, self.instance.fields)]
        self.fields["sections"] = _choose(self.fields["sections"], by)

    def _is_offered(self, key: str) -> bool:
        """Whether there is a service on this server that could fill these in. Some only name the fields of a built-in
        type."""
        if key in CollectionType.BY_HAND:
            return False
        if key in (CollectionType.Lookup.NONE, self.instance.lookup):
            return True
        return lookup.knows_barcodes() if key == CollectionType.Lookup.BARCODE else lookup.knows(key)

    def save(self, commit=True):
        if not self.instance.slug:
            self.instance.slug = free_slug(self.instance.name)
        saved = super().save(commit)
        private.file_again(saved.collections(manager="everything").select_related("type"))
        return saved
