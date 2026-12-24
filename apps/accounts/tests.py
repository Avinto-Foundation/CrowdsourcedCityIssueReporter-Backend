import os
import re
from datetime import datetime, timedelta
from smtplib import SMTPException
from unittest import mock
from urllib.parse import parse_qs, urlparse

from django.urls import reverse
from django.utils import timezone
from django.core import mail
from django.core.management import call_command
from django.test import override_settings

from rest_framework import status
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

from django.core.exceptions import ImproperlyConfigured

from apps.accounts.email_verification import generate_verification_token
from config.env import cookie_samesite, env_bool, env_list
from apps.accounts.models import Role, User
from apps.geography.models import District, Municipality


class RegistrationTests(APITestCase):

    def test_user_can_register_successfully(self):
        url = reverse('register')

        data = {
            'username': 'newuser01',
            'full_name': 'New User',
            'email': 'newuser01@example.com',
            'phone_number': '9800000000',
            'password': 'StrongTestPass!2026',
            'password_confirm': 'StrongTestPass!2026',
        }

        response = self.client.post(url, data, format='json')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            User.objects.filter(username='newuser01').exists()
        )

        user = User.objects.get(username='newuser01')

        self.assertEqual(user.role.role_name, 'Registered User')
        self.assertTrue(user.check_password('StrongTestPass!2026'))

        # New accounts must remain unverified until the email link is used.
        self.assertIsNone(user.email_verified_at)
        self.assertFalse(response.data['user']['email_verified'])
        self.assertTrue(response.data['email_verification_required'])

        # A verification email must be sent to the registered address.
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(
            mail.outbox[0].to,
            ['newuser01@example.com'],
        )
        self.assertIn('verify-email', mail.outbox[0].body)
        self.assertIn('token=', mail.outbox[0].body)

    def test_registration_fails_when_passwords_do_not_match(self):
        url = reverse('register')

        data = {
            'username': 'newuser02',
            'full_name': 'New User',
            'email': 'newuser02@example.com',
            'phone_number': '9800000000',
            'password': 'StrongTestPass!2026',
            'password_confirm': 'DifferentPass!2026',
        }

        response = self.client.post(url, data, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(
            User.objects.filter(username='newuser02').exists()
        )


class LoginTests(APITestCase):

    def setUp(self):
        role = Role.objects.get(role_name='Registered User')

        self.user = User.objects.create_user(
            username='loginuser01',
            full_name='Login User',
            email='loginuser01@example.com',
            password='StrongTestPass!2026',
            role=role,
            email_verified_at=timezone.now(),
        )

        csrf_response = self.client.get(reverse('csrf-token'))
        self.csrf_token = csrf_response.data['csrfToken']

    def test_user_can_login_with_email(self):
        response = self.client.post(
            reverse('login'),
            {
                'login': 'loginuser01@example.com',
                'password': 'StrongTestPass!2026',
            },
            format='json',
            HTTP_X_CSRFTOKEN=self.csrf_token,
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['user']['username'], 'loginuser01')
        self.assertIn('access_token', response.cookies)
        self.assertIn('refresh_token', response.cookies)
        self.assertTrue(response.cookies['access_token']['httponly'])
        self.assertTrue(response.cookies['refresh_token']['httponly'])

    def test_user_can_login_with_username(self):
        response = self.client.post(
            reverse('login'),
            {
                'login': 'loginuser01',
                'password': 'StrongTestPass!2026',
            },
            format='json',
            HTTP_X_CSRFTOKEN=self.csrf_token,
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['user']['username'], 'loginuser01')

    def test_login_fails_with_incorrect_password(self):
        response = self.client.post(
            reverse('login'),
            {
                'login': 'loginuser01@example.com',
                'password': 'WrongPassword!2026',
            },
            format='json',
            HTTP_X_CSRFTOKEN=self.csrf_token,
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class EmailVerificationTests(APITestCase):

    def setUp(self):
        role = Role.objects.get(role_name='Registered User')

        self.user = User.objects.create_user(
            username='unverified01',
            full_name='Unverified User',
            email='unverified01@example.com',
            password='StrongTestPass!2026',
            role=role,
        )

        csrf_response = self.client.get(reverse('csrf-token'))
        self.csrf_token = csrf_response.data['csrfToken']

    def test_unverified_user_cannot_login(self):
        response = self.client.post(
            reverse('login'),
            {
                'login': 'unverified01@example.com',
                'password': 'StrongTestPass!2026',
            },
            format='json',
            HTTP_X_CSRFTOKEN=self.csrf_token,
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(response.data['email_verification_required'])
        self.assertNotIn('access_token', response.cookies)
        self.assertNotIn('refresh_token', response.cookies)

    def test_user_can_verify_email_with_valid_token(self):
        token = generate_verification_token(self.user)

        response = self.client.get(
            reverse('verify-email'),
            {'token': token},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.user.refresh_from_db()
        self.assertIsNotNone(self.user.email_verified_at)

    @override_settings(FRONTEND_URL='http://frontend.test')
    def test_verification_email_links_to_the_frontend_page(self):
        self.client.post(
            reverse('resend-verification-email'),
            {'email': self.user.email},
            format='json',
        )

        self.assertEqual(len(mail.outbox), 1)
        link = re.search(r'http\S+', mail.outbox[0].body).group(0)
        parsed = urlparse(link)
        self.assertEqual(
            f'{parsed.scheme}://{parsed.netloc}{parsed.path}',
            'http://frontend.test/verify-email',
        )

        # The token in the link is the one the API accepts.
        token = parse_qs(parsed.query)['token'][0]
        response = self.client.get(reverse('verify-email'), {'token': token})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertIsNotNone(self.user.email_verified_at)

    def test_verified_user_can_login_after_verification(self):
        token = generate_verification_token(self.user)
        self.client.get(reverse('verify-email'), {'token': token})

        response = self.client.post(
            reverse('login'),
            {
                'login': 'unverified01',
                'password': 'StrongTestPass!2026',
            },
            format='json',
            HTTP_X_CSRFTOKEN=self.csrf_token,
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('access_token', response.cookies)

    def test_verify_email_requires_token(self):
        response = self.client.get(reverse('verify-email'))

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_verify_email_rejects_invalid_token(self):
        response = self.client.get(
            reverse('verify-email'),
            {'token': 'not-a-valid-token'},
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        self.user.refresh_from_db()
        self.assertIsNone(self.user.email_verified_at)

    def test_verify_email_rejects_token_after_email_change(self):
        token = generate_verification_token(self.user)

        self.user.email = 'changed01@example.com'
        self.user.save(update_fields=['email'])

        response = self.client.get(
            reverse('verify-email'),
            {'token': token},
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        self.user.refresh_from_db()
        self.assertIsNone(self.user.email_verified_at)

    def test_verify_email_for_already_verified_user(self):
        self.user.email_verified_at = timezone.now()
        self.user.save(update_fields=['email_verified_at'])

        token = generate_verification_token(self.user)

        response = self.client.get(
            reverse('verify-email'),
            {'token': token},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data['message'],
            'Your email address is already verified.',
        )

    def test_resend_verification_sends_email_to_unverified_user(self):
        response = self.client.post(
            reverse('resend-verification-email'),
            {'email': 'UNVERIFIED01@example.com'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(
            mail.outbox[0].to,
            ['unverified01@example.com'],
        )

    def test_resend_verification_does_not_email_verified_user(self):
        self.user.email_verified_at = timezone.now()
        self.user.save(update_fields=['email_verified_at'])

        response = self.client.post(
            reverse('resend-verification-email'),
            {'email': 'unverified01@example.com'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 0)

    def test_resend_verification_gives_same_response_for_unknown_email(self):
        known_response = self.client.post(
            reverse('resend-verification-email'),
            {'email': 'unverified01@example.com'},
            format='json',
        )

        unknown_response = self.client.post(
            reverse('resend-verification-email'),
            {'email': 'nobody@example.com'},
            format='json',
        )

        self.assertEqual(unknown_response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            unknown_response.data['message'],
            known_response.data['message'],
        )
        self.assertEqual(len(mail.outbox), 1)

    def test_resend_verification_requires_email(self):
        response = self.client.post(
            reverse('resend-verification-email'),
            {},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_unverified_user_cookie_is_treated_as_anonymous(self):
        access_token = RefreshToken.for_user(self.user).access_token
        self.client.cookies['access_token'] = str(access_token)

        response = self.client.get(reverse('user-profile'))

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_unverified_user_can_still_browse_public_issues(self):
        access_token = RefreshToken.for_user(self.user).access_token
        self.client.cookies['access_token'] = str(access_token)

        response = self.client.get(reverse('issue-list'))

        self.assertEqual(response.status_code, status.HTTP_200_OK)


class SuperadminSetupTests(APITestCase):

    def test_create_superuser_assigns_superadmin_role(self):
        user = User.objects.create_superuser(
            username='setupadmin01',
            email='setupadmin01@example.com',
            password='StrongTestPass!2026',
            full_name='Setup Admin',
        )

        self.assertEqual(user.role.role_name, 'Superadmin')
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.is_staff)
        self.assertIsNotNone(user.email_verified_at)

    def test_create_superuser_keeps_explicit_role(self):
        role = Role.objects.get(role_name='District Admin')

        user = User.objects.create_superuser(
            username='setupadmin02',
            email='setupadmin02@example.com',
            password='StrongTestPass!2026',
            full_name='Setup Admin',
            role=role,
        )

        self.assertEqual(user.role.role_name, 'District Admin')

    def test_createsuperuser_command_creates_verified_superadmin(self):
        with mock.patch.dict(
            os.environ,
            {'DJANGO_SUPERUSER_PASSWORD': 'StrongTestPass!2026'},
        ):
            call_command(
                'createsuperuser',
                interactive=False,
                username='setupadmin03',
                email='setupadmin03@example.com',
                full_name='Setup Admin',
                verbosity=0,
            )

        user = User.objects.get(username='setupadmin03')

        self.assertEqual(user.role.role_name, 'Superadmin')
        self.assertIsNotNone(user.email_verified_at)
        self.assertTrue(user.check_password('StrongTestPass!2026'))

    def test_superadmin_can_login_after_setup(self):
        User.objects.create_superuser(
            username='setupadmin04',
            email='setupadmin04@example.com',
            password='StrongTestPass!2026',
            full_name='Setup Admin',
        )

        csrf_response = self.client.get(reverse('csrf-token'))

        response = self.client.post(
            reverse('login'),
            {
                'login': 'setupadmin04@example.com',
                'password': 'StrongTestPass!2026',
            },
            format='json',
            HTTP_X_CSRFTOKEN=csrf_response.data['csrfToken'],
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['user']['role'], 'Superadmin')


@override_settings(FRONTEND_URL='http://frontend.test')
class PasswordResetTests(APITestCase):

    def setUp(self):
        role = Role.objects.get(role_name='Registered User')

        self.user = User.objects.create_user(
            username='resetuser01',
            full_name='Reset User',
            email='resetuser01@example.com',
            password='OldStrongPass!2026',
            role=role,
            email_verified_at=timezone.now(),
        )

        csrf_response = self.client.get(reverse('csrf-token'))
        self.csrf_token = csrf_response.data['csrfToken']

    def request_reset_link(self, email='resetuser01@example.com'):
        self.client.post(
            reverse('password-reset'),
            {'email': email},
            format='json',
        )

        link = re.search(r'https?://\S+', mail.outbox[-1].body).group(0)
        query = parse_qs(urlparse(link).query)

        return link, query['uid'][0], query['token'][0]

    def confirm_reset(self, uid, token, password='NewStrongPass!2026',
                      confirm_password=None):
        return self.client.post(
            reverse('password-reset-confirm'),
            {
                'uid': uid,
                'token': token,
                'new_password': password,
                'confirm_new_password': confirm_password or password,
            },
            format='json',
        )

    def login(self, password):
        return self.client.post(
            reverse('login'),
            {
                'login': 'resetuser01@example.com',
                'password': password,
            },
            format='json',
            HTTP_X_CSRFTOKEN=self.csrf_token,
        )

    def test_reset_request_sends_email_with_frontend_link(self):
        response = self.client.post(
            reverse('password-reset'),
            {'email': 'RESETUSER01@example.com'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['resetuser01@example.com'])

        link, uid, token = self.request_reset_link()

        self.assertTrue(
            link.startswith('http://frontend.test/reset-password?')
        )
        self.assertTrue(uid)
        self.assertTrue(token)

    def test_reset_request_gives_same_response_for_unknown_email(self):
        known_response = self.client.post(
            reverse('password-reset'),
            {'email': 'resetuser01@example.com'},
            format='json',
        )

        unknown_response = self.client.post(
            reverse('password-reset'),
            {'email': 'nobody@example.com'},
            format='json',
        )

        self.assertEqual(unknown_response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            unknown_response.data['message'],
            known_response.data['message'],
        )
        self.assertEqual(len(mail.outbox), 1)

    def test_reset_request_hides_a_failed_email_behind_the_same_response(self):
        unknown_response = self.client.post(
            reverse('password-reset'),
            {'email': 'nobody@example.com'},
            format='json',
        )

        with mock.patch(
            'apps.accounts.password_reset.send_mail',
            side_effect=SMTPException('Mail server unavailable'),
        ), self.assertLogs('apps.accounts.password_reset', level='ERROR') as logs:
            known_response = self.client.post(
                reverse('password-reset'),
                {'email': 'resetuser01@example.com'},
                format='json',
            )

        # A server error here would reveal that the account exists.
        self.assertEqual(known_response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            known_response.data['message'],
            unknown_response.data['message'],
        )
        self.assertIn('Password reset email could not be sent', logs.output[0])

    def test_reset_request_does_not_email_suspended_user(self):
        self.user.is_active = False
        self.user.save(update_fields=['is_active'])

        response = self.client.post(
            reverse('password-reset'),
            {'email': 'resetuser01@example.com'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 0)

    def test_reset_request_requires_valid_email(self):
        response = self.client.post(
            reverse('password-reset'),
            {'email': 'not-an-email'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_user_can_reset_password_and_login(self):
        link, uid, token = self.request_reset_link()

        response = self.confirm_reset(uid, token)

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('NewStrongPass!2026'))

        self.assertEqual(
            self.login('NewStrongPass!2026').status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(
            self.login('OldStrongPass!2026').status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_reset_link_can_only_be_used_once(self):
        link, uid, token = self.request_reset_link()

        first_response = self.confirm_reset(uid, token)
        second_response = self.confirm_reset(
            uid,
            token,
            password='AnotherStrongPass!2026',
        )

        self.assertEqual(first_response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            second_response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('NewStrongPass!2026'))

    def test_reset_link_expires_after_one_hour(self):
        link, uid, token = self.request_reset_link()

        # Django's reset tokens are timed with naive local time.
        later = datetime.now() + timedelta(hours=1, minutes=1)

        with mock.patch(
            'django.contrib.auth.tokens.PasswordResetTokenGenerator._now',
            return_value=later,
        ):
            response = self.confirm_reset(uid, token)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('OldStrongPass!2026'))

    def test_reset_rejects_invalid_token(self):
        link, uid, token = self.request_reset_link()

        response = self.confirm_reset(uid, 'invalid-token')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_reset_rejects_invalid_uid(self):
        link, uid, token = self.request_reset_link()

        for invalid_uid in ['not-base64!', 'OTk5OTk5', '']:
            response = self.confirm_reset(invalid_uid, token)

            self.assertEqual(
                response.status_code,
                status.HTTP_400_BAD_REQUEST,
            )

    def test_reset_rejects_mismatched_passwords(self):
        link, uid, token = self.request_reset_link()

        response = self.confirm_reset(
            uid,
            token,
            password='NewStrongPass!2026',
            confirm_password='DifferentPass!2026',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('confirm_new_password', response.data)

    def test_reset_rejects_weak_password(self):
        link, uid, token = self.request_reset_link()

        response = self.confirm_reset(uid, token, password='12345678')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('new_password', response.data)

        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('OldStrongPass!2026'))

    def test_reset_logs_out_existing_sessions(self):
        old_refresh = RefreshToken.for_user(self.user)

        link, uid, token = self.request_reset_link()
        self.confirm_reset(uid, token)

        self.client.cookies['refresh_token'] = str(old_refresh)

        response = self.client.post(
            reverse('refresh-token'),
            {},
            format='json',
            HTTP_X_CSRFTOKEN=self.csrf_token,
        )

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_reset_marks_unverified_email_as_verified(self):
        self.user.email_verified_at = None
        self.user.save(update_fields=['email_verified_at'])

        link, uid, token = self.request_reset_link()
        self.confirm_reset(uid, token)

        self.user.refresh_from_db()
        self.assertIsNotNone(self.user.email_verified_at)


class TokenLifecycleTests(APITestCase):

    def setUp(self):
        role = Role.objects.get(role_name='Registered User')

        self.user = User.objects.create_user(
            username='tokenuser01',
            full_name='Token User',
            email='tokenuser01@example.com',
            password='StrongTestPass!2026',
            role=role,
            email_verified_at=timezone.now(),
        )

        self.refresh = RefreshToken.for_user(self.user)

    def test_user_can_refresh_access_token(self):
        csrf_response = self.client.get(reverse('csrf-token'))
        csrf_token = csrf_response.data['csrfToken']

        self.client.cookies['refresh_token'] = str(self.refresh)

        response = self.client.post(
            reverse('refresh-token'),
            {},
            format='json',
            HTTP_X_CSRFTOKEN=csrf_token,
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('access_token', response.cookies)
        self.assertIn('refresh_token', response.cookies)
        self.assertTrue(response.cookies['access_token']['httponly'])
        self.assertTrue(response.cookies['refresh_token']['httponly'])

    def test_user_can_logout_successfully(self):
        csrf_response = self.client.get(reverse('csrf-token'))
        csrf_token = csrf_response.data['csrfToken']

        self.client.cookies['refresh_token'] = str(self.refresh)

        response = self.client.post(
            reverse('logout'),
            {},
            format='json',
            HTTP_X_CSRFTOKEN=csrf_token,
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['message'], 'Logout successful.')
        self.assertEqual(response.cookies['access_token'].value, '')
        self.assertEqual(response.cookies['refresh_token'].value, '')


class UserProfileTests(APITestCase):

    def setUp(self):
        role = Role.objects.get(role_name='Registered User')

        self.user = User.objects.create_user(
            username='profileuser01',
            full_name='Profile User',
            email='profileuser01@example.com',
            phone_number='9800000000',
            password='StrongTestPass!2026',
            role=role,
        )

        self.client.force_authenticate(user=self.user)
        self.url = reverse('user-profile')

    def test_user_can_view_own_profile(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['email'], 'profileuser01@example.com')

    def test_profile_shows_role_like_login(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['role'], 'Registered User')

    def test_profile_shows_staff_role(self):
        self.user.role = Role.objects.get(role_name='Municipality Staff')
        self.user.save(update_fields=['role'])

        response = self.client.get(self.url)

        self.assertEqual(response.data['role'], 'Municipality Staff')

    def test_user_can_update_own_profile(self):
        response = self.client.patch(
            self.url,
            {
                'full_name': 'Updated Profile User',
                'phone_number': '9811111111',
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.user.refresh_from_db()

        self.assertEqual(self.user.full_name, 'Updated Profile User')
        self.assertEqual(self.user.phone_number, '9811111111')

    def test_user_cannot_change_own_role(self):
        response = self.client.patch(
            self.url,
            {'role': 4},
            format='json',
        )

        self.user.refresh_from_db()

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self.user.role.role_name, 'Registered User')

    def test_user_cannot_use_another_users_email(self):
        other_user = User.objects.create_user(
            username='anotheruser01',
            full_name='Another User',
            email='anotheruser01@example.com',
            password='StrongTestPass!2026',
            role=self.user.role,
        )

        response = self.client.patch(
            self.url,
            {'email': other_user.email},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class ChangePasswordTests(APITestCase):

    def setUp(self):
        role = Role.objects.get(role_name='Registered User')

        self.user = User.objects.create_user(
            username='passworduser01',
            full_name='Password User',
            email='passworduser01@example.com',
            password='StrongTestPass!2026',
            role=role,
        )

        self.client.force_authenticate(user=self.user)
        self.url = reverse('change-password')

    def test_user_can_change_password(self):
        response = self.client.post(
            self.url,
            {
                'current_password': 'StrongTestPass!2026',
                'new_password': 'NewStrongPass!2026',
                'confirm_new_password': 'NewStrongPass!2026',
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.user.refresh_from_db()

        self.assertTrue(
            self.user.check_password('NewStrongPass!2026')
        )

    def test_password_change_fails_with_incorrect_current_password(self):
        response = self.client.post(
            self.url,
            {
                'current_password': 'WrongPassword!2026',
                'new_password': 'NewStrongPass!2026',
                'confirm_new_password': 'NewStrongPass!2026',
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_password_change_fails_when_new_passwords_do_not_match(self):
        response = self.client.post(
            self.url,
            {
                'current_password': 'StrongTestPass!2026',
                'new_password': 'NewStrongPass!2026',
                'confirm_new_password': 'DifferentPass!2026',
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_password_change_fails_when_new_password_is_weak(self):
        response = self.client.post(
            self.url,
            {
                'current_password': 'StrongTestPass!2026',
                'new_password': '123',
                'confirm_new_password': '123',
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_password_change_fails_when_reusing_current_password(self):
        response = self.client.post(
            self.url,
            {
                'current_password': 'StrongTestPass!2026',
                'new_password': 'StrongTestPass!2026',
                'confirm_new_password': 'StrongTestPass!2026',
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class UserManagementListTests(APITestCase):

    def setUp(self):
        self.superadmin_role = Role.objects.get(role_name='Superadmin')
        self.district_admin_role = Role.objects.get(role_name='District Admin')
        self.staff_role = Role.objects.get(role_name='Municipality Staff')
        self.registered_role = Role.objects.get(role_name='Registered User')

        self.district_one = District.objects.create(
            district_name='Kathmandu'
        )
        self.district_two = District.objects.create(
            district_name='Lalitpur'
        )

        self.municipality_one = Municipality.objects.create(
            district=self.district_one,
            municipality_name='Kathmandu Metropolitan City',
        )
        self.municipality_two = Municipality.objects.create(
            district=self.district_two,
            municipality_name='Lalitpur Metropolitan City',
        )

        self.superadmin = User.objects.create_user(
            username='superadmin01',
            full_name='Super Admin',
            email='superadmin01@example.com',
            password='StrongTestPass!2026',
            role=self.superadmin_role,
        )

        self.district_admin = User.objects.create_user(
            username='districtadmin01',
            full_name='District Admin',
            email='districtadmin01@example.com',
            password='StrongTestPass!2026',
            role=self.district_admin_role,
            district=self.district_one,
        )

        self.staff_one = User.objects.create_user(
            username='staff01',
            full_name='Kathmandu Staff',
            email='staff01@example.com',
            password='StrongTestPass!2026',
            role=self.staff_role,
            municipality=self.municipality_one,
        )

        self.staff_two = User.objects.create_user(
            username='staff02',
            full_name='Lalitpur Staff',
            email='staff02@example.com',
            password='StrongTestPass!2026',
            role=self.staff_role,
            municipality=self.municipality_two,
        )

        self.registered_user = User.objects.create_user(
            username='registered01',
            full_name='Registered User',
            email='registered01@example.com',
            password='StrongTestPass!2026',
            role=self.registered_role,
        )

        self.other_district_admin = User.objects.create_user(
            username='districtadmin02',
            full_name='Other District Admin',
            email='districtadmin02@example.com',
            password='StrongTestPass!2026',
            role=self.district_admin_role,
            district=self.district_two,
        )

        self.url = reverse('user-management-list')

    @staticmethod
    def get_returned_usernames(response):
        # Support both paginated and non-paginated API responses.
        if isinstance(response.data, dict):
            users = response.data.get('results', [])
        else:
            users = response.data

        return {user['username'] for user in users}

    def test_superadmin_can_view_all_users(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        returned_usernames = self.get_returned_usernames(response)

        self.assertIn('superadmin01', returned_usernames)
        self.assertIn('districtadmin01', returned_usernames)
        self.assertIn('staff01', returned_usernames)
        self.assertIn('staff02', returned_usernames)
        self.assertIn('registered01', returned_usernames)

    def test_district_admin_only_sees_staff_in_own_district(self):
        self.client.force_authenticate(user=self.district_admin)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        returned_usernames = self.get_returned_usernames(response)

        self.assertIn('staff01', returned_usernames)
        self.assertNotIn('staff02', returned_usernames)

    def test_district_admin_cannot_see_registered_users(self):
        self.client.force_authenticate(user=self.district_admin)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        returned_usernames = self.get_returned_usernames(response)

        self.assertNotIn('registered01', returned_usernames)

    def test_district_admin_cannot_see_other_district_admins(self):
        self.client.force_authenticate(user=self.district_admin)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        returned_usernames = self.get_returned_usernames(response)

        self.assertNotIn('districtadmin02', returned_usernames)

    def test_registered_user_cannot_access_user_list(self):
        self.client.force_authenticate(user=self.registered_user)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_municipality_staff_cannot_access_user_list(self):
        self.client.force_authenticate(user=self.staff_one)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


class StaffAccountCreationTests(APITestCase):

    def setUp(self):
        self.superadmin_role = Role.objects.get(role_name='Superadmin')
        self.district_admin_role = Role.objects.get(role_name='District Admin')
        self.staff_role = Role.objects.get(role_name='Municipality Staff')
        self.registered_role = Role.objects.get(role_name='Registered User')

        self.district = District.objects.create(
            district_name='Kathmandu'
        )

        self.municipality = Municipality.objects.create(
            district=self.district,
            municipality_name='Kathmandu Metropolitan City',
        )

        self.superadmin = User.objects.create_user(
            username='createadmin01',
            full_name='Super Admin',
            email='createadmin01@example.com',
            password='StrongTestPass!2026',
            role=self.superadmin_role,
        )

        self.district_admin = User.objects.create_user(
            username='createadmin02',
            full_name='District Admin',
            email='createadmin02@example.com',
            password='StrongTestPass!2026',
            role=self.district_admin_role,
            district=self.district,
        )

        self.registered_user = User.objects.create_user(
            username='createuser01',
            full_name='Registered User',
            email='createuser01@example.com',
            password='StrongTestPass!2026',
            role=self.registered_role,
        )

        self.url = reverse('staff-account-create')

    def get_staff_data(self):
        return {
            'username': 'newstaff01',
            'full_name': 'New Municipality Staff',
            'email': 'newstaff01@example.com',
            'phone_number': '9800000000',
            'password': 'StrongStaffPass!2026',
            'password_confirm': 'StrongStaffPass!2026',
            'role_name': 'Municipality Staff',
            'municipality': self.municipality.id,
        }

    def test_superadmin_can_create_municipality_staff(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.post(
            self.url,
            self.get_staff_data(),
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        staff = User.objects.get(username='newstaff01')

        self.assertEqual(staff.role.role_name, 'Municipality Staff')
        self.assertEqual(staff.municipality, self.municipality)
        self.assertEqual(staff.district, self.district)
        self.assertTrue(staff.check_password('StrongStaffPass!2026'))

    def test_superadmin_can_create_district_admin(self):
        self.client.force_authenticate(user=self.superadmin)

        data = {
            'username': 'newdistrictadmin01',
            'full_name': 'New District Admin',
            'email': 'newdistrictadmin01@example.com',
            'phone_number': '9811111111',
            'password': 'StrongAdminPass!2026',
            'password_confirm': 'StrongAdminPass!2026',
            'role_name': 'District Admin',
            'district': self.district.id,
        }

        response = self.client.post(
            self.url,
            data,
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        district_admin = User.objects.get(
            username='newdistrictadmin01'
        )

        self.assertEqual(
            district_admin.role.role_name,
            'District Admin',
        )
        self.assertEqual(district_admin.district, self.district)
        self.assertIsNone(district_admin.municipality)
        self.assertTrue(
            district_admin.check_password('StrongAdminPass!2026')
        )

    def test_staff_creation_fails_when_passwords_do_not_match(self):
        self.client.force_authenticate(user=self.superadmin)

        data = self.get_staff_data()
        data['password_confirm'] = 'DifferentPass!2026'

        response = self.client.post(
            self.url,
            data,
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(
            User.objects.filter(username='newstaff01').exists()
        )

    def test_staff_creation_fails_when_municipality_is_missing(self):
        self.client.force_authenticate(user=self.superadmin)

        data = self.get_staff_data()
        data.pop('municipality')

        response = self.client.post(
            self.url,
            data,
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_staff_creation_fails_when_district_does_not_match_municipality(self):
        self.client.force_authenticate(user=self.superadmin)

        another_district = District.objects.create(
            district_name='Lalitpur'
        )

        data = self.get_staff_data()
        data['district'] = another_district.id

        response = self.client.post(
            self.url,
            data,
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_district_admin_cannot_create_staff_accounts(self):
        self.client.force_authenticate(user=self.district_admin)

        response = self.client.post(
            self.url,
            self.get_staff_data(),
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_registered_user_cannot_create_staff_accounts(self):
        self.client.force_authenticate(user=self.registered_user)

        response = self.client.post(
            self.url,
            self.get_staff_data(),
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_anonymous_user_cannot_create_staff_accounts(self):
        response = self.client.post(
            self.url,
            self.get_staff_data(),
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class UserAccountStatusTests(APITestCase):

    def setUp(self):
        self.superadmin_role = Role.objects.get(role_name='Superadmin')
        self.district_admin_role = Role.objects.get(role_name='District Admin')
        self.staff_role = Role.objects.get(role_name='Municipality Staff')
        self.registered_role = Role.objects.get(role_name='Registered User')

        self.district_one = District.objects.create(
            district_name='Kathmandu'
        )
        self.district_two = District.objects.create(
            district_name='Lalitpur'
        )

        self.municipality_one = Municipality.objects.create(
            district=self.district_one,
            municipality_name='Kathmandu Metropolitan City',
        )
        self.municipality_two = Municipality.objects.create(
            district=self.district_two,
            municipality_name='Lalitpur Metropolitan City',
        )

        self.superadmin = User.objects.create_user(
            username='statussuper01',
            full_name='Super Admin',
            email='statussuper01@example.com',
            password='StrongTestPass!2026',
            role=self.superadmin_role,
        )

        self.district_admin = User.objects.create_user(
            username='statusdistrict01',
            full_name='District Admin',
            email='statusdistrict01@example.com',
            password='StrongTestPass!2026',
            role=self.district_admin_role,
            district=self.district_one,
        )

        self.staff_one = User.objects.create_user(
            username='statusstaff01',
            full_name='Kathmandu Staff',
            email='statusstaff01@example.com',
            password='StrongTestPass!2026',
            role=self.staff_role,
            municipality=self.municipality_one,
        )

        self.staff_two = User.objects.create_user(
            username='statusstaff02',
            full_name='Lalitpur Staff',
            email='statusstaff02@example.com',
            password='StrongTestPass!2026',
            role=self.staff_role,
            municipality=self.municipality_two,
        )

        self.registered_user = User.objects.create_user(
            username='statususer01',
            full_name='Registered User',
            email='statususer01@example.com',
            password='StrongTestPass!2026',
            role=self.registered_role,
        )

    def get_url(self, user):
        return reverse(
            'user-account-status',
            kwargs={'pk': user.id},
        )

    def test_superadmin_can_suspend_user(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.patch(
            self.get_url(self.registered_user),
            {'is_active': False},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.registered_user.refresh_from_db()
        self.assertFalse(self.registered_user.is_active)

    def test_superadmin_can_reactivate_user(self):
        self.registered_user.is_active = False
        self.registered_user.save(update_fields=['is_active'])

        self.client.force_authenticate(user=self.superadmin)

        response = self.client.patch(
            self.get_url(self.registered_user),
            {'is_active': True},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.registered_user.refresh_from_db()
        self.assertTrue(self.registered_user.is_active)

    def test_district_admin_can_suspend_staff_in_own_district(self):
        self.client.force_authenticate(user=self.district_admin)

        response = self.client.patch(
            self.get_url(self.staff_one),
            {'is_active': False},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.staff_one.refresh_from_db()
        self.assertFalse(self.staff_one.is_active)

    def test_district_admin_cannot_suspend_staff_in_another_district(self):
        self.client.force_authenticate(user=self.district_admin)

        response = self.client.patch(
            self.get_url(self.staff_two),
            {'is_active': False},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

        self.staff_two.refresh_from_db()
        self.assertTrue(self.staff_two.is_active)

    def test_district_admin_cannot_suspend_registered_user(self):
        self.client.force_authenticate(user=self.district_admin)

        response = self.client.patch(
            self.get_url(self.registered_user),
            {'is_active': False},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

        self.registered_user.refresh_from_db()
        self.assertTrue(self.registered_user.is_active)

    def test_administrator_cannot_change_own_account_status(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.patch(
            self.get_url(self.superadmin),
            {'is_active': False},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        self.superadmin.refresh_from_db()
        self.assertTrue(self.superadmin.is_active)

    def test_registered_user_cannot_change_account_status(self):
        self.client.force_authenticate(user=self.registered_user)

        response = self.client.patch(
            self.get_url(self.staff_one),
            {'is_active': False},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_anonymous_user_cannot_change_account_status(self):
        response = self.client.patch(
            self.get_url(self.staff_one),
            {'is_active': False},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_account_status_update_requires_boolean_value(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.patch(
            self.get_url(self.registered_user),
            {'is_active': 'invalid'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        self.registered_user.refresh_from_db()
        self.assertTrue(self.registered_user.is_active)


class LanguagePreferenceTests(APITestCase):

    def setUp(self):
        self.role = Role.objects.get(role_name='Registered User')

        self.user = User.objects.create_user(
            username='languageuser01',
            full_name='Language User',
            email='languageuser01@example.com',
            password='StrongTestPass!2026',
            role=self.role,
            email_verified_at=timezone.now(),
        )

        self.profile_url = reverse('user-profile')

    def register(self, **extra):
        data = {
            'username': 'languageuser02',
            'full_name': 'New Language User',
            'email': 'languageuser02@example.com',
            'password': 'StrongTestPass!2026',
            'password_confirm': 'StrongTestPass!2026',
            **extra,
        }

        return self.client.post(reverse('register'), data, format='json')

    def test_language_defaults_to_english(self):
        response = self.register()

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['user']['preferred_language'], 'en')
        self.assertEqual(
            User.objects.get(username='languageuser02').preferred_language,
            'en',
        )

    def test_user_can_choose_nepali_when_registering(self):
        response = self.register(preferred_language='ne')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['user']['preferred_language'], 'ne')

    def test_invalid_language_is_rejected_at_registration(self):
        response = self.register(preferred_language='fr')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('preferred_language', response.data)
        self.assertFalse(
            User.objects.filter(username='languageuser02').exists()
        )

    def test_profile_shows_and_updates_language(self):
        self.client.force_authenticate(user=self.user)

        profile = self.client.get(self.profile_url)
        self.assertEqual(profile.data['preferred_language'], 'en')

        response = self.client.patch(
            self.profile_url,
            {'preferred_language': 'ne'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['preferred_language'], 'ne')

        self.user.refresh_from_db()
        self.assertEqual(self.user.preferred_language, 'ne')

    def test_invalid_language_is_rejected_on_profile_update(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.patch(
            self.profile_url,
            {'preferred_language': 'Nepali'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.user.refresh_from_db()
        self.assertEqual(self.user.preferred_language, 'en')

    def test_changing_language_does_not_require_email_verification(self):
        self.client.force_authenticate(user=self.user)

        self.client.patch(
            self.profile_url,
            {'preferred_language': 'ne'},
            format='json',
        )

        self.user.refresh_from_db()
        self.assertIsNotNone(self.user.email_verified_at)
        self.assertEqual(len(mail.outbox), 0)

    def test_login_response_includes_language(self):
        self.user.preferred_language = 'ne'
        self.user.save(update_fields=['preferred_language'])

        csrf_token = self.client.get(reverse('csrf-token')).data['csrfToken']

        response = self.client.post(
            reverse('login'),
            {
                'login': 'languageuser01',
                'password': 'StrongTestPass!2026',
            },
            format='json',
            HTTP_X_CSRFTOKEN=csrf_token,
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['user']['preferred_language'], 'ne')


@mock.patch(
    'apps.accounts.email_verification.send_mail',
    side_effect=SMTPException('Mail server unavailable'),
)
class VerificationEmailFailureTests(APITestCase):

    def setUp(self):
        self.registered_role = Role.objects.get(role_name='Registered User')

        district = District.objects.create(district_name='Kathmandu')
        self.municipality = Municipality.objects.create(
            district=district,
            municipality_name='Kathmandu Metropolitan City',
        )

        self.superadmin = User.objects.create_user(
            username='mailfailadmin',
            full_name='Super Admin',
            email='mailfailadmin@example.com',
            password='StrongTestPass!2026',
            role=Role.objects.get(role_name='Superadmin'),
        )

        self.user = User.objects.create_user(
            username='mailfailuser',
            full_name='Mail Fail User',
            email='mailfailuser@example.com',
            password='StrongTestPass!2026',
            role=self.registered_role,
            email_verified_at=timezone.now(),
        )

    def register(self):
        return self.client.post(
            reverse('register'),
            {
                'username': 'mailfailnew',
                'full_name': 'New User',
                'email': 'mailfailnew@example.com',
                'password': 'StrongTestPass!2026',
                'password_confirm': 'StrongTestPass!2026',
            },
            format='json',
        )

    def test_registration_is_undone_when_email_fails(self, send_mail):
        response = self.register()

        self.assertEqual(
            response.status_code,
            status.HTTP_503_SERVICE_UNAVAILABLE,
        )
        self.assertIn('could not send', response.data['detail'])
        self.assertFalse(
            User.objects.filter(username='mailfailnew').exists()
        )
        send_mail.assert_called_once()

    def test_user_can_register_again_after_email_failure(self, send_mail):
        self.register()

        send_mail.side_effect = None
        response = self.register()

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            User.objects.filter(username='mailfailnew').exists()
        )

    def test_staff_creation_is_undone_when_email_fails(self, send_mail):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.post(
            reverse('staff-account-create'),
            {
                'username': 'mailfailstaff',
                'full_name': 'New Staff',
                'email': 'mailfailstaff@example.com',
                'phone_number': '9800000000',
                'password': 'StrongStaffPass!2026',
                'password_confirm': 'StrongStaffPass!2026',
                'role_name': 'Municipality Staff',
                'municipality': self.municipality.id,
            },
            format='json',
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_503_SERVICE_UNAVAILABLE,
        )
        self.assertFalse(
            User.objects.filter(username='mailfailstaff').exists()
        )

    def test_email_change_is_undone_when_email_fails(self, send_mail):
        self.client.force_authenticate(user=self.user)

        response = self.client.patch(
            reverse('user-profile'),
            {'email': 'changed@example.com', 'full_name': 'Changed Name'},
            format='json',
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_503_SERVICE_UNAVAILABLE,
        )

        stored_user = User.objects.get(pk=self.user.pk)
        self.assertEqual(stored_user.email, 'mailfailuser@example.com')
        self.assertEqual(stored_user.full_name, 'Mail Fail User')
        self.assertIsNotNone(stored_user.email_verified_at)

    def test_profile_update_without_email_change_does_not_send(self, send_mail):
        self.client.force_authenticate(user=self.user)

        response = self.client.patch(
            reverse('user-profile'),
            {'full_name': 'Changed Name'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        send_mail.assert_not_called()

    def test_resend_keeps_generic_response_when_email_fails(self, send_mail):
        User.objects.filter(pk=self.user.pk).update(email_verified_at=None)

        response = self.client.post(
            reverse('resend-verification-email'),
            {'email': 'mailfailuser@example.com'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('If an active, unverified account', response.data['message'])
        send_mail.assert_called_once()


class ApiDocumentationTests(APITestCase):

    def test_schema_is_public_and_lists_endpoints(self):
        response = self.client.get(reverse('api-schema'), {'format': 'json'})

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        schema = response.json()
        paths = schema['paths']

        self.assertEqual(schema['info']['title'], 'Civic Valley API')

        for path in [
            '/api/auth/login/',
            '/api/auth/register/',
            '/api/issues/',
            '/api/issues/{id}/',
            '/api/issues/heatmap/',
            '/api/issues/{id}/vote/',
            '/api/issues/flags/{id}/review/',
            '/api/issues/dashboard/',
        ]:
            self.assertIn(path, paths)

    def test_schema_documents_cookie_authentication(self):
        schema = self.client.get(
            reverse('api-schema'),
            {'format': 'json'},
        ).json()

        self.assertEqual(
            schema['components']['securitySchemes']['cookieAuth'],
            {'type': 'apiKey', 'in': 'cookie', 'name': 'access_token'},
        )

    def test_schema_documents_request_bodies_for_api_views(self):
        paths = self.client.get(
            reverse('api-schema'),
            {'format': 'json'},
        ).json()['paths']

        vote = paths['/api/issues/{id}/vote/']['post']
        login = paths['/api/auth/login/']['post']

        self.assertIn('requestBody', vote)
        self.assertIn('requestBody', login)

    def test_swagger_page_loads(self):
        response = self.client.get(reverse('api-docs'))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('swagger', response.content.decode().lower())

    def test_schema_generates_without_warnings(self):
        output_path = os.path.join(
            os.path.dirname(__file__),
            '__schema_test_output.yml',
        )

        try:
            call_command(
                'spectacular',
                '--validate',
                '--fail-on-warn',
                '--file',
                output_path,
            )
        finally:
            if os.path.exists(output_path):
                os.remove(output_path)


class EnvironmentSettingHelperTests(APITestCase):

    def test_env_list_splits_and_trims_values(self):
        self.assertEqual(
            env_list(" api.example.com, ,www.example.com ", []),
            ["api.example.com", "www.example.com"],
        )

    def test_env_list_uses_default_when_unset(self):
        self.assertEqual(env_list(None, ["localhost"]), ["localhost"])

    def test_env_bool_reads_true_and_false(self):
        self.assertTrue(env_bool("True", False))
        self.assertTrue(env_bool("1", False))
        self.assertFalse(env_bool("false", True))
        self.assertTrue(env_bool(None, True))

    def test_env_bool_rejects_unknown_values(self):
        with self.assertRaises(ImproperlyConfigured):
            env_bool("maybe", False)

    def test_cookie_samesite_defaults_to_lax(self):
        self.assertEqual(cookie_samesite(None, False), "Lax")
        self.assertEqual(cookie_samesite("strict", False), "Strict")

    def test_cookie_samesite_none_requires_secure_cookies(self):
        with self.assertRaises(ImproperlyConfigured):
            cookie_samesite("None", False)

        self.assertEqual(cookie_samesite("None", True), "None")

    def test_cookie_samesite_rejects_unknown_values(self):
        with self.assertRaises(ImproperlyConfigured):
            cookie_samesite("Sometimes", True)


class AuthCookieSettingsTests(APITestCase):

    def setUp(self):
        role = Role.objects.get(role_name='Registered User')

        self.user = User.objects.create_user(
            username='cookiesettings',
            full_name='Cookie Settings',
            email='cookiesettings@example.com',
            password='StrongTestPass!2026',
            role=role,
            email_verified_at=timezone.now(),
        )

        csrf_response = self.client.get(reverse('csrf-token'))
        self.csrf_token = csrf_response.data['csrfToken']

    def login(self):
        return self.client.post(
            reverse('login'),
            {
                'login': 'cookiesettings',
                'password': 'StrongTestPass!2026',
            },
            format='json',
            HTTP_X_CSRFTOKEN=self.csrf_token,
        )

    def test_development_defaults_keep_cookies_lax_and_not_secure(self):
        response = self.login()

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        for key in ['access_token', 'refresh_token']:
            self.assertFalse(response.cookies[key]['secure'])
            self.assertEqual(response.cookies[key]['samesite'], 'Lax')

    @override_settings(AUTH_COOKIE_SECURE=True, AUTH_COOKIE_SAMESITE='None')
    def test_login_cookies_follow_deployment_settings(self):
        response = self.login()

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        for key in ['access_token', 'refresh_token']:
            self.assertTrue(response.cookies[key]['secure'])
            self.assertEqual(response.cookies[key]['samesite'], 'None')
            self.assertTrue(response.cookies[key]['httponly'])

    @override_settings(AUTH_COOKIE_SECURE=True, AUTH_COOKIE_SAMESITE='Strict')
    def test_refreshed_cookie_follows_deployment_settings(self):
        self.client.cookies['refresh_token'] = str(
            RefreshToken.for_user(self.user)
        )

        response = self.client.post(
            reverse('refresh-token'),
            {},
            format='json',
            HTTP_X_CSRFTOKEN=self.csrf_token,
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.cookies['access_token']['secure'])
        self.assertEqual(response.cookies['access_token']['samesite'], 'Strict')

    @override_settings(AUTH_COOKIE_SECURE=True, AUTH_COOKIE_SAMESITE='Strict')
    def test_logout_clears_cookies_with_matching_settings(self):
        self.login()

        response = self.client.post(
            reverse('logout'),
            {},
            format='json',
            HTTP_X_CSRFTOKEN=self.csrf_token,
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        for key in ['access_token', 'refresh_token']:
            self.assertEqual(response.cookies[key].value, '')
            self.assertEqual(response.cookies[key]['samesite'], 'Strict')
