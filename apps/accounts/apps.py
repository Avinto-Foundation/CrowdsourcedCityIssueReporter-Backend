from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = 'apps.accounts'

    def ready(self):
        # Register the cookie authentication scheme for the API docs.
        from apps.accounts import schema  # noqa: F401
