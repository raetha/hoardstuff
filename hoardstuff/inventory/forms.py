from django import forms
from django.db.models import Q
from django.utils.text import slugify

from hoardstuff.accounts.models import User

from . import covers
from .models import Collection, CollectionType, Item, Membership

YEARS = {"min_value": 1, "max_value": 2999}


class CollectionForm(forms.ModelForm):
    class Meta:
        model = Collection
        fields = ["name", "type", "wall"]
        labels = {"name": "Name", "type": "What's in it", "wall": "Wall colour"}
        widgets = {"wall": forms.RadioSelect}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["type"].empty_label = None
        self.fields["wall"].choices = Collection._meta.get_field("wall").choices
        if self.instance.pk:
            # Items hold their type's fields, so a collection keeps the type it started with.
            del self.fields["type"]


class ShareForm(forms.Form):
    user = forms.ModelChoiceField(User.objects.none(), label="Person", empty_label="Choose someone")
    role = forms.ChoiceField(choices=Membership.Role, label="What they can do")

    def __init__(self, *args, collection, **kwargs):
        super().__init__(*args, **kwargs)
        taken = Q(pk=collection.owner_id) | Q(memberships__collection=collection)
        self.fields["user"].queryset = User.objects.filter(is_active=True).exclude(taken).order_by("name")


class ItemForm(forms.ModelForm):
    """The fields every item has, plus the ones its collection's type adds."""

    cover_file = forms.FileField(
        label="Cover picture", required=False, widget=forms.FileInput(attrs={"accept": "image/*"})
    )

    class Meta:
        model = Item
        fields = [
            "title", "maker", "year", "identifier",
            "location", "condition", "copies", "acquired_on", "price", "notes",
        ]  # fmt: skip
        widgets = {
            "notes": forms.Textarea(attrs={"rows": 3}),
            "acquired_on": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, *args, type: CollectionType, **kwargs):
        super().__init__(*args, **kwargs)
        self.type = type
        self.fields["maker"].label = type.maker_label or "Made by"
        self.fields["year"] = forms.IntegerField(required=False, **YEARS)
        self.fields["copies"].min_value = 1
        self.fields["copies"].widget.attrs["min"] = 1
        for spec in type.fields:
            field = self._make(spec)
            field.initial = (self.instance.data or {}).get(spec["key"])
            self.fields[f"data_{spec['key']}"] = field

    @staticmethod
    def _make(spec: dict) -> forms.Field:
        label = spec["label"] + (f" ({spec['unit']})" if spec.get("unit") else "")
        match spec["kind"]:
            case "number":
                return forms.FloatField(label=label, required=False, widget=forms.NumberInput(attrs={"step": "any"}))
            case "choice":
                return forms.ChoiceField(
                    label=label, required=False, choices=[("", "")] + [(o, o) for o in spec.get("options", [])]
                )
            case "date":
                return forms.DateField(label=label, required=False, widget=forms.DateInput(attrs={"type": "date"}))
            case "long":
                return forms.CharField(label=label, required=False, widget=forms.Textarea(attrs={"rows": 5}))
            case _:
                return forms.CharField(label=label, required=False, max_length=500)

    def common(self):
        return [self[name] for name in ("title", "maker", "year", "identifier")]

    def specific(self):
        return [self[name] for name in self.fields if name.startswith("data_")]

    def mine(self):
        return [self[n] for n in ("location", "condition", "copies", "acquired_on", "price", "notes")]

    def clean_cover_file(self):
        upload = self.cleaned_data["cover_file"]
        if not upload:
            return None
        if upload.size > covers.MAX_BYTES:
            raise forms.ValidationError("That picture is larger than 12 MB.")
        try:
            return covers.read(upload.read())
        except covers.BadPicture as exc:
            raise forms.ValidationError(f"This picture can't be used: {exc}.") from exc

    def clean(self):
        cleaned = super().clean()
        # Values of fields the type no longer has are kept, in case the field comes back.
        data = dict(self.instance.data or {})
        for spec in self.type.fields:
            value = cleaned.get(f"data_{spec['key']}")
            if isinstance(value, float) and value.is_integer():
                value = int(value)
            elif hasattr(value, "isoformat"):
                value = value.isoformat()
            if value in (None, ""):
                data.pop(spec["key"], None)
            else:
                data[spec["key"]] = value
        self.instance.data = data
        return cleaned

    def save(self, commit=True):
        # Only now, so a form with a mistake in it leaves the old cover alone.
        if picture := self.cleaned_data.get("cover_file"):
            covers.attach(self.instance, picture)
        return super().save(commit)


class TypeForm(forms.ModelForm):
    KINDS = [
        ("text", "Text"),
        ("number", "Number"),
        ("choice", "Pick from a list"),
        ("date", "Date"),
        ("long", "Long text"),
    ]

    class Meta:
        model = CollectionType
        fields = ["name", "noun", "maker_label", "shape", "lookup"]
        labels = {
            "name": "Name",
            "noun": "One of them is a…",
            "maker_label": "Who made it",
            "shape": "On the shelf",
            "lookup": "Look details up as",
        }
        help_texts = {
            "name": "For example Lego kits.",
            "noun": "For example kit. Used on buttons, as in “Add a kit”.",
            "maker_label": "For example Mint, Artist or Brand. Leave empty for “Made by”.",
        }

    def field_rows(self) -> list[dict]:
        """The rows to show: what was typed, or what is saved."""
        if not self.is_bound:
            return [{**f, "options": ", ".join(f.get("options", []))} for f in self.instance.fields]
        posted = zip(
            *(self.data.getlist(f"field_{part}") for part in ("key", "label", "kind", "options")), strict=False
        )
        return [{"key": k, "label": lb, "kind": kd, "options": o} for k, lb, kd, o in posted if lb.strip()]

    def clean(self):
        cleaned = super().clean()
        known = {f["key"] for f in self.instance.fields}
        fields, used = [], set()
        for row in self.field_rows():
            label = row["label"].strip()[:60]
            if row["kind"] not in dict(self.KINDS):
                raise forms.ValidationError("Unknown kind of field.")
            # A saved field keeps its key when it is renamed, and with it the values people entered.
            key = row["key"] if row["key"] in known else slugify(label).replace("-", "_") or "field"
            base, n = key, 2
            while key in used or (row["key"] not in known and key in known):
                key, n = f"{base}_{n}", n + 1
            used.add(key)
            field = {"key": key, "label": label, "kind": row["kind"]}
            if row["kind"] == "choice":
                options = list(dict.fromkeys(o.strip() for o in row["options"].split(",") if o.strip()))
                if not options:
                    self.add_error(None, f"Give “{label}” some choices, separated by commas.")
                field["options"] = options
            fields.append(field)
        if len(fields) > 40:
            self.add_error(None, "A type can have up to 40 fields.")
        self.instance.fields = fields
        return cleaned

    def save(self, commit=True):
        if not self.instance.slug:
            base = slug = slugify(self.instance.name)[:50] or "type"
            n = 2
            while CollectionType.objects.filter(slug=slug).exists():
                slug, n = f"{base}-{n}", n + 1
            self.instance.slug = slug
        return super().save(commit)
