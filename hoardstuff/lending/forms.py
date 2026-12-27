from django import forms
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.accounts.models import User
from hoardstuff.as_opened import AsOpened

from .models import Loan

DAY = {"widget": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}


class LoanForm(AsOpened, forms.ModelForm):
    """Who has a thing, and until when."""

    class Meta:
        model = Loan
        fields = ["borrower", "name", "copies", "lent_on", "due_on", "returned_on", "note"]
        labels = {
            "borrower": gettext_lazy("Who borrows it"),
            "name": gettext_lazy("Or someone without an account"),
            "copies": gettext_lazy("How many copies"),
            "lent_on": gettext_lazy("Since"),
            "due_on": gettext_lazy("Back by"),
            "returned_on": gettext_lazy("Came back on"),
            "note": gettext_lazy("Note"),
        }  # fmt: skip
        help_texts = {
            "borrower": gettext_lazy("Someone with an account sees it on their own Loans page."),
            "due_on": gettext_lazy("Leave it empty if there is no hurry."),
            "returned_on": gettext_lazy("Empty it if it is still out."),
            "note": gettext_lazy("The borrower doesn't see this."),
        }
        widgets = {
            "name": forms.TextInput(attrs={"list": "borrowers", "autocomplete": "off"}),
            **{name: DAY["widget"] for name in ("lent_on", "due_on", "returned_on")},
        }

    along = forms.MultipleChoiceField(
        label=gettext_lazy("Lend these with it"), required=False, widget=forms.CheckboxSelectMultiple
    )

    def __init__(self, *args, item, along=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.offered = {str(one.pk): one for one in along}
        self.fields["along"].choices = [(key, one.called) for key, one in self.offered.items()]
        if not along:
            del self.fields["along"]
        people = User.objects.filter(is_active=True)
        if self.instance.borrower_id:
            people = people | User.objects.filter(pk=self.instance.borrower_id)
        if item.belongs_to:
            people = people.exclude(pk=item.belongs_to.pk)
        self.fields["borrower"].queryset = people.order_by("name", "pk")
        self.fields["borrower"].required = False
        self.fields["borrower"].empty_label = _("Someone without an account")
        if not people.exists():
            del self.fields["borrower"]
            self.fields["name"].label = _("Who borrows it")
        if item.copies > 1 or self.instance.copies > 1:
            self.fields["copies"].min_value = 1
            self.fields["copies"].widget.attrs |= {"min": 1, "max": item.copies}
        else:
            del self.fields["copies"]
        if not self.instance.returned_on:
            del self.fields["returned_on"]

    @property
    def chosen(self) -> list:
        """The things that go along, such as a game's expansions."""
        return [self.offered[key] for key in self.cleaned_data.get("along", ())]

    def clean_copies(self):
        if self.cleaned_data["copies"] < 1:
            raise forms.ValidationError(_("Lend at least one."))
        return self.cleaned_data["copies"]

    def clean(self):
        found = super().clean()
        found["name"] = " ".join(found.get("name", "").split())
        if "borrower" in self.errors:
            return found
        if not found.get("borrower") and not found["name"]:
            self.add_error("borrower" if "borrower" in self.fields else "name", _("Say who borrows it."))
        elif found.get("borrower") and found["name"]:
            self.add_error("name", _("Pick someone with an account or type a name, not both."))
        since, today = found.get("lent_on"), timezone.localdate()
        if since and since > today:
            self.add_error("lent_on", _("That day is still to come."))
        if since and found.get("due_on") and found["due_on"] < since:
            self.add_error("due_on", _("That is before it was lent."))
        if since and found.get("returned_on") and not since <= found["returned_on"] <= today:
            self.add_error("returned_on", _("Pick a day between when it was lent and today."))
        return found


class AnswerForm(forms.Form):
    """What someone says to a request."""

    due_on = forms.DateField(label=gettext_lazy("Back by"), required=False, **DAY)
    reply = forms.CharField(label=gettext_lazy("Message"), required=False, max_length=300)

    def clean_due_on(self):
        due = self.cleaned_data["due_on"]
        if due and due < timezone.localdate():
            raise forms.ValidationError(_("That day is over."))
        return due
