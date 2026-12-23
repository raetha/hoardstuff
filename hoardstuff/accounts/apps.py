import logging

from django.apps import AppConfig

log = logging.getLogger("hoardstuff.signing_in")


def _address(request) -> str:
    return request.META.get("REMOTE_ADDR", "") if request else ""


def _log_sign_in(request, user, **kwargs):
    log.info("%r signed in from %s", user.username, _address(request))


def _log_refusal(credentials, request=None, **kwargs):
    log.warning("Wrong password for %r from %s", str(credentials.get("username"))[:150], _address(request))


class AccountsConfig(AppConfig):
    name = "hoardstuff.accounts"

    def ready(self):
        from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed

        from . import devices, two_step

        def signed_in(request, user, **kwargs):
            request.session.set_expiry(None)
            two_step.confirm(request)
            devices.begin(request, user)

        user_logged_in.connect(signed_in, weak=False)
        user_logged_in.connect(_log_sign_in)
        user_logged_out.connect(lambda request, **kwargs: devices.end(request), weak=False)
        user_login_failed.connect(_log_refusal)
