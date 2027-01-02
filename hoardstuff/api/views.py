"""Where someone makes a token for a program, and takes it back. The list of them is on the account page."""

from datetime import timedelta

from django import forms
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_POST

from hoardstuff.accounts import addresses
from hoardstuff.accounts.access import confirm_first

from . import ROOT, doors, tokens
from .models import Token


class TokenForm(forms.Form):
    name = forms.CharField(
        label=gettext_lazy("What it is for"), max_length=Token.LONGEST,
        widget=forms.TextInput({"placeholder": gettext_lazy("Home Assistant"), "data-1p-ignore": True}),
    )  # fmt: skip
    changes = forms.ChoiceField(
        label=gettext_lazy("What it may do"),
        choices=[
            ("", gettext_lazy("Only look at what I can see")),
            ("yes", gettext_lazy("Look, and change what I can change")),
        ],
        required=False,
        help_text=gettext_lazy("It can never change your account, who you share with, or the server's settings."),
    )
    days = forms.TypedChoiceField(
        label=gettext_lazy("How long it works"), coerce=int, initial=365,
        choices=[
            (30, gettext_lazy("30 days")), (90, gettext_lazy("90 days")), (365, gettext_lazy("A year")),
            (0, gettext_lazy("Until I remove it")),
        ],
    )  # fmt: skip

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not any(door.changes for each in doors.DOORS.values() for door in each.values()):
            del self.fields["changes"]  # there is nothing yet that a token could change


@confirm_first
def token_new(request):
    form = TokenForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if request.user.tokens.count() >= tokens.MOST:
            messages.error(request, _("You have as many tokens as one person can. Remove one first."))
            return redirect(f"{reverse('account')}#programs")
        said = form.cleaned_data
        ends_on = timezone.localdate() + timedelta(days=said["days"]) if said["days"] else None
        token, text = tokens.make(request, said["name"], changes=said.get("changes") == "yes", ends_on=ends_on)
        addresses.tell(request, request.user, gettext_lazy("A token for “%(name)s” was made."), name=token.name)
        address = request.build_absolute_uri(f"/{ROOT}")
        answer = render(request, "token_made.html", {"token": token, "text": text, "address": address})
        answer["Cache-Control"] = "no-store"
        return answer
    return render(request, "token_new.html", {"form": form})


@require_POST
def token_remove(request, pk):
    token = get_object_or_404(request.user.tokens, pk=pk)
    token.delete()
    messages.success(request, _("“%(name)s” can't get in any more.") % {"name": token.name})
    return redirect(f"{reverse('account')}#programs")
