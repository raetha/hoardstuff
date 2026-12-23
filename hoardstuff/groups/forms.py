from django import forms

from hoardstuff.accounts.models import User

from .models import Group


class GroupForm(forms.ModelForm):
    class Meta:
        model = Group
        fields = ["name", "kind"]
        labels = {"name": "Name", "kind": "Who they are"}


class NewGroupForm(GroupForm):
    people = forms.ModelMultipleChoiceField(
        User.objects.none(), label="Who's in it, besides you", required=False, widget=forms.CheckboxSelectMultiple
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["people"].queryset = User.objects.filter(is_active=True).exclude(pk=user.pk).order_by("name")


class AddPersonForm(forms.Form):
    user = forms.ModelChoiceField(User.objects.none(), label="Person", empty_label="Choose someone")

    def __init__(self, *args, group, **kwargs):
        super().__init__(*args, **kwargs)
        inside = group.people.values("user_id")
        self.fields["user"].queryset = User.objects.filter(is_active=True).exclude(pk__in=inside).order_by("name")
