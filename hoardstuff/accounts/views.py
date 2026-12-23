import logging

import segno
from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.forms import PasswordChangeForm, SetPasswordForm
from django.contrib.auth.views import LoginView
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme, urlsafe_base64_decode, urlsafe_base64_encode
from django.utils.safestring import mark_safe
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from hoardstuff import mail, siteconfig
from hoardstuff.siteconfig import branding
from hoardstuff.sso import services, ways_left
from hoardstuff.sso import views as sso

from . import addresses, devices, guesses, two_step
from .access import admin_required, confirm_first, setup_code
from .forms import AddressForm, FirstAccountForm, ForgotForm, LoginForm, NewAccountForm, PersonForm, ProfileForm
from .leaving import LeaveForm, only_admin
from .models import User

log = logging.getLogger("hoardstuff.setup")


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
            user = form.save()
            login(request, user)
            if user.new_email and mail.ready():
                _ask(request, user)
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
    if user is None or not addresses.opens(user, token):
        return render(request, "link_expired.html", {"can_recover": mail.ready()}, status=410)
    form = SetPasswordForm(user, request.POST or None)
    if form.is_valid():
        proven = addresses.used(user, token)
        form.save()
        if proven:
            addresses.confirm(user, proven)
        else:
            addresses.tell(request, user, "Your password was changed.")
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
            form.add_error(None, "That was asked many times from your address. Try again in 15 minutes.")
    return render(request, "forgot.html", {"form": form, "sent": sent})


def _ask(request, user) -> None:
    if addresses.ask(user):
        messages.success(request, f"We sent a link to {user.new_email}. Open it to confirm that address.")
    else:
        messages.error(request, "That's a lot of emails. Try again in 15 minutes.")


@confirm_first
def account_email(request):
    user, form = request.user, AddressForm()
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "again" and user.new_email and mail.ready():
            _ask(request, user)
            return redirect("account_email")
        if action == "drop":
            user.new_email = ""
            user.save(update_fields=["new_email"])
            messages.success(request, "Forgotten.")
            return redirect("account_email")
        if action == "remove":
            before, user.email, user.new_email = user.email, None, ""
            user.save(update_fields=["email", "new_email"])
            if before:
                addresses.tell(request, user, "Your email address was removed.", to=before)
            messages.success(request, "Your email address is removed.")
            return redirect("account_email")
        form = AddressForm(request.POST)
        if form.is_valid():
            address = form.cleaned_data["address"]
            if address == user.email:
                messages.success(request, "That is your address already.")
                return redirect("account_email")
            user.new_email = address
            user.save(update_fields=["new_email"])
            if mail.ready():
                _ask(request, user)
            else:
                messages.warning(request, "Kept, but it can't be confirmed until this server can send email.")
            return redirect("account_email")
    return render(request, "account_email.html", {"form": form, "can_send": mail.ready()})


def email_confirm(request, token):
    """Where the link in an email leads. It only works for whoever is signed in to the account that asked for
    it, so nobody can have their own address confirmed for someone else's account."""
    user = request.user
    if not user.new_email or not addresses.CONFIRM.check_token(user, token):
        messages.error(request, f"That link no longer works, or isn't for “{user.username}”.")
        return redirect("account")
    before, address = user.email, user.new_email
    if addresses.confirm(user, address):
        if before:
            addresses.tell(request, user, f"Your email address was changed to {address}.", to=before)
        messages.success(request, f"{address} is confirmed. You can sign in and get a new password with it.")
    else:
        messages.error(request, f"Another account here already uses {address}, so it can't be used for this one.")
    return redirect("account")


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
            form.add_error(None, "That was asked many times from your address. Try again in 15 minutes.")
    return render(request, "forgot.html", {"form": form, "sent": sent})


def _ask(request, user) -> None:
    if addresses.ask(user):
        messages.success(request, f"We sent a link to {user.new_email}. Open it to confirm that address.")
    else:
        messages.error(request, "That's a lot of emails. Try again in 15 minutes.")


@confirm_first
def account_email(request):
    user, form = request.user, AddressForm()
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "again" and user.new_email and mail.ready():
            _ask(request, user)
            return redirect("account_email")
        if action == "drop":
            user.new_email = ""
            user.save(update_fields=["new_email"])
            messages.success(request, "Forgotten.")
            return redirect("account_email")
        if action == "remove":
            before, user.email, user.new_email = user.email, None, ""
            user.save(update_fields=["email", "new_email"])
            if before:
                addresses.tell(request, user, "Your email address was removed.", to=before)
            messages.success(request, "Your email address is removed.")
            return redirect("account_email")
        form = AddressForm(request.POST)
        if form.is_valid():
            address = form.cleaned_data["address"]
            if address == user.email:
                messages.success(request, "That is your address already.")
                return redirect("account_email")
            user.new_email = address
            user.save(update_fields=["new_email"])
            if mail.ready():
                _ask(request, user)
            else:
                messages.warning(request, "Kept, but it can't be confirmed until this server can send email.")
            return redirect("account_email")
    return render(request, "account_email.html", {"form": form, "can_send": mail.ready()})


def email_confirm(request, token):
    """Where the link in an email leads. It only works for whoever is signed in to the account that asked for
    it, so nobody can have their own address confirmed for someone else's account."""
    user = request.user
    if not user.new_email or not addresses.CONFIRM.check_token(user, token):
        messages.error(request, f"That link no longer works, or isn't for “{user.username}”.")
        return redirect("account")
    before, address = user.email, user.new_email
    if addresses.confirm(user, address):
        if before:
            addresses.tell(request, user, f"Your email address was changed to {address}.", to=before)
        messages.success(request, f"{address} is confirmed. You can sign in and get a new password with it.")
    else:
        messages.error(request, f"Another account here already uses {address}, so it can't be used for this one.")
    return redirect("account")


def _ways_in(request) -> dict:
    return {
        "passkeys": request.user.passkeys.all(),
        "site": two_step.site(request),
        "passkeys_work": two_step.passkeys_work(request),
        "devices": devices.current(request.user),
        "this_device": request.session[devices.TOKEN],
        "codes_left": request.user.recovery_codes.count(),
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
                request.session["confirming"] = reverse("account")
                return redirect("confirm")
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
                addresses.tell(request, request.user, "Your password was changed.")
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
    for field in password.fields.values():
        field.widget.attrs.pop("autofocus", None)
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
    return User.objects.order_by("name", "username").prefetch_related("passkeys", "identities")


def _password_link(request, user) -> str:
    uid = urlsafe_base64_encode(str(user.pk).encode())
    return request.build_absolute_uri(reverse("welcome", args=[uid, addresses.SHOWN.make_token(user)]))


def _people_page(request, form=None, link_for=None):
    return render(
        request,
        "people.html",
        {
            "form": form or PersonForm(),
            "link": link_for and _password_link(request, link_for),
            "person": link_for,
            "people": _everyone(),
            "can_send": mail.ready(),
        },
    )


def _send_link(request, person):
    """Emails someone a link to choose a password. If that fails, there is one to send in another way."""
    try:
        messages.success(request, f"{person} has a link to choose a password, sent to {addresses.invite(person)}.")
    except mail.Unsent as error:
        messages.error(request, f"No email was sent to {person}. {error}")
        return _people_page(request, link_for=person)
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


@admin_required
@confirm_first(back="people")
@require_POST
def person_action(request, pk):
    person = get_object_or_404(User, pk=pk)
    action = request.POST.get("action")
    if action == "link":
        return _people_page(request, link_for=person)
    if action == "email_link" and person.is_active and person.reachable_at:
        return _send_link(request, person)
    if person == request.user:
        messages.error(request, "You can't change your own access. Ask another person who runs this server.")
        return redirect("people")
    if action == "two_step_off":
        two_step.turn_off(person)
        addresses.tell(request, person, "Two-step sign-in was turned off.")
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
    page = {"error": error, "passkeys": mine, "sso": sso.for_account(request.user)["sso_confirm"]}
    return render(request, "confirm.html", page)


def _added(request, what: str):
    """Shows new recovery codes after the first way in was added, or goes back to the account page."""
    addresses.tell(request, request.user, f"{what} added to your ways to sign in.")
    if codes := two_step.turned_on(request.user):
        return render(request, "recovery_codes.html", {"codes": "\n".join(codes), "what": what})
    messages.success(request, f"{what} added.")
    return redirect("account")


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
    addresses.tell(request, request.user, "Your authenticator app was removed.")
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
    if not ways_left(request.user, without=passkey):
        messages.error(request, "That is your only way in. Choose a password first.")
        return redirect("account")
    passkey.delete()
    two_step.tidy(request.user)
    addresses.tell(request, request.user, f"Your passkey “{passkey}” was removed.")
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
