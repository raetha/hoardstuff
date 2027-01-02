"""The steps on a new server: the code from the log, the database, the server's settings and the first account."""

import base64
import hashlib
import hmac
import logging
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_not_required
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from hoardstuff import env, packages, siteconfig
from hoardstuff.accounts import access
from hoardstuff.accounts.access import admin_required, setup_code
from hoardstuff.accounts.forms import NewAccountForm
from hoardstuff.accounts.models import User
from hoardstuff.backups import asking, stepping
from hoardstuff.market import catalog, updates
from hoardstuff.siteconfig.views import option_rows, save_options

from . import databases
from .forms import CodeForm, HaveForm, MakeForm

log = logging.getLogger("hoardstuff.setup")

PACKAGES = ("setup_packages", "setup_along")
SETTINGS = ("site_name", "language", "time_zone", "hours", "currency", "currency_code")


def _steps() -> list[str]:
    """After the code. The container's own word on the database leaves nothing to choose."""
    return [*([] if env.get("DATABASE_URL") else ["setup_database"]), "setup_server", *PACKAGES, "setup_account"]


def _done(request):
    """There are accounts. Whoever had them put back from here hears that, and how to go on."""
    if not access.gave_code(request) or asking.now().get("step") != "done":
        return redirect("home")
    if "X-Only-Looking" in request.headers:  # closed.js, which opens the page after this answer
        return redirect("backups")
    messages.success(request, _("The backup is put back. Sign in with the password you had when it was made."))
    answer = redirect("backups")
    answer.delete_cookie(access.SETTING_UP)
    return answer


def step(view):
    """For a page that only whoever gave the code may use, and only until the first account is made."""

    @login_not_required
    @never_cache
    @sensitive_post_parameters()
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if databases.changing():
            return render(request, "setup_wait.html", {"for_database": True})
        if packages.changing() and updates.can_start_again():
            return render(request, "setup_wait.html")
        if User.objects.exists():
            return _done(request)
        if view is not start_page and not access.gave_code(request):
            return redirect("setup")
        if view is not start_page and asking.now().get("step") == "go":
            return stepping.closing(request, back="setup_backup", new=True)
        return view(request, *args, **kwargs)

    return wrapped


def _page(request, template: str, here: str, **about):
    steps = _steps()
    at = steps.index(here)
    back = reverse(steps[at - 1]) if at else ""
    about = {"number": at + 1, "of": len(steps), "back": back} | about
    return render(request, template, about)


def start_page(request):
    if access.gave_code(request):
        return redirect(_steps()[0])
    form = CodeForm(request.POST or None)
    if form.is_valid():
        answer = redirect(_steps()[0])
        access.remember_code(answer)
        return answer
    if request.method == "GET":
        log.warning("The first account runs this server. The setup code for it is %s", setup_code())
    return render(request, "setup.html", {"form": form})


@step
def database(request):
    if "setup_database" not in _steps():
        return redirect("setup_server")
    now = env.database_address(settings.DATA_DIR).partition(":")[0]
    if request.method == "POST":
        kind = request.POST.get("kind", "")
        if kind in databases.KINDS and (kind != now or "another" in request.POST):
            return redirect("setup_other_database", kind)
        if not kind:
            # Nobody has made an account in the database in use, so going back to one that has some is no loss.
            databases.choose("", with_accounts=True)
        return redirect("setup_server")
    return _page(request, "setup_database.html", "setup_database", kinds=databases.KINDS.values(), now=now)


def _suggested_password() -> str:
    """The same each time the page is opened, so that the one in the instructions is still the one in the form."""
    digest = hmac.digest(settings.SECRET_KEY.encode(), b"hoardstuff: a database of its own", hashlib.sha256)
    return base64.b32encode(digest[:15]).decode().lower()


@step
def other_database(request, kind):
    if kind not in databases.KINDS or "setup_database" not in _steps():
        raise Http404
    kind, way = databases.KINDS[kind], request.POST.get("way")
    first = {"port": kind.port, "name": "hoardstuff"}
    password = _suggested_password()
    make = MakeForm(request.POST if way == "make" else None, auto_id="make_%s", initial={**first, "admin": kind.admin})
    have = HaveForm(
        request.POST if way == "have" else None, auto_id="have_%s",
        initial={**first, "user": "hoardstuff", "password": password},
    )  # fmt: skip
    problem, has_accounts = "", False
    for form in (make, have):
        if not form.is_bound or not form.is_valid():
            continue
        given = form.cleaned_data
        there = databases.Server(kind, given["host"], given["port"])
        try:
            if form is make:
                databases.make(there, given["admin"], given["admin_password"], given["name"])
            else:
                address = there.address(given["name"], given["user"], given["password"])
                databases.choose(address, there, with_accounts="with_accounts" in request.POST)
            return redirect("setup_server")
        except databases.Failed as error:
            problem, has_accounts = str(error), isinstance(error, databases.HasAccounts)
    return _page(
        request, "setup_other_database.html", "setup_database", kind=kind, make=make, have=have, way=way,
        problem=problem, has_accounts=has_accounts, commands=kind.commands % password,
    )  # fmt: skip


@step
def server(request):
    options = {key: siteconfig.OPTIONS[key] for key in SETTINGS}
    if request.method == "POST":
        save_options(request, options)
        return redirect("setup_packages")
    saved = set(siteconfig.saved())
    # What the browser says is a better guess than what comes with HoardStuff, but not than what someone chose.
    guess = [key for key in ("language", "time_zone", "hours") if key not in saved and not options[key].pinned]
    if options["time_zone"].default != "UTC":
        guess = [key for key in guess if key != "time_zone"]
    return _page(request, "setup_server.html", "setup_server", rows=option_rows(options), guess=" ".join(guess))


def _to_choose() -> list[catalog.Entry]:
    return [one for one in catalog.every() if one.here and not (one.extra and one.extra.pinned)]


@step
def choose_packages(request):
    """What people here collect, and what else they want. Nothing is on unless they say so. What they tick goes along
    to the next step in the address, and that one saves it."""
    if request.method == "POST":
        ticked = request.POST.getlist("ticked")
        return redirect(reverse("setup_along", query={"ticked": ticked}))
    entries = _to_choose()
    ticked = {*request.GET.getlist("ticked")} if "back" in request.GET else {one.key for one in entries if one.on}
    types = [one for one in entries if one.section == "collections"]
    with_types = {other.key for one in types for other in catalog.goes_with(one, entries)}
    general = [one for one in entries if one.key not in with_types and not catalog.is_for_any(one)]
    more = [
        (name, found)
        for key, name in catalog.SECTIONS.items()
        if key != "collections" and (found := [one for one in general if one.section == key])
    ]
    return _page(
        request, "setup_packages.html", "setup_packages", types=catalog.nested(types), more=more, ticked=ticked
    )


@step
def choose_along(request):
    """What goes with the types they ticked, and is ticked too until they say otherwise."""
    if request.method == "POST":
        catalog.choose({*request.POST.getlist("ticked")})
        if packages.changing():
            updates.start_again()
        return redirect("setup_account")
    entries = _to_choose()
    ticked = {*request.GET.getlist("ticked")}
    ticked |= {one.of for one in entries if one.key in ticked and one.of}
    wanted = [one for one in entries if one.key in ticked]
    types = [one for one in wanted if one.section == "collections"]
    with_it = {one.key: catalog.goes_with(one, entries) for one in types}
    # What they left out here before stays left out, unless another type brings it now.
    asked_for = {other.key for one in types if not one.on for other in with_it[one.key] if not other.waits_for_yes}
    shown, groups = {*ticked}, []
    for one in types:
        if found := [other for other in with_it[one.key] if other.key not in shown]:
            groups.append((one, [(other, other.on or other.key in asked_for) for other in found]))
            shown |= {other.key for other in found}
    if found := [(one, one.on) for one in entries if catalog.is_for_any(one) and one.key not in shown]:
        groups.append((None, found))
    back = reverse("setup_packages", query={"back": "1", "ticked": [one.key for one in wanted]})
    return _page(request, "setup_along.html", "setup_along", wanted=wanted, groups=groups, back=back)


@step
def account(request):
    form = NewAccountForm(request.POST or None)
    if form.is_valid():
        with transaction.atomic():
            form.instance.is_staff = True
            user = form.save()
        if not asking.busy():
            asking.stop()  # they chose to start anew, so one that waits for a yes needn't take room for a day
        login(request, user)
        answer = redirect("setup_ready")
        answer.delete_cookie(access.SETTING_UP)
        return answer
    return _page(request, "setup_account.html", "setup_account", form=form)


# Instead of the steps after the database: a backup has all that they ask for. It goes in the database in use.


@step
def backup(request):
    """Which backup to put back. One that was made on another disk, or sent before, may be here already."""
    now = asking.now()
    if now.get("step") in ("locked", "opening", "ready"):
        return redirect("setup_restore")
    return render(request, "setup_backup.html", {**stepping.choices(), "restoring": now})


@require_POST
@step
def send_backup(request):
    """BodyLimitMiddleware let only whoever gave the code send something this large."""
    return stepping.take_in(request, "", here="setup_restore", back="setup_backup")


@step
def restore(request):
    return stepping.go_on(request, "", here="setup_restore", back="setup_backup", template="setup_restore.html")


@admin_required
def ready(request):
    """What is worth doing next, for whoever just made the first account."""
    return render(request, "setup_ready.html")


start = step(start_page)
