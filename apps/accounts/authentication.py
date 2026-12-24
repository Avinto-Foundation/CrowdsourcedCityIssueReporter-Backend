
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.authentication import SessionAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken


class CookieJWTAuthentication(JWTAuthentication):

    def authenticate(self, request):
        raw_token = request.COOKIES.get('access_token')

        if raw_token is None:
            return None

        try:
            validated_token = self.get_validated_token(raw_token)
            user = self.get_user(validated_token)
        except (InvalidToken, AuthenticationFailed):
            raise AuthenticationFailed(
                'Invalid or expired access token.'
            )

        # Unverified users are treated as anonymous.
        # This allows them to browse public content while preventing
        # access to endpoints that require authentication.
        if user.email_verified_at is None:
            return None

        SessionAuthentication().enforce_csrf(request._request)

        return (user, validated_token)
