from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = "hoardstuff.accounts"

    def ready(self):
        from django.contrib.auth.signals import user_logged_in, user_logged_out

        from . import devices, two_step

        def signed_in(request, user, **kwargs):
            two_step.confirm(request)
            devices.begin(request, user)

        user_logged_in.connect(signed_in, weak=False)
        user_logged_out.connect(lambda request, **kwargs: devices.end(request), weak=False)
