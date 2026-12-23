from django import forms
from django.conf import settings
from django.contrib.auth import password_validation
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.utils.translation import gettext_lazy as _

from hoardstuff import languages, siteconfig
from hoardstuff.siteconfig import branding

from . import access, addresses, guesses
from .models import User


class LoginForm(AuthenticationForm):
    """Takes a username or a confirmed address. Refuses more tries for a while after too many wrong passwords."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = "Username or email address"

    def clean(self):
        username = self.cleaned_data.get("username", "")
        if "@" in username and (person := addresses.find(username)):
            username = self.cleaned_data["username"] = person.username
        if not guesses.may_sign_in(self.request, username):
            raise forms.ValidationError("Too many wrong passwords. Try again in 15 minutes.")
        cleaned = super().clean()
        guesses.signed_in(self.request, username)
        return cleaned


class ForgotForm(forms.Form):
    who = forms.CharField(
        label="Username or email address",
        max_length=254,
        widget=forms.TextInput(attrs={"autocapitalize": "none", "autocomplete": "username", "spellcheck": "false"}),
    )


class AddressForm(forms.Form):
    address = forms.EmailField(
        label="Email address", max_length=254, widget=forms.EmailInput(attrs={"autocomplete": "email"})
    )

    def clean_address(self):
        return User.objects.normalize_email(self.cleaned_data["address"])


class PersonForm(forms.ModelForm):
    address = forms.EmailField(
        label="Email address (optional)",
        max_length=254,
        required=False,
        widget=forms.EmailInput(attrs={"autocomplete": "email"}),
        help_text="For getting back in without a password.",
    )

    class Meta:
        model = User
        fields = ["name", "username"]
        labels = {"name": "Name", "username": "Username"}
        help_texts = {"username": "For signing in. Letters, digits and @ . + - _ only."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].validators = [UnicodeUsernameValidator()]
        self.fields["username"].widget.attrs.update(autocapitalize="none", autocomplete="username", spellcheck="false")
        self.fields["name"].widget.attrs.update(autocomplete="name")

    def clean_username(self):
        username = self.cleaned_data["username"].lower()
        if User.objects.filter(username=username).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Someone already has that username.")
        return username

    def save(self, commit=True):
        # Whether someone else has it is only told to whoever gets its email.
        self.instance.new_email = User.objects.normalize_email(self.cleaned_data["address"]) or ""
        return super().save(commit)


class NewAccountForm(PersonForm):
    """An account someone makes for themselves: the first one, or an open sign-up."""

    password = forms.CharField(
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text="At least 8 characters.",
        strip=False,
    )

    def _post_clean(self):
        super()._post_clean()
        if password := self.cleaned_data.get("password"):
            try:
                password_validation.validate_password(password, self.instance)
            except forms.ValidationError as error:
                self.add_error("password", error)

    def save(self, commit=True):
        self.instance.set_password(self.cleaned_data["password"])
        return super().save(commit)


class FirstAccountForm(NewAccountForm):
    code = forms.CharField(
        label="Setup code",
        help_text="It is in the container's log, which only you can read: docker compose logs hoardstuff",
        widget=forms.TextInput(attrs={"autocapitalize": "none", "autocomplete": "off", "spellcheck": "false"}),
    )

    def clean_code(self):
        if not access.is_setup_code(self.cleaned_data["code"]):
            raise forms.ValidationError("That isn't the code. Look for the newest one in the log.")
        return self.cleaned_data["code"]


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["name", "language", "theme", "mode"]
        labels = {"name": "Name"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        names = dict(settings.LANGUAGES)
        same = _("Same as this server (%(language)s)") % {"language": names[languages.default()]}
        self.fields["language"] = forms.ChoiceField(
            label=_("Language"), choices=[("", same), *names.items()], required=False
        )
        choices = branding.theme_choices(siteconfig.values())
        self.kept = self.instance.theme
        self.fields["theme"] = forms.ChoiceField(choices=choices)
        if choices[0][0] == branding.SITE and self.kept != User.Theme.CONTRAST:
            self.initial["theme"] = branding.SITE

    def clean_theme(self):
        """The server's own colours aren't a theme to save: the one someone had is there again without them."""
        theme = self.cleaned_data["theme"]
        if theme != branding.SITE:
            return theme
        return User.Theme.HOARDSTUFF if self.kept == User.Theme.CONTRAST else self.kept
