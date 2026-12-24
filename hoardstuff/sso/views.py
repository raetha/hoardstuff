import time

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from hoardstuff import https, mail, siteconfig
from hoardstuff.accounts import addresses, guesses, two_step
from hoardstuff.accounts.access import admin_required, confirm_first
from hoardstuff.accounts.forms import PersonForm
from hoardstuff.accounts.models import User
from hoardstuff.plugins.web import ServiceError
from hoardstuff.siteconfig.views import rows, save_rows

from . import Service, issuer, openid, services, ways_left
from .models import Identity

NEWCOMER = "sso_newcomer"  # in the session: somebody from a service whom no account here belongs to yet
INVITED = "sso_invited"  # in the session: the password link someone came with


def _service(key: str) -> Service:
    try:
        return services()[key]
    except KeyError:
        raise Http404 from None


# ---- there and back


@login_not_required
@never_cache
def start(request, service):
    """Sends someone to the service. A link and not a form, since the page policy keeps forms on this site."""
    service = _service(service)
    known = request.user.is_authenticated
    if not guesses.may_go_elsewhere(request):
        messages.error(request, _("Too many tries. Wait 15 minutes, then try again."))
        return redirect("account" if known else "login")
    after = request.GET.get("next", "")
    if not url_has_allowed_host_and_scheme(after, {request.get_host()}, require_https=request.is_secure()):
        after = ""
    try:
        there = openid.start(request, service, after, again=known and "again" in request.GET)
    except ServiceError as error:
        messages.error(request, str(error))
        return redirect("account" if known else "login")
    if not known:
        # Anyone can come here, so what is kept for them doesn't stay for weeks. Signing in undoes it.
        request.session.set_expiry(openid.ANSWER_WITHIN)
    return redirect(there)


@login_not_required
@never_cache
def back(request, service):
    service = _service(service)
    known = request.user.is_authenticated
    try:
        somebody, after = openid.finish(request, service)
    except (openid.Refused, ServiceError) as error:
        messages.error(request, str(error))
        return redirect("account" if known else "login")
    digest = Identity.digest_of(somebody.issuer, somebody.subject)
    identity = Identity.objects.select_related("user").filter(digest=digest).first()
    if identity is None:
        _hold(request, service, somebody, digest)
        return redirect("sso_link" if known else "sso_new")
    if known:
        return _confirm(request, service, somebody, identity)
    if not identity.user.is_active:
        messages.error(request, _("Your account here is blocked. Ask whoever runs this server."))
        return redirect("login")
    label = somebody.label or identity.label
    Identity.objects.filter(pk=identity.pk).update(last_used=timezone.now(), label=label)
    if somebody.email_checked:
        addresses.offer(identity.user, somebody.email)
    return _sign_in(request, service, identity.user, after, somebody.just_now)


def _sign_in(request, service: Service, user, after: str = "", just_now: bool = False):
    if service.both_steps:
        two_step.finish(request, user)
        request.session["sso_both_steps"] = True  # for two_step.must_add
    elif not two_step.start(request, user, after):
        return redirect("login_check")
    if not _proof_enough(user, just_now):
        # They may only have clicked, in a browser that is still signed in there.
        two_step.unconfirm(request)
    return redirect(after or "home")


def _proof_enough(user, just_now: bool) -> bool:
    """Whether coming from a service shows that it's really them, for changing how they sign in. Someone with
    no password or passkey has nothing better to show."""
    return just_now or not (user.has_usable_password() or user.passkeys.exists())


def _confirm(request, service: Service, somebody: openid.Somebody, identity: Identity):
    if identity.user != request.user:
        messages.error(request, _("That %(name)s account is linked to someone else here.") % {"name": service.name})
        return redirect("account")
    if not _proof_enough(request.user, somebody.just_now):
        messages.error(
            request,
            _("%(name)s didn't ask who you are again. Use your password or passkey instead.") % {"name": service.name},
        )
        return redirect("confirm")
    two_step.confirm(request)
    return redirect(request.session.pop("confirming", "account"))


# ---- somebody new


def _hold(request, service: Service, somebody: openid.Somebody, digest: str) -> None:
    request.session[NEWCOMER] = {
        "service": service.key,
        "issuer": somebody.issuer,
        "digest": digest,
        "label": somebody.label,
        "username": somebody.username,
        "name": somebody.name,
        "email": somebody.email,
        "email_checked": somebody.email_checked,
        "just_now": somebody.just_now,
        "at": time.time(),
    }


def _held(request) -> tuple[Service | None, dict]:
    held = request.session.get(NEWCOMER)
    if held and time.time() - held["at"] < openid.ANSWER_WITHIN and (service := services().get(held["service"])):
        return service, held
    return None, {}


def _link(request, user, held: dict) -> bool:
    """Makes the link, unless that account was linked a moment ago."""
    del request.session[NEWCOMER]
    try:
        with transaction.atomic():
            Identity.objects.create(
                user=user, issuer=held["issuer"], digest=held["digest"], label=held["label"], last_used=timezone.now()
            )
    except IntegrityError:
        return False
    return True


def invite(request, user, token: str) -> None:
    """Remembers that someone has the link to choose their first password, so they can use a service instead."""
    request.session[INVITED] = {"user": user.pk, "token": token}


def _invited(request):
    held = request.session.get(INVITED) or {}
    user = User.objects.filter(pk=held.get("user"), is_active=True).first()
    if user and not user.has_usable_password() and addresses.opens(user, held["token"]):
        return user
    return None


def _free_username(wanted: str) -> str:
    wanted = wanted.lower()[:150]
    try:
        UnicodeUsernameValidator()(wanted)
    except ValidationError:
        return ""
    return "" if User.objects.filter(username=wanted).exists() else wanted


@login_not_required
@never_cache
def new(request):
    """For somebody from a service whom HoardStuff doesn't know: link an account they have, or make one."""
    service, held = _held(request)
    if request.user.is_authenticated:
        return redirect("sso_link" if service else "home")
    if service is None:
        messages.error(request, _("That took too long. Please try again."))
        return redirect("login")
    invited, form = _invited(request), None
    if invited:
        if request.method == "POST":
            proven = addresses.used(invited, request.session[INVITED]["token"])
            if _link(request, invited, held):
                request.session.pop(INVITED)
                if proven:
                    addresses.confirm(invited, proven)
                elif held["email_checked"]:
                    addresses.offer(invited, held["email"])
                return _sign_in(request, service, invited, just_now=held["just_now"])
            messages.error(request, _("That account was linked already. Sign in with it."))
            return redirect("login")
    elif service.new_accounts:
        first = {"name": held["name"][:80], "username": _free_username(held["username"]), "address": held["email"]}
        form = PersonForm(request.POST or None, initial=first)
        if form.is_valid():
            if not guesses.may_sign_up(request):
                form.add_error(None, _("Too many new accounts came from your address. Try again in 15 minutes."))
            elif user := _new_account(request, form, held):
                login(request, user)
                if service.both_steps:
                    request.session["sso_both_steps"] = True
                if user.new_email == held["email"].lower() and held["email_checked"]:
                    addresses.confirm(user, user.new_email)
                elif mail.ready():
                    addresses.ask(user)
                    messages.success(
                        request,
                        _("We sent a link to %(new_email)s. Open it to confirm that address.")
                        % {"new_email": user.new_email},
                    )
                return redirect("home")
            else:
                messages.error(request, _("That account was linked already. Sign in with it."))
                return redirect("login")
    page = {"service": service, "label": held["label"], "invited": invited, "form": form}
    return render(request, "sso_new.html", page)


def _new_account(request, form, held: dict):
    form.instance.set_unusable_password()
    with transaction.atomic():
        user = form.save()
        if _link(request, user, held):
            return user
        transaction.set_rollback(True)
    return None


@never_cache
@confirm_first
def link(request):
    """Asks before linking: whoever signed in to the service in this browser may be someone else."""
    service, held = _held(request)
    if service is None:
        messages.error(request, _("That took too long. Please start linking again."))
        return redirect("account")
    if request.method == "POST":
        if "no" in request.POST:
            del request.session[NEWCOMER]
        elif _link(request, request.user, held):
            addresses.tell(
                request, request.user, gettext_lazy("%(name)s was added to your ways to sign in."), name=service.name
            )
            messages.success(request, _("You can sign in with %(name)s now.") % {"name": service.name})
        else:
            messages.error(request, _("That %(name)s account is linked already.") % {"name": service.name})
        return redirect("account")
    return render(request, "sso_link.html", {"service": service, "label": held["label"]})


@confirm_first
@require_POST
def unlink(request, pk):
    identity = get_object_or_404(request.user.identities, pk=pk)
    if not ways_left(request.user, without=identity):
        messages.error(request, _("That is your only way in. Choose a password or add a passkey first."))
    else:
        identity.delete()
        addresses.tell(
            request, request.user, gettext_lazy("“%(name)s” was removed from your ways to sign in."), name=str(identity)
        )
        messages.success(request, _("“%(identity)s” no longer signs you in here.") % {"identity": identity})
    return redirect("account")


def for_account(user) -> dict:
    """What the account and confirm pages say about it."""
    known = {service.issuer.rstrip("/"): service for service in services().values()}
    mine = list(user.identities.all())
    for identity in mine:
        identity.service = known.get(identity.issuer.rstrip("/"))
    usable = {identity.service.key: identity.service for identity in mine if identity.service}
    only = not user.has_usable_password() and not user.passkeys.exists()
    return {
        "identities": mine,
        "sso": [service for service in known.values() if service.key not in usable],
        "sso_confirm": [service for service in usable.values() if service.asks_again or only],
    }


# ---- settings


@never_cache
@admin_required
@confirm_first(back="sso_settings")
def settings(request):
    if request.method == "POST":
        try:
            address = issuer(request.POST.get("sso_issuer", ""))
        except ValueError as error:
            messages.error(request, str(error))
            return redirect("sso_settings")
        for group in ("sso", "google"):
            save_rows(request, group)
        if not siteconfig.OPTIONS["sso_issuer"].pinned:
            siteconfig.save("sso_issuer", address)
        messages.success(request, _("Settings saved."))
        for service in services().values():
            try:
                openid.about(service, fresh=True)
            except ServiceError as error:
                messages.error(request, _("Signing in with it doesn't work yet. %(error)s") % {"error": error})
        return redirect("sso_settings")
    here = f"{request.scheme}://{request.get_host()}"
    public = siteconfig.get("url") if https.host() else ""
    return render(
        request,
        "sso_settings.html",
        {
            "own": rows("sso"),
            "google": rows("google"),
            "bases": list(dict.fromkeys(filter(None, (public.rstrip("/"), here)))),
        },
    )
