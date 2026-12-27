"""The steps on a new server: the code from the log, the database, the server's settings and the first account."""

import base64
import hashlib
import hmac
import logging
from functools import wraps

from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.decorators import login_not_required
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils.translation import gettext_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters

from hoardstuff import env, packages, siteconfig
from hoardstuff.accounts.access import admin_required, setup_code
from hoardstuff.accounts.forms import NewAccountForm
from hoardstuff.accounts.models import User
from hoardstuff.market import catalog, updates
from hoardstuff.siteconfig.views import option_rows, save_options

from . import databases
from .forms import CodeForm, HaveForm, MakeForm

log = logging.getLogger("hoardstuff.setup")

# Shows that someone gave the code. In a signed cookie and not in the session, which is in the database.
COOKIE, SALT, LASTS = "setup", "hoardstuff: setting up", 24 * 60 * 60
MORE = [
    ("collections", gettext_lazy("Within those types")),
    *((key, name) for key, name in catalog.SECTIONS.items() if key != "collections"),
]
SETTINGS = ("site_name", "language", "time_zone", "hours", "currency", "currency_code")


def _open(request) -> bool:
    return request.get_signed_cookie(COOKIE, default="", salt=SALT, max_age=LASTS) == "open"


def _steps() -> list[str]:
    """After the code. The container's own word on the database leaves nothing to choose."""
    return [*([] if env.get("DATABASE_URL") else ["setup_database"]), "setup_server", "setup_packages", "setup_account"]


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
            return redirect("home")
        if view is not start_page and not _open(request):
            return redirect("setup")
        return view(request, *args, **kwargs)

    return wrapped


def _page(request, template: str, here: str, **about):
    steps = _steps()
    at = steps.index(here)
    about |= {"number": at + 1, "of": len(steps), "back": steps[at - 1] if at else ""}
    return render(request, template, about)


def start_page(request):
    if _open(request):
        return redirect(_steps()[0])
    form = CodeForm(request.POST or None)
    if form.is_valid():
        answer = redirect(_steps()[0])
        answer.set_signed_cookie(COOKIE, "open", salt=SALT, max_age=LASTS, httponly=True, samesite="Lax")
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


@step
def choose_packages(request):
    """What people here collect, and what helps with that. All of it is on for whoever just goes on."""
    if request.method == "POST":
        catalog.choose(set(request.POST.getlist("ticked")), set(request.POST.getlist("shown")))
        if packages.changing():
            updates.start_again()
        return redirect("setup_account")
    here = [one for one in catalog.every() if one.here]
    more = [(name, [one for one in here if one.section == key and not one.is_type]) for key, name in MORE]
    return _page(
        request, "setup_packages.html", "setup_packages", types=[one for one in here if one.is_type], more=more
    )


@step
def account(request):
    form = NewAccountForm(request.POST or None)
    if form.is_valid():
        with transaction.atomic():
            form.instance.is_staff = True
            user = form.save()
        login(request, user)
        answer = redirect("setup_ready")
        answer.delete_cookie(COOKIE)
        return answer
    return _page(request, "setup_account.html", "setup_account", form=form)


@admin_required
def ready(request):
    """What is worth doing next, for whoever just made the first account."""
    return render(request, "setup_ready.html")


start = step(start_page)
