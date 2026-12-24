import logging
from smtplib import SMTPException
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode

from rest_framework_simplejwt.token_blacklist.models import (
    BlacklistedToken,
    OutstandingToken,
)

from apps.accounts.models import User

logger = logging.getLogger(__name__)


def build_password_reset_url(user):
    """
    Build the frontend link a user opens to choose a new password.
    """
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)

    query = urlencode({'uid': uid, 'token': token})

    return f'{settings.FRONTEND_URL}/reset-password?{query}'


def send_password_reset_email(user):
    """
    Send an email containing the password reset link.

    A delivery failure is logged rather than raised: the request must get
    the same answer whether or not an account uses the address, so an
    error here would reveal that the account exists.
    """
    reset_url = build_password_reset_url(user)
    expiry_minutes = settings.PASSWORD_RESET_TIMEOUT // 60

    subject = 'Reset your Civic Valley password'

    message = (
        f'Hello {user.full_name},\n\n'
        'We received a request to reset the password for your '
        'Civic Valley account.\n\n'
        'You can choose a new password by opening this link:\n'
        f'{reset_url}\n\n'
        f'This link expires in {expiry_minutes} minutes and can only '
        'be used once.\n\n'
        'If you did not request a password reset, you can ignore '
        'this email. Your password will not change.'
    )

    try:
        send_mail(
            subject=subject,
            message=message,
            from_email=getattr(
                settings,
                'DEFAULT_FROM_EMAIL',
                None,
            ),
            recipient_list=[user.email],
            fail_silently=False,
        )
    except (SMTPException, OSError):
        logger.exception(
            'Password reset email could not be sent to user %s.',
            user.pk,
        )


def get_user_from_reset_link(uid, token):
    """
    Return the active user for a password reset link.

    Returns None when the link is invalid, expired or already used.
    """
    try:
        user_id = force_str(urlsafe_base64_decode(uid))
    except (TypeError, ValueError, OverflowError, UnicodeDecodeError):
        return None

    if not user_id.isdigit():
        return None

    user = User.objects.filter(
        pk=user_id,
        is_active=True,
    ).first()

    if user is None:
        return None

    if not default_token_generator.check_token(user, token):
        return None

    return user


def log_out_all_sessions(user):
    """
    Blacklist every outstanding refresh token for the user so that
    existing sessions cannot continue after a password reset.
    """
    for outstanding_token in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=outstanding_token)
