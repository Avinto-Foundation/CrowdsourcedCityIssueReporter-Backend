
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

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


class TokenLifecycleTests(APITestCase):

    def setUp(self):
        role = Role.objects.get(role_name='Registered User')

        self.user = User.objects.create_user(
            username='tokenuser01',
            full_name='Token User',
            email='tokenuser01@example.com',
            password='StrongTestPass!2026',
            role=role,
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
