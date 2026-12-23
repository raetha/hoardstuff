from django import forms
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.groups.models import Group
from hoardstuff.inventory.forms import ShareForm

from .keeping import tidy
from .models import ThingList


class ListForm(forms.ModelForm):
    class Meta:
        model = ThingList
        fields = ["name", "note", "wall"]
        labels = {
            "name": gettext_lazy("Name"),
            "note": gettext_lazy("What it's about"),
            "wall": gettext_lazy("Wall colour"),
        }
        help_texts = {"note": gettext_lazy("Everyone who sees the list can read this.")}
        widgets = {"wall": forms.RadioSelect, "note": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["wall"].choices = ThingList._meta.get_field("wall").choices
        if self.instance.favorites:
            del self.fields["name"]  # the heart fills it, so it keeps the name that goes with that

    def clean_name(self):
        name = tidy(self.cleaned_data["name"])
        others = type(self.instance).objects.filter(owner=self.instance.owner_id).exclude(pk=self.instance.pk)
        if name.casefold() in {other.casefold() for other in others.values_list("name", flat=True)}:
            raise forms.ValidationError(_("You have a list with that name already."))
        return name


class ListShareForm(ShareForm):
    """Who to show a list to. There is nothing to choose about what they can do, which is only looking."""

    def __init__(self, *args, found: ThingList, **kwargs):
        super().__init__(*args, collection=found, **kwargs)
        del self.fields["role"]

    def save(self, found: ThingList) -> str:
        who = self.found[self.cleaned_data["who"]]
        found.memberships.create(**({"group": who} if isinstance(who, Group) else {"user": who}))
        return str(who)
