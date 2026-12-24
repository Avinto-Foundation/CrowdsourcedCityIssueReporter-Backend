import logging
from smtplib import SMTPException
from urllib.parse import urlencode

from django.core import signing
from django.core.mail import send_mail
from django.utils import timezone
from django.conf import settings
from rest_framework import status
from rest_framework.exceptions import APIException

from apps.accounts.models import User


EMAIL_VERIFICATION_SALT = 'accounts.email-verification'
EMAIL_VERIFICATION_MAX_AGE = 60 * 60 * 24  # 24 hours

logger = logging.getLogger(__name__)


class EmailDeliveryFailed(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = (
        'We could not send the verification email. '
        'Please try again later.'
    )
    default_code = 'email_delivery_failed'


def generate_verification_token(user):
    """
    Generate a signed token for a user's email verification.
    """
    return signing.dumps(
        {
            'user_id': user.pk,
            'email': user.email,
        },
        salt=EMAIL_VERIFICATION_SALT,
    )


def verify_email_token(token):
    """
    Validate a verification token and return the matching user.

    Returns None when the token is invalid, expired, or no longer
    matches the user's current email address.
    """
    try:
        data = signing.loads(
            token,
            salt=EMAIL_VERIFICATION_SALT,
            max_age=EMAIL_VERIFICATION_MAX_AGE,
        )
    except signing.BadSignature:
        return None

    user_id = data.get('user_id')
    email = data.get('email')

    user = User.objects.filter(
        pk=user_id,
        email=email,
        is_active=True,
    ).first()

    return user


def build_verification_url(user):
    """
    Build the frontend link that verifies the user's email address.

    The link opens the frontend's verify-email page, which sends the token
    to the API, so the user sees a page rather than a raw API response.
    """
    query = urlencode({'token': generate_verification_token(user)})

    return f'{settings.FRONTEND_URL}/verify-email?{query}'


def send_verification_email(user):
    """
    Send an email containing the verification link.
    """
    verification_url = build_verification_url(user)

    subject = 'Verify your Civic Valley account'

    message = (
        f'Hello {user.full_name},\n\n'
        'Thank you for creating your Civic Valley account.\n\n'
        'Please verify your email address by opening this link:\n'
        f'{verification_url}\n\n'
        'This link expires in 24 hours.\n\n'
        'If you did not create this account, you can ignore this email.'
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
    except (SMTPException, OSError) as error:
        logger.exception('Verification email could not be sent.')
        raise EmailDeliveryFailed() from error


def mark_email_verified(user):
    """
    Mark the user's email address as verified.
    """
    if user.email_verified_at is None:
        user.email_verified_at = timezone.now()
        user.save(update_fields=['email_verified_at'])

    return user
