from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = "hoardstuff.accounts"

    def ready(self):
        from django.contrib.auth.signals import user_logged_in

        from . import two_step

        user_logged_in.connect(lambda request, **kwargs: two_step.confirm(request), weak=False)
