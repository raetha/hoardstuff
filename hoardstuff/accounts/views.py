from django.contrib import messages
from django.contrib.auth import login, update_session_auth_hash
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.forms import PasswordChangeForm, SetPasswordForm
from django.contrib.auth.tokens import default_token_generator
from django.contrib.auth.views import LoginView
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.views.decorators.http import require_POST

from hoardstuff import siteconfig

from .access import admin_required
from .forms import LoginForm, NewAccountForm, PersonForm, ProfileForm
from .models import User


@method_decorator(login_not_required, name="dispatch")
class SignIn(LoginView):
    template_name = "login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def get_context_data(self, **kwargs):
        return super().get_context_data(open_signup=siteconfig.enabled("open_signup"), **kwargs)


@login_not_required
def setup(request):
    """Makes the first account, which runs the server. Gone once any account exists."""
    if User.objects.exists():
        return redirect("home")
    form = NewAccountForm(request.POST or None)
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
        login(request, form.save())
        return redirect("home")
    return render(request, "signup.html", {"form": form})


@login_not_required
def welcome(request, uid, token):
    """Where a link from the People page leads: the person picks their own password."""
    try:
        user = User.objects.get(pk=int(urlsafe_base64_decode(uid)), is_active=True)
    except (ValueError, OverflowError, User.DoesNotExist):
        user = None
    if user is None or not default_token_generator.check_token(user, token):
        return render(request, "link_expired.html", status=410)
    form = SetPasswordForm(user, request.POST or None)
    if form.is_valid():
        form.save()
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        return redirect("home")
    return render(request, "welcome.html", {"form": form, "person": user})


def account(request):
    profile = ProfileForm(instance=request.user)
    password = PasswordChangeForm(request.user)
    if request.method == "POST":
        if request.POST.get("form") == "password":
            password = PasswordChangeForm(request.user, request.POST)
            if password.is_valid():
                update_session_auth_hash(request, password.save())
                messages.success(request, "Password changed.")
                return redirect("account")
            request.user.refresh_from_db()
        else:
            profile = ProfileForm(request.POST, instance=request.user)
            if profile.is_valid():
                profile.save()
                messages.success(request, "Saved.")
                return redirect("account")
            request.user.refresh_from_db()
    return render(request, "account.html", {"profile": profile, "password": password})


def _password_link(request, user) -> str:
    uid = urlsafe_base64_encode(str(user.pk).encode())
    return request.build_absolute_uri(reverse("welcome", args=[uid, default_token_generator.make_token(user)]))


@admin_required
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
        {"form": form, "link": link, "person": person, "people": User.objects.order_by("name", "username")},
    )


@admin_required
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
                "people": User.objects.order_by("name", "username"),
            },
        )
    if person == request.user:
        messages.error(request, "You can't change your own access. Ask another person who runs this server.")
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
