
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.authentication import SessionAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken


INVALID_TOKEN_DETAIL = 'Invalid or expired access token.'


class CookieJWTAuthentication(JWTAuthentication):

    def authenticate(self, request):
        raw_token = request.COOKIES.get('access_token')

        if raw_token is None:
            return None

        try:
            validated_token = self.get_validated_token(raw_token)
            user = self.get_user(validated_token)
        except (InvalidToken, AuthenticationFailed):
            # Treat the visitor as a guest so public pages still load.
            # Endpoints that need a login report the expired token
            # through apps.accounts.exceptions.cookie_auth_exception_handler.
            request._request.invalid_access_token = True
            return None

        # Unverified users are treated as anonymous.
        # This allows them to browse public content while preventing
        # access to endpoints that require authentication.
        if user.email_verified_at is None:
            return None

        SessionAuthentication().enforce_csrf(request._request)

        return (user, validated_token)
