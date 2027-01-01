"""The pages about someone in a family who doesn't sign in: adding them, their name, letting them sign in."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from hoardstuff import mail
from hoardstuff.accounts import addresses, guesses
from hoardstuff.accounts.access import confirm_first
from hoardstuff.accounts.views import delete_someone, password_link
from hoardstuff.asked import refused

from . import looking_after
from .forms import KeptForm, LetInForm
from .views import _open

INVITATIONS = 5  # emails one person can send this way in a quarter of an hour


def _back_to(user, person) -> str:
    """The page that someone came from: the family, or for who only runs the server the one with all accounts."""
    group = looking_after.family_of(person)
    return reverse("group", args=[group.pk]) if group and group.people.filter(user=user) else reverse("people")


@require_POST
def kept_add(request, pk):
    found = _open(request.user, pk, manage=True)
    if not found.is_family:
        raise PermissionDenied
    form = KeptForm(request.POST, prefix="kept")
    if not form.is_valid():
        refused(request, form)
        return redirect("group", pk)
    try:
        person = looking_after.add(found, form.cleaned_data["name"])
    except looking_after.TooMany:
        messages.error(
            request, _("A family can have %(most)s people who don't sign in.") % {"most": looking_after.MOST}
        )
    else:
        messages.success(
            request,
            _("%(person)s is in %(group)s. Things in what the family adds to can be theirs now.")
            % {"person": person, "group": found},
        )
    return redirect("group", pk)


def kept(request, pk):
    """Their name, and the ways to what else can be done."""
    person = looking_after.opened(request.user, pk)
    if not person.looked_after:
        return redirect("kept_open", pk)
    back = _back_to(request.user, person)
    form = KeptForm(request.POST or None, instance=person)
    if form.is_valid():
        form.save()
        messages.success(request, _("Saved."))
        return redirect(back)
    if form.errors:
        person.refresh_from_db()
    return render(request, "kept.html", {"person": person, "form": form, "back": back})


def _send(request, person) -> bool:
    """Emails the link, and says whether that went."""
    try:
        if not request.user.is_staff and guesses.count(f"let-in:{request.user.pk}") > INVITATIONS:
            raise mail.Unsent(_("That's a lot of emails. Try again in 15 minutes."))
        # Names are left out of what people without that right can send to any address: see addresses.ask.
        to = addresses.invite(person, named=request.user.is_staff)
    except mail.Unsent as error:
        messages.error(request, _("No email was sent to %(person)s. %(error)s") % {"person": person, "error": error})
        return False
    messages.success(
        request, _("%(person)s has a link to choose a password, sent to %(to)s.") % {"person": person, "to": to}
    )
    return True


@never_cache
@confirm_first(back="groups")
def kept_open(request, pk):
    """Lets someone sign in from now on. Until they did, it also gives them another link."""
    person = looking_after.opened(request.user, pk)
    back, form, link = _back_to(request.user, person), None, None
    if person.looked_after:
        form = LetInForm(request.POST or None, instance=person)
        if form.is_valid():
            person, form = looking_after.let_in(form), None
            if not mail.ready() or not _send(request, person):
                link = password_link(request, person)
        elif form.errors:
            person = looking_after.opened(request.user, pk)  # without what was typed
    elif request.POST.get("action") == "email" and mail.ready():
        if not _send(request, person):
            link = password_link(request, person)
    elif request.method == "POST":
        link = password_link(request, person)
    page = {"person": person, "form": form, "link": link, "back": back, "can_send": mail.ready()}
    return render(request, "kept_open.html", page)


@never_cache
@confirm_first(back="groups")
def kept_delete(request, pk):
    person = looking_after.opened(request.user, pk)
    if not person.looked_after:
        raise PermissionDenied  # an account of its own, which only they and whoever runs the server delete
    return delete_someone(request, person, back=_back_to(request.user, person))
