import logging

import segno
from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.forms import PasswordChangeForm, SetPasswordForm
from django.contrib.auth.tokens import default_token_generator
from django.contrib.auth.views import LoginView
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme, urlsafe_base64_decode, urlsafe_base64_encode
from django.utils.safestring import mark_safe
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from hoardstuff import siteconfig
from hoardstuff.siteconfig import branding

from . import devices, guesses, two_step
from .access import admin_required, confirm_first, setup_code
from .forms import FirstAccountForm, LoginForm, NewAccountForm, PersonForm, ProfileForm
from .leaving import LeaveForm, RemoveForm, only_admin
from .models import User

log = logging.getLogger("hoardstuff.setup")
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
            open_signup=siteconfig.enabled("open_signup"), passkeys=two_step.passkeys_work(self.request), **kwargs
        )


@login_not_required
def setup(request):
    """Makes the first account, which runs the server. Gone once any account exists."""
    if User.objects.exists():
        return redirect("home")
    form = FirstAccountForm(request.POST or None)
    if request.method == "GET":
        log.warning("The first account runs this server. The setup code for it is %s", setup_code())
    if form.is_valid():
        with transaction.atomic():
            form.instance.is_staff = True
            user = form.save()
        login(request, user)
        return redirect("home")
    return render(request, "signup.html", {"form": form, "first": True})


@login_not_required
def signup(request):
    if not siteconfig.enabled("open_signup"):
        raise Http404
    form = NewAccountForm(request.POST or None)
    if form.is_valid():
        if guesses.may_sign_up(request):
            login(request, form.save())
            return redirect("home")
        form.add_error(None, "Too many new accounts came from your address. Try again in 15 minutes.")
    return render(request, "signup.html", {"form": form})


@login_not_required
def welcome(request, uid, token):
    """Where a link from the People page leads: the person picks their own password."""
    try:
        user = User.objects.get(pk=int(urlsafe_base64_decode(uid)), is_active=True)
    except ValueError, OverflowError, User.DoesNotExist:
        user = None
    if user is None or not default_token_generator.check_token(user, token):
        return render(request, "link_expired.html", status=410)
    form = SetPasswordForm(user, request.POST or None)
    if form.is_valid():
        form.save()
        user.devices.all().delete()
        return redirect("home" if two_step.start(request, user) else "login_check")
    return render(request, "welcome.html", {"form": form, "person": user})


def _ways_in(request) -> dict:
    return {
        "passkeys": request.user.passkeys.all(),
        "site": two_step.site(request),
        "passkeys_work": two_step.passkeys_work(request),
        "devices": devices.current(request.user),
        "this_device": request.session[devices.TOKEN],
        "codes_left": request.user.recovery_codes.count(),
    }


def account(request):
    profile = ProfileForm(instance=request.user)
    password = PasswordChangeForm(request.user)
    if request.method == "POST":
        if request.POST.get("form") == "password":
            try:
                two_step.count_try(request.user)
            except two_step.Refused as refused:
                messages.error(request, str(refused))
                return redirect("account")
            password = PasswordChangeForm(request.user, request.POST)
            if "old_password" not in password.errors:
                two_step.clear_tries(request.user)
            if password.is_valid():
                update_session_auth_hash(request, password.save())
                devices.end_others(request)
                messages.success(request, "Password changed. Everywhere else you were signed in is signed out.")
                return redirect("account")
            request.user.refresh_from_db()
        else:
            profile = ProfileForm(request.POST, instance=request.user)
            if profile.is_valid():
                profile.save()
                messages.success(request, "Saved.")
                return redirect("account")
            request.user.refresh_from_db()
    # Django puts the cursor here, which would scroll past everything above it.
    password.fields["old_password"].widget.attrs.pop("autofocus", None)
    return render(
        request,
        "account.html",
        {
            "profile": profile,
            "password": password,
            "site_style": branding.style(siteconfig.values()),
            **_ways_in(request),
        },
    )


@never_cache
@confirm_first
def account_delete(request):
    with transaction.atomic():
        # One at a time, so that two people who run the server can't both leave it to the other.
        list(User.objects.select_for_update().filter(is_staff=True).order_by("pk"))
        needed = only_admin(request.user)
        form = LeaveForm(request.POST or None, person=request.user)
        gone = not needed and form.is_valid()
        if gone:
            form.leave()
    if gone:
        logout(request)
        messages.success(request, "Your account and everything that was yours are deleted.")
        return redirect("login")
    alone = not User.objects.exclude(pk=request.user.pk).exists()
    return render(request, "account_delete.html", {"form": form, "only_admin": needed, "alone": alone})


def _everyone():
    return User.objects.order_by("name", "username").prefetch_related("passkeys")


def _password_link(request, user) -> str:
    uid = urlsafe_base64_encode(str(user.pk).encode())
    return request.build_absolute_uri(reverse("welcome", args=[uid, default_token_generator.make_token(user)]))


@admin_required
@confirm_first(back="people")
def people(request):
    form = PersonForm(request.POST or None)
    link = person = None
    if form.is_valid():
        form.instance.set_unusable_password()
        person = form.save()
        link = _password_link(request, person)
        form = PersonForm()
    return render(
        request,
        "people.html",
        {"form": form, "link": link, "person": person, "people": _everyone()},
    )


@admin_required
@confirm_first(back="people")
@require_POST
def person_action(request, pk):
    person = get_object_or_404(User, pk=pk)
    action = request.POST.get("action")
    if action == "link":
        return render(
            request,
            "people.html",
            {
                "form": PersonForm(),
                "link": _password_link(request, person),
                "person": person,
                "people": _everyone(),
            },
        )
    if person == request.user:
        messages.error(request, "You can't change your own access. Ask another person who runs this server.")
        return redirect("people")
    if action == "two_step_off":
        two_step.turn_off(person)
        messages.success(request, f"{person} can sign in with just their password now.")
        return redirect("people")
    if action in ("admin", "member"):
        person.is_staff = action == "admin"
    elif action in ("disable", "enable"):
        person.is_active = action == "enable"
    else:
        raise Http404
    person.save()
    done = {
        "admin": "now helps run this server",
        "member": "no longer runs this server",
        "disable": "can't sign in any more. Their collections are kept",
        "enable": "can sign in again",
    }[action]
    messages.success(request, f"{person} {done}.")
    return redirect("people")


@never_cache
@admin_required
@confirm_first(back="people")
def person_delete(request, pk):
    """Deletes someone else's account, without telling what they had."""
    person = get_object_or_404(User, pk=pk)
    if person == request.user:
        return redirect("account_delete")
    with transaction.atomic():
        # One at a time, so that two people who run the server can't delete each other.
        running = User.objects.select_for_update().filter(is_staff=True).order_by("pk")
        if request.user.pk not in [one.pk for one in running]:
            raise PermissionDenied
        form = RemoveForm(request.POST or None, person=person)
        if gone := form.is_valid():
            form.leave()
    if gone:
        signing_in.warning("%r deleted the account %r", request.user.username, person.username)
        messages.success(request, f"{person}'s account is deleted.")
        return redirect("people")
    return render(request, "person_delete.html", {"form": form, "person": person})


# ---- where someone is signed in


@require_POST
def device_end(request, pk):
    device = get_object_or_404(request.user.devices, pk=pk)
    if device.token == request.session[devices.TOKEN]:
        logout(request)
        return redirect("login")
    device.delete()
    messages.success(request, f"{device} is signed out.")
    return redirect("account")


@require_POST
def devices_end(request):
    devices.end_others(request)
    messages.success(request, "You're signed out everywhere else.")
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
                    request, f"You used a recovery code. {left} left. You can make new ones on your account page."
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
            raise two_step.Refused("That passkey is for another account.")
    except two_step.Refused as refused:
        messages.error(request, str(refused))
        return redirect(back)
    if request.user.is_authenticated:
        two_step.confirm(request)
        return redirect(request.session.pop("confirming", "account"))
    _, after = two_step.pending(request)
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
                raise two_step.Refused("That password isn't right.")
            two_step.clear_tries(request.user)
            two_step.confirm(request)
            return redirect(request.session.pop("confirming", "account"))
        except two_step.Refused as refused:
            error = str(refused)
    works = two_step.passkeys_work(request)
    mine = works and request.user.passkeys.filter(site=two_step.site(request)).exists()
    return render(request, "confirm.html", {"error": error, "passkeys": mine})


def _added(request, what: str):
    """Shows new recovery codes after the first way in was added, or goes back to the account page."""
    if codes := two_step.turned_on(request.user):
        return render(request, "recovery_codes.html", {"codes": "\n".join(codes), "what": what})
    messages.success(request, f"{what} added.")
    return redirect("account")


def two_step_needed(request):
    if not two_step.must_add(request.user):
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
            return _added(request, "Authenticator app")
        error = "That code isn't right. Check that your phone's clock is set by itself, and try the next code."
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
    messages.success(request, "Authenticator app removed.")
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
    return _added(request, "Passkey")


@confirm_first
@require_POST
def passkey_remove(request, pk):
    passkey = get_object_or_404(request.user.passkeys, pk=pk)
    passkey.delete()
    two_step.tidy(request.user)
    messages.success(request, f"“{passkey}” removed. You can delete it from your device too.")
    return redirect("account")


@never_cache
@confirm_first
@require_POST
def recovery_codes(request):
    if not request.user.two_step:
        return redirect("account")
    codes = two_step.new_recovery_codes(request.user)
    return render(request, "recovery_codes.html", {"codes": "\n".join(codes)})
