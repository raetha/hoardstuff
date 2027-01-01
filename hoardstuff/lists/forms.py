from django import forms
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.accounts.models import User
from hoardstuff.as_opened import AsOpened
from hoardstuff.groups.models import Group
from hoardstuff.inventory.forms import ShareForm

from .keeping import tidy
from .models import NamedList, ThingList


class ListForm(AsOpened, forms.ModelForm):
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
    """Who to show a list or a wish list to."""

    def __init__(self, *args, found: NamedList, **kwargs):
        super().__init__(*args, collection=found, **kwargs)
        del self.fields["role"]

    @staticmethod
    def whom(owner):
        return User.objects.filter(is_active=True)  # a list is only to look at, and nothing in it is anyone's

    def save(self, found: NamedList, **more) -> str:
        who = self.found[self.cleaned_data["who"]]
        target = {"group": who} if isinstance(who, Group) else {"user": who}
        found.memberships.update_or_create(**target, defaults=more)
        return str(who)


LOOK, ADD = "look", "add"
ROLES = {LOOK: gettext_lazy("Can look"), ADD: gettext_lazy("Can look and add things")}


class ThingListShareForm(ListShareForm):
    """Also whether they can add to it. Nobody else can add to someone's favorites."""

    def __init__(self, *args, found: ThingList, **kwargs):
        super().__init__(*args, found=found, **kwargs)
        if not found.favorites:
            self.fields["role"] = forms.ChoiceField(
                choices=ROLES.items(), label=gettext_lazy("What they can do"), required=False
            )

    def save(self, found: ThingList) -> str:
        return super().save(found, adds=self.cleaned_data.get("role") == ADD)
