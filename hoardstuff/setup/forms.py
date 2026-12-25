import re

from django import forms
from django.utils.translation import gettext_lazy as _

from hoardstuff.accounts import access

# Password managers have nothing to do with these: the first account comes after them.
SECRET = {"autocomplete": "off", "data-1p-ignore": True}
PLAIN = {**SECRET, "autocapitalize": "none", "spellcheck": "false"}


class CodeForm(forms.Form):
    code = forms.CharField(
        label=_("Setup code"),
        help_text=_("It is in the container's log, which only you can read: docker compose logs hoardstuff"),
        widget=forms.TextInput(attrs=PLAIN),
    )

    def clean_code(self):
        if not access.is_setup_code(self.cleaned_data["code"]):
            raise forms.ValidationError(_("That isn't the code. Look for the newest one in the log."))
        return self.cleaned_data["code"]


class ServerForm(forms.Form):
    host = forms.CharField(
        label=_("Where it runs"),
        max_length=253,
        help_text=_("The name of its container, if HoardStuff is on the same Docker network, or a machine's address."),
        widget=forms.TextInput(attrs=PLAIN),
    )
    port = forms.IntegerField(label=_("Port"), min_value=1, max_value=65535)

    def clean_host(self):
        host = self.cleaned_data["host"].strip("[]")
        if not re.fullmatch(r"[\w.:-]+", host, re.ASCII):
            raise forms.ValidationError(_("Only a name or an address, such as db or 192.168.1.20."))
        return host


class MakeForm(ServerForm):
    """HoardStuff makes the database itself."""

    admin = forms.CharField(label=_("Administrator"), max_length=80, widget=forms.TextInput(attrs=PLAIN))
    admin_password = forms.CharField(
        label=_("Administrator's password"),
        required=False,
        strip=False,
        help_text=_("Used once, to make the database, and not kept."),
        widget=forms.PasswordInput(attrs=SECRET),
    )
    name = forms.RegexField(
        r"^[a-z][a-z0-9_]{0,30}\Z",
        label=_("Name for the new database and its user"),
        error_messages={"invalid": _("Small letters, digits and _ only, and a letter first.")},
        widget=forms.TextInput(attrs=PLAIN),
    )


class HaveForm(ServerForm):
    """There is a database already."""

    name = forms.CharField(label=_("Database"), max_length=64, widget=forms.TextInput(attrs=PLAIN))
    user = forms.CharField(label=_("User"), max_length=80, widget=forms.TextInput(attrs=PLAIN))
    password = forms.CharField(
        label=_("Password"),
        required=False,
        strip=False,
        widget=forms.PasswordInput(render_value=True, attrs=SECRET),
    )
