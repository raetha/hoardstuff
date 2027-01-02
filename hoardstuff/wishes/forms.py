from django import forms
from django.core.validators import URLValidator
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.as_opened import AsOpened
from hoardstuff.inventory import identifiers
from hoardstuff.inventory.forms import YEARS, _read_picture
from hoardstuff.inventory.models import CollectionType
from hoardstuff.inventory.wording import said
from hoardstuff.lists.forms import ListForm

from .models import Wish, WishLink, WishList


class WishListForm(ListForm):
    class Meta(ListForm.Meta):
        model = WishList
        fields = ["name", "note", "wall", "gifts"]
        labels = {**ListForm.Meta.labels, "gifts": gettext_lazy("Let others mark what they will give")}
        help_texts = {
            "note": gettext_lazy(
                "Everyone who sees the list can read this. A good place for sizes, or where to send things."
            ),
            "gifts": gettext_lazy("So that nobody gives the same thing twice. You are never shown what is marked."),
        }


class LinkField(forms.URLField):
    """A page on the web, and nothing else that a browser could open."""

    default_validators = [URLValidator(schemes=["http", "https"])]

    def __init__(self, **kwargs):
        super().__init__(max_length=1000, assume_scheme="https", **kwargs)


class LinkForm(forms.Form):
    url = LinkField(label=gettext_lazy("Link to a shop"))
    price = forms.DecimalField(
        label=gettext_lazy("Price"), required=False, min_value=0, max_digits=10, decimal_places=2,
        help_text=gettext_lazy("Leave empty to use what the shop's page says, if it says so."),
    )  # fmt: skip

    def save(self, wish: Wish) -> WishLink:
        return WishLink(wish=wish, url=self.cleaned_data["url"], price=self.cleaned_data["price"])


class WishForm(AsOpened, forms.ModelForm):
    cover_file = forms.FileField(
        label=gettext_lazy("Picture"), required=False, widget=forms.FileInput(attrs={"accept": "image/*"})
    )
    url = LinkField(label=gettext_lazy("Link to a shop"), required=False)

    class Meta:
        model = Wish
        fields = ["title", "maker", "type", "year", "identifier", "count", "note", "most_wanted"]
        labels = {
            "title": gettext_lazy("What it is"),
            "maker": gettext_lazy("Made by"),
            "type": gettext_lazy("Type"),
            "year": gettext_lazy("Year"),
            "identifier": gettext_lazy("Barcode or number"),
            "count": gettext_lazy("How many"),
            "note": gettext_lazy("Note"),
            "most_wanted": gettext_lazy("One of the things I want most"),
        }  # fmt: skip
        help_texts = {
            "note": gettext_lazy("Such as a size or colour. Everyone who sees the list can read this."),
            "type": gettext_lazy("With a type, it can go straight into a collection once you have it."),
        }
        widgets = {"note": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, kinds=(), **kwargs):
        super().__init__(*args, **kwargs)
        kinds = list(kinds)
        if self.instance.type and self.instance.type not in kinds:
            kinds.append(self.instance.type)
        self.fields["type"].queryset = CollectionType.objects.filter(pk__in=[kind.pk for kind in kinds])
        self.fields["type"].label_from_instance = lambda kind: said(kind.name, kind)
        self.fields["type"].empty_label = _("Something else")
        self.fields["count"] = forms.IntegerField(label=_("How many"), min_value=1, max_value=Wish.MOST, initial=1)
        self.fields["year"] = forms.IntegerField(label=_("Year"), required=False, **YEARS)
        if self.instance.pk:
            del self.fields["url"]  # its links have forms of their own

    def clean_identifier(self):
        return identifiers.tidy(self.cleaned_data["identifier"])

    def clean_cover_file(self):
        return _read_picture(self.cleaned_data["cover_file"]) if self.cleaned_data["cover_file"] else None
