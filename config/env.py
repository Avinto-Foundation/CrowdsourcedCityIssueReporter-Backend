"""
Helpers for reading settings from environment variables.
"""
from django.core.exceptions import ImproperlyConfigured


TRUE_VALUES = {'1', 'true', 'yes', 'on'}
FALSE_VALUES = {'0', 'false', 'no', 'off', ''}
SAMESITE_VALUES = {'Lax', 'Strict', 'None'}


def env_bool(value, default):
    """
    Read a true/false setting; a missing value uses the default.
    """
    if value is None:
        return default

    normalized = value.strip().lower()

    if normalized in TRUE_VALUES:
        return True

    if normalized in FALSE_VALUES:
        return False

    raise ImproperlyConfigured(f"Expected true or false, got {value!r}.")


def env_list(value, default):
    """
    Read a comma-separated setting; a missing value uses the default.
    """
    if value is None:
        return list(default)

    return [item.strip() for item in value.split(',') if item.strip()]


def cookie_samesite(value, secure):
    """
    Validate the SameSite setting for the login cookies. Browsers reject
    SameSite=None cookies that are not also Secure.
    """
    samesite = (value or 'Lax').strip().capitalize()

    if samesite not in SAMESITE_VALUES:
        raise ImproperlyConfigured(
            "AUTH_COOKIE_SAMESITE must be Lax, Strict or None."
        )

    if samesite == 'None' and not secure:
        raise ImproperlyConfigured(
            "AUTH_COOKIE_SAMESITE=None requires AUTH_COOKIE_SECURE=True."
        )

    return samesite
