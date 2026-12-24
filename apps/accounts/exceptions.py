from rest_framework.exceptions import AuthenticationFailed, NotAuthenticated
from rest_framework.views import exception_handler

from apps.accounts.authentication import INVALID_TOKEN_DETAIL


def cookie_auth_exception_handler(exc, context):
    """
    Tell clients when a login is required because their access token is
    invalid or expired, so they know to refresh it.
    """
    request = context.get('request')

    if (
        isinstance(exc, NotAuthenticated)
        and request is not None
        and getattr(request._request, 'invalid_access_token', False)
    ):
        exc = AuthenticationFailed(
            INVALID_TOKEN_DETAIL,
            code='token_not_valid',
        )

    return exception_handler(exc, context)
