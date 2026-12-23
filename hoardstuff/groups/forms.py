from django import forms

from hoardstuff.accounts.models import User

from .models import Group


class GroupForm(forms.ModelForm):
    class Meta:
        model = Group
        fields = ["name", "kind"]
        labels = {"name": "Name", "kind": "Who they are"}

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_kind(self):
        kind = self.cleaned_data["kind"]
        if self.instance.pk and kind == Group.Kind.FAMILY != self.initial["kind"]:
            # Whoever shared with friends didn't agree to a family's managers changing everything.
            shared = self.instance.collections.filter(role="member").exclude(collection__owner=self.user)
            if shared.exists():
                raise forms.ValidationError(
                    "Someone shared a collection with these friends, and in a family you could change everything in"
                    " it. Make a new group for the family instead."
                )
        if self.instance.pk and kind != Group.Kind.FAMILY and self.instance.places.exists():
            # Friends never see where things are, so nobody would see these any more.
            raise forms.ValidationError("This family has places. Delete them, or make them yours, before it's friends.")
        return kind


class NewGroupForm(GroupForm):
    people = forms.ModelMultipleChoiceField(
        User.objects.none(), label="Who's in it, besides you", required=False, widget=forms.CheckboxSelectMultiple
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, user=user, **kwargs)
        self.fields["people"].queryset = User.objects.filter(is_active=True).exclude(pk=user.pk).order_by("name")


class AddPersonForm(forms.Form):
    user = forms.ModelChoiceField(User.objects.none(), label="Person", empty_label="Choose someone")

    def __init__(self, *args, group, **kwargs):
        super().__init__(*args, **kwargs)
        inside = group.people.values("user_id")
        self.fields["user"].queryset = User.objects.filter(is_active=True).exclude(pk__in=inside).order_by("name")
