from django import forms
from django.contrib.auth import password_validation
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.cache import cache

from .models import User

MAX_FAILURES = 10
FAILURE_WINDOW = 15 * 60


class LoginForm(AuthenticationForm):
    """Refuses more tries for a name from one address after too many wrong passwords."""

    def _throttle_key(self) -> str:
        name = self.cleaned_data.get("username", "").lower()
        address = self.request.META.get("REMOTE_ADDR", "")
        return "login:" + "".join(c if c.isalnum() else f"_{ord(c)}" for c in f"{name}|{address}")[:180]

    def clean(self):
        key = self._throttle_key()
        if (cache.get(key) or 0) >= MAX_FAILURES:
            raise forms.ValidationError("Too many wrong passwords. Try again in 15 minutes.")
        try:
            cleaned = super().clean()
        except forms.ValidationError:
            cache.add(key, 0, FAILURE_WINDOW)
            try:
                cache.incr(key)
            except ValueError:  # it expired in between
                pass
            raise
        cache.delete(key)
        return cleaned


class PersonForm(forms.ModelForm):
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


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["name", "theme"]
        labels = {"name": "Name", "theme": "Colours"}
