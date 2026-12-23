import logging

from django.apps import AppConfig

log = logging.getLogger("hoardstuff.signing_in")


def _address(request) -> str:
    return request.META.get("REMOTE_ADDR", "") if request else ""


def _signed_in(request, user, **kwargs):
    log.info("%r signed in from %s", user.username, _address(request))


def _refused(credentials, request=None, **kwargs):
    log.warning("Wrong password for %r from %s", str(credentials.get("username"))[:150], _address(request))


class AccountsConfig(AppConfig):
    name = "hoardstuff.accounts"

    def ready(self):
        from django.contrib.auth.signals import user_logged_in, user_login_failed

        from . import two_step

        user_logged_in.connect(lambda request, **kwargs: two_step.confirm(request), weak=False)
        user_logged_in.connect(_signed_in)
        user_login_failed.connect(_refused)
