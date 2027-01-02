import logging

import segno
from django.contrib import messages
from django.contrib.auth import HASH_SESSION_KEY, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.forms import PasswordChangeForm, SetPasswordForm
from django.contrib.auth.views import LoginView
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import translation
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme, urlsafe_base64_decode, urlsafe_base64_encode
from django.utils.safestring import mark_safe
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from hoardstuff import asked, languages, mail, siteconfig
from hoardstuff.api import tokens
from hoardstuff.groups import looking_after
from hoardstuff.notices import views as notices
from hoardstuff.siteconfig import branding
from hoardstuff.sso import services, ways_left
from hoardstuff.sso import views as sso
from hoardstuff.together import Clash, held

from . import addresses, devices, guesses, two_step
from .access import admin_required, confirm_and_redo, confirm_first
from .forms import AddressForm, ForgotForm, LoginForm, NewAccountForm, PersonForm, ProfileForm
from .leaving import LeaveForm, RemoveForm, only_admin
from .models import User

signing_in = logging.getLogger("hoardstuff.signing_in")


@method_decorator(login_not_required, name="dispatch")
class SignIn(LoginView):
    template_name = "login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def dispatch(self, request, *args, **kwargs):
        if not User.objects.exists():  # the last one deleted their account
            return redirect("setup")
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        if two_step.start(self.request, form.get_user(), self.get_redirect_url()):
            return redirect(self.get_success_url())
        return redirect("login_check")

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            open_signup=siteconfig.enabled("open_signup"),
            passkeys=two_step.passkeys_work(self.request),
            can_recover=mail.ready(),
            sso=list(services().values()),
            **kwargs,
        )


@login_not_required
def signup(request):
    if not siteconfig.enabled("open_signup"):
        raise Http404
    form = NewAccountForm(request.POST or None)
    if form.is_valid():
        if guesses.may_sign_up(request):
            user = form.save()
            login(request, user)
            if mail.ready():
                addresses.ask_and_say(request, user)
            return redirect("home")
        form.add_error(None, _("Too many new accounts came from your address. Try again in 15 minutes."))
    return render(request, "signup.html", {"form": form})


@login_not_required
def welcome(request, uid, token):
    """Where a link from the People page leads: the person picks their own password."""
    try:
        user = User.objects.get(pk=int(urlsafe_base64_decode(uid)), is_active=True)
    except ValueError, OverflowError, User.DoesNotExist:
        user = None
    if user is None or not addresses.opens(user, token):
        return render(request, "link_expired.html", {"can_recover": mail.ready()}, status=410)
    form = SetPasswordForm(user, request.POST or None)
    if form.is_valid():
        proven = addresses.used(user, token)
        form.save()
        if proven:
            addresses.confirm(user, proven)
        else:
            addresses.tell(request, user, gettext_lazy("Your password was changed."))
        user.devices.all().delete()
        return redirect("home" if two_step.start(request, user) else "login_check")
    others = [] if user.has_usable_password() else list(services().values())
    if others:
        sso.invite(request, user, token)
    return render(request, "welcome.html", {"form": form, "person": user, "sso": others})


@login_not_required
def forgot(request):
    """Says the same whoever is asked for, and takes as long, so that nobody learns who has an account here."""
    if not mail.ready():
        return redirect("login")
    form, sent = ForgotForm(request.POST or None), False
    if form.is_valid():
        if guesses.may_ask_for_password(request):
            mail.later(addresses.recover, form.cleaned_data["who"], request.META.get("REMOTE_ADDR", ""))
            sent = True
        else:
            form.add_error(None, _("That was asked many times from your address. Try again in 15 minutes."))
    return render(request, "forgot.html", {"form": form, "sent": sent})


@confirm_first
def account_email(request):
    user, form = request.user, AddressForm()
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "again" and user.new_email and mail.ready():
            addresses.ask_and_say(request, user)
            return redirect("account_email")
        if action == "drop" and user.email:
            user.new_email = ""
            user.save(update_fields=["new_email"])
            messages.success(request, _("Forgotten."))
            return redirect("account_email")
        form = AddressForm(request.POST)
        if form.is_valid():
            address = form.cleaned_data["address"]
            if address == user.email:
                messages.success(request, _("That is your address already."))
                return redirect("account_email")
            user.new_email = address
            user.save(update_fields=["new_email"])
            if mail.ready():
                addresses.ask_and_say(request, user)
            else:
                messages.warning(request, _("Kept, but it can't be confirmed until this server can send email."))
            return redirect("account_email")
    return render(request, "account_email.html", {"form": form, "can_send": mail.ready()})


def address_needed(request):
    """For someone whose account is from before every one had an address. It doesn't ask for their password, since
    they may have forgotten that. Confirming the address does."""
    user = request.user
    after = asked.after(request) or "home"
    if user.has_address:
        return redirect(after)
    form = AddressForm(request.POST or None)
    if form.is_valid():
        user.new_email = form.cleaned_data["address"]
        user.save(update_fields=["new_email"])
        if mail.ready():
            addresses.ask_and_say(request, user)
        return redirect(after)
    return render(request, "address_needed.html", {"form": form, "can_send": mail.ready()})


@confirm_first
def email_confirm(request, token):
    """Where the link in an email leads. It only works for whoever is signed in to the account that asked for
    it, so nobody can have their own address confirmed for someone else's account. An address opens the account, so
    an open browser alone isn't enough to add one."""
    user = request.user
    if not user.new_email or not addresses.CONFIRM.check_token(user, token):
        messages.error(
            request, _("That link no longer works, or isn't for “%(username)s”.") % {"username": user.username}
        )
        return redirect("account")
    before, address = user.email, user.new_email
    if addresses.confirm(user, address):
        if before:
            addresses.tell(
                request,
                user,
                gettext_lazy("Your email address was changed to %(address)s."),
                to=before,
                address=address,
            )
        messages.success(
            request,
            _("%(address)s is confirmed. You can sign in and get a new password with it.") % {"address": address},
        )
    else:
        messages.error(
            request,
            _("Another account here already uses %(address)s, so it can't be used for this one.")
            % {"address": address},
        )
    return redirect("account")


def _ways_in(request) -> dict:
    return {
        "passkeys": request.user.passkeys.all(),
        "site": two_step.site(request),
        "passkeys_work": two_step.passkeys_work(request),
        "devices": devices.current(request.user),
        "this_device": request.session[devices.TOKEN],
        "codes_left": request.user.recovery_codes.count(),
        "programs": tokens.of(request.user),
        **sso.for_account(request.user),
    }


def account(request):
    profile = ProfileForm(instance=request.user)
    # Someone who came from another service may not have one yet.
    first = not request.user.has_usable_password()
    password_form = SetPasswordForm if first else PasswordChangeForm
    password = password_form(request.user)
    if request.method == "POST":
        if request.POST.get("form") == "password":
            if first and not two_step.confirmed(request):
                return confirm_and_redo(request, "account")
            try:
                two_step.count_try(request.user)
            except two_step.Refused as refused:
                messages.error(request, str(refused))
                return redirect("account")
            password = password_form(request.user, request.POST)
            if "old_password" not in password.errors:
                two_step.clear_tries(request.user)
            if password.is_valid():
                update_session_auth_hash(request, password.save())
                devices.end_others(request)
                addresses.tell(request, request.user, gettext_lazy("Your password was changed."))
                messages.success(request, _("Password changed. Everywhere else you were signed in is signed out."))
                return redirect("account")
            request.user.refresh_from_db()
        else:
            profile = ProfileForm(request.POST, instance=request.user)
            if profile.is_valid():
                profile.save()
                translation.activate(languages.of(request.user))
                messages.success(request, _("Saved."))
                return redirect("account")
            request.user.refresh_from_db()
    # Django puts the cursor here, which would scroll past everything above it.
    for field in password.fields.values():
        field.widget.attrs.pop("autofocus", None)
    return render(
        request,
        "account.html",
        {
            "profile": profile,
            "password": password,
            "emails": notices.choices(request.user),
            "themes": branding.samples(siteconfig.values()),
            **_ways_in(request),
        },
    )


@never_cache
@confirm_first
def account_delete(request):
    with transaction.atomic():
        # One at a time, so that two people who run the server can't both leave it to the other.
        list(held(User.objects.filter(is_staff=True).order_by("pk")))
        kept = looking_after.alone_with(request.user)
        needed = only_admin(request.user)
        form = LeaveForm(request.POST or None, person=request.user)
        gone = not kept and not needed and form.is_valid()
        if gone:
            form.leave()
    if gone:
        logout(request)
        messages.success(request, _("Your account and everything that was yours are deleted."))
        return redirect("login")
    alone = not User.objects.exclude(pk=request.user.pk).exists()
    page = {"form": form, "kept": looking_after.says_who(kept), "only_admin": needed, "alone": alone}
    return render(request, "account_delete.html", page)


def _everyone():
    return User.objects.order_by("name", "username").prefetch_related("passkeys", "identities")


def password_link(request, user) -> str:
    uid = urlsafe_base64_encode(str(user.pk).encode())
    return request.build_absolute_uri(reverse("welcome", args=[uid, addresses.SHOWN.make_token(user)]))


def _people_page(request, form=None, link_for=None):
    return render(
        request,
        "people.html",
        {
            "form": form or PersonForm(),
            "link": link_for and password_link(request, link_for),
            "person": link_for,
            "people": _everyone(),
            "can_send": mail.ready(),
        },
    )


def _send_link(request, person):
    """Emails someone a link to choose a password. If that fails, there is one to send in another way."""
    try:
        to = addresses.invite(person)
    except mail.Unsent as error:
        messages.error(request, _("No email was sent to %(person)s. %(error)s") % {"person": person, "error": error})
        return _people_page(request, link_for=person)
    messages.success(
        request, _("%(person)s has a link to choose a password, sent to %(to)s.") % {"person": person, "to": to}
    )
    return redirect("people")


@admin_required
@confirm_first(back="people")
def people(request):
    form = PersonForm(request.POST or None)
    if not form.is_valid():
        return _people_page(request, form)
    form.instance.set_unusable_password()
    person = form.save()
    if person.reachable_at and mail.ready():
        return _send_link(request, person)
    return _people_page(request, link_for=person)


def _still_runs_it(user) -> None:
    """One person at a time changes who runs the server, so that two of them can't take that from each other."""
    running = held(User.objects.filter(is_staff=True, is_active=True).order_by("pk"))
    if user.pk not in [one.pk for one in running]:
        raise PermissionDenied


@admin_required
@confirm_first(back="people")
@require_POST
def person_action(request, pk):
    person = get_object_or_404(User, pk=pk)
    action = request.POST.get("action")
    if action == "link" and not person.looked_after:
        return _people_page(request, link_for=person)
    if action == "email_link" and person.is_active and person.reachable_at:
        return _send_link(request, person)
    if person.looked_after:
        raise Http404  # they have nothing to block or to send a link for: see groups/looking_after.py
    if person == request.user:
        messages.error(request, _("You can't change your own access. Ask another person who runs this server."))
        return redirect("people")
    if action == "two_step_off":
        two_step.turn_off(person)
        addresses.tell(request, person, gettext_lazy("Two-step sign-in was turned off."))
        messages.success(request, _("%(person)s can sign in with just their password now.") % {"person": person})
        return redirect("people")
    if action not in ("admin", "member", "disable", "enable"):
        raise Http404
    with transaction.atomic():
        _still_runs_it(request.user)
        if action in ("admin", "member"):
            person.is_staff = action == "admin"
        else:
            person.is_active = action == "enable"
        person.save()
    done = {
        "admin": _("%(person)s now helps run this server."),
        "member": _("%(person)s no longer runs this server."),
        "disable": _("%(person)s can't sign in any more. Their collections are kept."),
        "enable": _("%(person)s can sign in again."),
    }[action]
    messages.success(request, done % {"person": person})
    return redirect("people")


@never_cache
@admin_required
@confirm_first(back="people")
def person_delete(request, pk):
    """Deletes someone else's account, without telling what they had."""
    person = get_object_or_404(User, pk=pk)
    if person == request.user:
        return redirect("account_delete")
    return delete_someone(request, person, back=reverse("people"))


def delete_someone(request, person, *, back: str):
    """The page for that, for whoever runs the server or looks after this person."""
    with transaction.atomic():
        if not person.looked_after:
            _still_runs_it(request.user)
        elif not held(User.objects.filter(pk=person.pk, looked_after=True)).first():
            raise Clash  # someone else let them sign in just now, or deleted them
        kept = looking_after.alone_with(person)
        form = RemoveForm(request.POST or None, person=person)
        if gone := not kept and form.is_valid():
            form.leave()
    if gone:
        signing_in.warning("%r deleted the account %r", request.user.username, person.username)
        if person.looked_after:
            messages.success(request, _("%(person)s is deleted.") % {"person": person})
        else:
            messages.success(request, _("%(person)s's account is deleted.") % {"person": person})
        return redirect(back)
    page = {"form": form, "person": person, "kept": looking_after.says_who(kept), "back": back}
    return render(request, "person_delete.html", page)


# ---- where someone is signed in


@require_POST
def device_end(request, pk):
    device = get_object_or_404(request.user.devices, pk=pk)
    if device.token == request.session[devices.TOKEN]:
        logout(request)
        return redirect("login")
    device.delete()
    messages.success(request, _("%(device)s is signed out.") % {"device": device})
    return redirect("account")


@require_POST
def devices_end(request):
    devices.end_others(request)
    messages.success(request, _("You're signed out everywhere else."))
    return redirect("account")


# ---- the second step of signing in


@login_not_required
@never_cache
def login_check(request):
    user, after = two_step.pending(request)
    if user is None:
        return redirect("home" if request.user.is_authenticated else "login")
    error = None
    if request.method == "POST":
        try:
            if recovery := request.POST.get("recovery"):
                two_step.use_recovery_code(user, recovery)
                left = user.recovery_codes.count()
                messages.warning(
                    request,
                    _("You used a recovery code. %(left)s left. You can make new ones on your account page.")
                    % {"left": left},
                )
            else:
                two_step.use_code(user, request.POST.get("code", ""))
            two_step.finish(request, user)
            return redirect(after or "home")
        except two_step.Refused as refused:
            error = str(refused)
    here = two_step.site(request)
    sites = set(user.passkeys.values_list("site", flat=True))
    return render(
        request,
        "login_check.html",
        {
            "person": user,
            "error": error,
            "recovering": "recovery" in request.POST,
            "passkeys": here in sites and two_step.passkeys_work(request),
            "elsewhere": sorted(sites - {here}) if here not in sites else [],
        },
    )


@login_not_required
@require_POST
def passkey_options(request):
    """What a browser needs before it can ask someone for their passkey."""
    return HttpResponse(two_step.passkey_use_options(request), content_type="application/json")


@login_not_required
@require_POST
def passkey_use(request):
    """Signs in with a passkey, or confirms who is there when someone is signed in already."""
    back = "confirm" if request.user.is_authenticated else "login"
    try:
        user = two_step.passkey_check(request, request.POST.get("answer", ""))
        if request.user.is_authenticated and user != request.user:
            raise two_step.Refused(_("That passkey is for another account."))
    except two_step.Refused as refused:
        messages.error(request, str(refused))
        return redirect(back)
    if request.user.is_authenticated:
        two_step.confirm(request)
        return redirect(request.session.pop("confirming", "account"))
    _user, after = two_step.pending(request)
    wanted = request.POST.get("next", "")
    if url_has_allowed_host_and_scheme(wanted, {request.get_host()}, require_https=request.is_secure()):
        after = after or wanted
    two_step.finish(request, user)
    return redirect(after or "home")


def confirm(request):
    error = None
    if request.method == "POST":
        try:
            two_step.count_try(request.user)
            if not request.user.check_password(request.POST.get("password", "")):
                raise two_step.Refused(_("That password isn't right."))
            two_step.clear_tries(request.user)
            # A password that was kept in an older way is now kept in today's, which would end this session too.
            if request.user.get_session_auth_hash() != request.session.get(HASH_SESSION_KEY):
                update_session_auth_hash(request, request.user)
            two_step.confirm(request)
            return redirect(request.session.pop("confirming", "account"))
        except two_step.Refused as refused:
            error = str(refused)
    works = two_step.passkeys_work(request)
    mine = works and request.user.passkeys.filter(site=two_step.site(request)).exists()
    page = {"error": error, "passkeys": mine, "sso": sso.for_account(request.user)["sso_confirm"]}
    return render(request, "confirm.html", page)


def _added(request, what: str):
    """Shows new recovery codes after the first way in was added, or goes back to the account page."""
    addresses.tell(request, request.user, gettext_lazy("%(name)s was added to your ways to sign in."), name=what)
    if codes := two_step.turned_on(request.user):
        return render(request, "recovery_codes.html", {"codes": "\n".join(codes), "what": what})
    messages.success(request, _("%(what)s added.") % {"what": what})
    return redirect("account")


def two_step_needed(request):
    if not two_step.must_add(request):
        return redirect("home")
    return render(request, "two_step_needed.html", {"passkeys_work": two_step.passkeys_work(request)})


@never_cache
@confirm_first
def authenticator(request):
    user = request.user
    if user.totp_secret:
        return redirect("account")
    secret = request.session.setdefault("new_totp", two_step.new_secret())
    error = None
    if request.method == "POST":
        step = two_step.matching_step(secret, request.POST.get("code", ""))
        if step is not None:
            user.totp_secret, user.totp_step = secret, step
            user.save(update_fields=["totp_secret", "totp_step"])
            del request.session["new_totp"]
            return _added(request, gettext_lazy("Authenticator app"))
        error = _("That code isn't right. Check that your phone's clock is set by itself, and try the next code.")
    address = two_step.totp_address(secret, user, siteconfig.get("site_name"))
    picture = segno.make(address, error="m").svg_inline(scale=5, border=4, light="#fff", dark="#1f1428")
    key = " ".join(secret[i : i + 4] for i in range(0, len(secret), 4))
    return render(request, "authenticator.html", {"picture": mark_safe(picture), "key": key, "error": error})


@confirm_first
@require_POST
def authenticator_remove(request):
    request.user.totp_secret = ""
    request.user.save(update_fields=["totp_secret"])
    two_step.tidy(request.user)
    addresses.tell(request, request.user, gettext_lazy("Your authenticator app was removed."))
    messages.success(request, _("Authenticator app removed."))
    return redirect("account")


@confirm_first
@require_POST
def passkey_new_options(request):
    options = two_step.passkey_new_options(request, siteconfig.get("site_name"))
    return HttpResponse(options, content_type="application/json")


@never_cache
@confirm_first
@require_POST
def passkey_new(request):
    try:
        two_step.passkey_add(request, request.POST.get("answer", ""), request.POST.get("name", ""))
    except two_step.Refused as refused:
        messages.error(request, str(refused))
        return redirect("account")
    return _added(request, gettext_lazy("Passkey"))


@confirm_first
@require_POST
def passkey_remove(request, pk):
    passkey = get_object_or_404(request.user.passkeys, pk=pk)
    if not ways_left(request.user, without=passkey):
        messages.error(request, _("That is your only way in. Choose a password first."))
        return redirect("account")
    passkey.delete()
    two_step.tidy(request.user)
    addresses.tell(request, request.user, gettext_lazy("Your passkey “%(name)s” was removed."), name=str(passkey))
    messages.success(
        request, _("“%(passkey)s” removed. You can delete it from your device too.") % {"passkey": passkey}
    )
    return redirect("account")


@never_cache
@confirm_first
@require_POST
def recovery_codes(request):
    if not request.user.two_step:
        return redirect("account")
    codes = two_step.new_recovery_codes(request.user)
    return render(request, "recovery_codes.html", {"codes": "\n".join(codes)})
