"""The addresses for letting in an app: one page for a person, and the rest for the app. oauth.py has the rules."""

import json
from functools import wraps

from django import forms
from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils.csp import CSP
from django.utils.translation import gettext_lazy
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from hoardstuff.accounts import addresses
from hoardstuff.accounts.access import confirm_first

from . import oauth, tokens


def _issuer(request) -> str:
    """This server, at the address that the app has for it."""
    return request.build_absolute_uri("/").rstrip("/")


@login_not_required
@require_GET
def about(request):
    """What an app has to know before it asks (RFC 8414)."""

    def at(name: str) -> str:
        return request.build_absolute_uri(reverse(name))

    return JsonResponse(
        {
            "issuer": _issuer(request),
            "authorization_endpoint": at("app_allow"),
            "token_endpoint": at("oauth_token"),
            "registration_endpoint": at("oauth_register"),
            "revocation_endpoint": at("oauth_revoke"),
            "scopes_supported": [oauth.LOOK, oauth.CHANGE],
            "response_types_supported": ["code"],
            "response_modes_supported": ["query"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "token_endpoint_auth_methods_supported": ["none"],
            "revocation_endpoint_auth_methods_supported": ["none"],
            "code_challenge_methods_supported": ["S256"],
            "authorization_response_iss_parameter_supported": True,
            "service_documentation": "https://raetha.github.io/hoardstuff/guide/api.html",
        }
    )


# ---- for the person


class AllowForm(forms.Form):
    changes = forms.ChoiceField(
        label=gettext_lazy("What it may do"), required=False, initial="yes",
        choices=[
            ("yes", gettext_lazy("Look, and change what I can change")),
            ("", gettext_lazy("Only look at what I can see")),
        ],
    )  # fmt: skip


def _away(address: str) -> HttpResponse:
    """To the app. Django itself only sends people to websites."""
    return HttpResponse(status=302, headers={"Location": address, "Cache-Control": "no-store"})


def _let_through(answer: HttpResponse, address: str) -> HttpResponse:
    """A browser only follows the answer to a form to where the page with the form says that it may lead."""
    scheme, _colon, rest = address.partition(":")
    host = rest.removeprefix("//").partition("/")[0].partition("?")[0]
    there = f"{scheme}://{host}" if scheme in ("http", "https") and "[" not in host else f"{scheme}:"
    answer._csp_config = settings.SECURE_CSP | {"form-action": [CSP.SELF, there]}
    return answer


@confirm_first
def allow(request):
    """Asks someone whether an app may come in as them."""
    asked = request.GET.dict()
    app, address = oauth.app_of(asked.get("client_id", "")), asked.get("redirect_uri", "")
    if app is None or not oauth.goes_to(app, address):  # so it can't be told either
        return render(request, "app_allow.html", {"wrong": True}, status=400)
    issuer, state = _issuer(request), asked.get("state", "")
    try:
        asking = oauth.read(asked)
    except oauth.Wrong as exc:
        return _away(oauth.back(address, state, issuer, error=exc.code, error_description=exc.about))
    if request.method == "POST" and "no" in request.POST:
        return _away(asking.back(issuer, error="access_denied"))
    full = tokens.of(request.user).count() >= tokens.MOST
    form = AllowForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and not full and form.is_valid():
        code = oauth.allow(request, asking, changes=form.cleaned_data["changes"] == "yes")
        addresses.tell(request, request.user, gettext_lazy("The app “%(name)s” was let in."), name=app.name)
        return _away(asking.back(issuer, code=code))
    if not asking.changes:
        del form.fields["changes"]
    context = {"form": form, "app": app, "where": asking.where, "full": full}
    return _let_through(render(request, "app_allow.html", context), address)


# ---- for the app


def _for_apps(view):
    """What an app asks by itself. Being signed in in a browser counts for nothing there."""

    @csrf_exempt
    @login_not_required
    @require_POST
    @wraps(view)
    def wrapped(request):
        try:
            answer = view(request)
        except oauth.Wrong as exc:
            answer = JsonResponse({"error": exc.code, "error_description": exc.about}, status=400)
        answer["Cache-Control"] = "no-store"
        return answer

    return wrapped


@_for_apps
def register(request):
    if request.content_type != "application/json":
        raise oauth.Wrong("invalid_client_metadata", "Send JSON, and say so in Content-Type.")
    try:
        told = json.loads(request.body)
    except ValueError, RecursionError:
        raise oauth.Wrong("invalid_client_metadata", "That isn't JSON.") from None
    client_id, app = oauth.register(told)
    return JsonResponse(
        {
            "client_id": client_id, "client_name": app.name, "redirect_uris": app.addresses,
            "token_endpoint_auth_method": "none", "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
        },
        status=201,
    )  # fmt: skip


@_for_apps
def token(request):
    sent = request.POST
    client_id = sent.get("client_id", "")
    match sent.get("grant_type"):
        case "authorization_code":
            code, address = sent.get("code", ""), sent.get("redirect_uri", "")
            return JsonResponse(oauth.trade(client_id, code, address, sent.get("code_verifier", "")))
        case "refresh_token":
            return JsonResponse(oauth.renew(client_id, sent.get("refresh_token", "")))
    raise oauth.Wrong("unsupported_grant_type", "Only authorization_code and refresh_token work here.")


@_for_apps
def revoke(request):
    oauth.revoke(request.POST.get("token", ""))
    return HttpResponse()
