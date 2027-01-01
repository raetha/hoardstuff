from django import forms
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.accounts.forms import PersonForm
from hoardstuff.accounts.models import User
from hoardstuff.as_opened import AsOpened
from hoardstuff.asked import number

from .models import Group


class GroupForm(AsOpened, forms.ModelForm):
    class Meta:
        model = Group
        fields = ["name", "kind"]
        labels = {"name": gettext_lazy("Name"), "kind": gettext_lazy("Who they are")}

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_kind(self):
        kind = self.cleaned_data["kind"]
        if self.instance.pk and kind == Group.Kind.FAMILY != self.initial["kind"]:
            # People say yes to a family themselves, and friends weren't asked. Nor was whoever shared with them.
            others = self.instance.people.exclude(user=self.user)
            if others.exists() or self.instance.collections.exclude(collection__owner=self.user).exists():
                raise forms.ValidationError(
                    _(
                        "Others joined or shared with these friends, and people are asked before they are in a family."
                        " Make a new group for the family instead."
                    )
                )
        if self.instance.pk and kind != Group.Kind.FAMILY and self.instance.people.filter(user__looked_after=True):
            raise forms.ValidationError(
                _("Only a family looks after people who don't sign in. Let them sign in first, or delete them.")
            )
        if self.instance.pk and kind != Group.Kind.FAMILY and self.instance.places.exists():
            # Friends never see where things are, so nobody would see these any more.
            raise forms.ValidationError(
                _("This family has places. Delete them, or make them yours, before it's friends.")
            )
        return kind


class KeptForm(AsOpened, forms.ModelForm):
    """Someone in a family who doesn't sign in."""

    class Meta:
        model = User
        fields = ["name"]
        labels = {"name": gettext_lazy("Name")}
        help_texts = {"name": gettext_lazy("What others see beside their things.")}


class LetInForm(PersonForm):
    """What they need to sign in. The username they have for now is only for the database."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        del self.fields["name"]  # it has a page of its own
        self.initial["username"] = ""
        self.fields["address"].help_text = _("For getting back in when they forget their password.")


class PeopleField(forms.ModelMultipleChoiceField):
    def clean(self, value):
        return super().clean([str(number(pk)) for pk in value or ()])  # SQLite gives an error for a longer one


class NewGroupForm(GroupForm):
    people = PeopleField(
        User.objects.none(),
        label=gettext_lazy("Who's in it, besides you"),
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, user=user, **kwargs)
        self.fields["people"].queryset = User.objects.filter(is_active=True).exclude(pk=user.pk).order_by("name")


class AddPersonForm(forms.Form):
    user = forms.ModelChoiceField(
        User.objects.none(), label=gettext_lazy("Person"), empty_label=gettext_lazy("Choose someone")
    )

    def __init__(self, *args, group, **kwargs):
        super().__init__(*args, **kwargs)
        inside = group.people.values("user_id")
        asked = group.invitations.values("user_id")
        others = User.objects.filter(is_active=True).exclude(pk__in=inside).exclude(pk__in=asked)
        self.fields["user"].queryset = others.order_by("name")
