from django import forms
from django.utils.dateparse import parse_date
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.as_opened import AsOpened
from hoardstuff.plugins import Status

from .models import WORDS, Personal


class PersonalForm(AsOpened, forms.ModelForm):
    also_new = True  # someone can note something on their phone meanwhile

    started = forms.DateField(
        label=gettext_lazy("Started"), required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    finished = forms.DateField(
        label=gettext_lazy("Finished"), required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    heard = forms.IntegerField(label=gettext_lazy("Minutes heard"), required=False, min_value=0, max_value=1_000_000)

    class Meta:
        model = Personal
        fields = ["status", "pages_read", "rating", "review"]
        labels = {
            "status": gettext_lazy("How far you are"),
            "pages_read": gettext_lazy("On page"),
            "review": gettext_lazy("What you think of it"),
        }
        widgets = {
            "review": forms.Textarea(attrs={"rows": 4}),
            "rating": forms.NumberInput(attrs={"min": 0, "max": 5, "step": "any"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        item = self.instance.item
        words = WORDS.get(item.collection.type.has.progress)
        book = item.collection.type.has.page_count
        self.fields["rating"] = forms.DecimalField(
            label=_("Your rating, out of 5"), required=False, min_value=0, max_value=5, max_digits=3, decimal_places=2,
            widget=self.fields["rating"].widget,
        )  # fmt: skip
        if words:
            self.fields["status"].choices = [("", ""), *words.items()]
        heard = book and (item.data.get("format") == "Audiobook" or self.instance.seconds_heard)
        unwanted = {"status", "started", "finished"} if not words else set()
        unwanted |= {"pages_read"} if not book or heard else set()
        for name in unwanted | (set() if heard else {"heard"}):
            del self.fields[name]
        if heard:
            self.initial["heard"] = (self.instance.seconds_heard or 0) // 60 or None
        for name in ("started", "finished"):
            if name in self.fields:
                self.initial[name] = parse_date(self.instance.last_read.get(name, ""))
        self.order_fields(["status", "pages_read", "heard", "started", "finished", "rating", "review"])

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("started") and cleaned.get("finished") and cleaned["finished"] < cleaned["started"]:
            self.add_error("finished", _("That is before you started."))
        if cleaned.get("finished") and cleaned.get("status") in ("", Status.READING):
            cleaned["status"] = Status.READ
        return cleaned

    def save(self, commit=True):
        mine, cleaned = self.instance, self.cleaned_data
        mine.status = cleaned.get("status", mine.status)
        if "heard" in cleaned:
            mine.seconds_heard = (cleaned["heard"] or 0) * 60 or None
        if "started" in self.fields:
            read = {name: cleaned[name].isoformat() for name in ("started", "finished") if cleaned.get(name)}
            again = mine.status == Status.READING and "finished" in mine.last_read and "finished" not in read
            kept = mine.reads if again else mine.reads[:-1]
            mine.reads = [*kept, *([read] if read else [])]
            mine.times = max(mine.times, sum("finished" in read for read in mine.reads))
        mine.save()
        return mine


class SentForm(PersonalForm):
    """The same from a program, which sends *only* some of it, and seconds instead of minutes."""

    class Meta(PersonalForm.Meta):
        fields = [*PersonalForm.Meta.fields, "seconds_heard"]

    def __init__(self, *args, only, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields.pop("heard", None)
        kind = self.instance.item.collection.type.has
        if kind.page_count:
            self.fields.setdefault("pages_read", forms.IntegerField(required=False, min_value=0, max_value=1_000_000))
        else:
            del self.fields["seconds_heard"]
        if {"started", "finished"} & set(only):  # one time of reading, of which the other day stays
            only = {*only, "started", "finished"}
        self.fields = {name: field for name, field in self.fields.items() if name in only}

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("finished") and "status" not in self.fields and self.instance.status in ("", Status.READING):
            cleaned["status"] = Status.READ
        return cleaned
