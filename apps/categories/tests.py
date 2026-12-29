
from io import StringIO

from django.core.management import call_command
from django.urls import reverse

from rest_framework import status
from rest_framework.test import APITestCase

from apps.accounts.models import Role, User
from apps.categories.management.commands.seed_categories import (
    DEFAULT_CATEGORIES,
)
from apps.categories.models import Category
from apps.geography.models import District, Municipality, Ward
from apps.issues.models import Issue


class CategoryManagementTests(APITestCase):

    def setUp(self):
        self.registered_role = Role.objects.get(
            role_name="Registered User"
        )
        self.staff_role = Role.objects.get(
            role_name="Municipality Staff"
        )
        self.admin_role = Role.objects.get(
            role_name="District Admin"
        )
        self.superadmin_role = Role.objects.get(
            role_name="Superadmin"
        )

        self.user = User.objects.create_user(
            username="categoryuser",
            email="categoryuser@example.com",
            password="TestPassword123!",
            full_name="Category User",
            role=self.registered_role,
        )

        self.staff_user = User.objects.create_user(
            username="categorystaff",
            email="categorystaff@example.com",
            password="TestPassword123!",
            full_name="Category Staff",
            role=self.staff_role,
        )

        self.admin_user = User.objects.create_user(
            username="categoryadmin",
            email="categoryadmin@example.com",
            password="TestPassword123!",
            full_name="Category Admin",
            role=self.admin_role,
        )

        self.superadmin = User.objects.create_user(
            username="categorysuperadmin",
            email="categorysuperadmin@example.com",
            password="TestPassword123!",
            full_name="Category Superadmin",
            role=self.superadmin_role,
        )

        self.category = Category.objects.create(
            category_name_en="Road Damage",
            category_name_ne="सडक क्षति",
            description_en="Damaged roads",
            description_ne="क्षतिग्रस्त सडक",
            is_active=True,
        )

        self.inactive_category = Category.objects.create(
            category_name_en="Old Category",
            category_name_ne="पुरानो वर्ग",
            description_en="Inactive category",
            description_ne="निष्क्रिय वर्ग",
            is_active=False,
        )

        self.list_url = reverse("category-list-create")

        self.detail_url = reverse(
            "category-detail",
            kwargs={"pk": self.category.id},
        )

        self.category_data = {
            "category_name_en": "Water Supply",
            "category_name_ne": "खानेपानी",
            "description_en": "Water supply problems",
            "description_ne": "खानेपानी सम्बन्धी समस्या",
            "is_active": True,
        }

        self.district = District.objects.create(
            district_name="Test District"
        )

        self.municipality = Municipality.objects.create(
            district=self.district,
            municipality_name="Test Municipality",
        )

        self.ward = Ward.objects.create(
            municipality=self.municipality,
            ward_number=1,
        )

    # Public category access tests

    def test_guest_can_view_active_categories(self):
        response = self.client.get(self.list_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.assertEqual(len(response.data["results"]), 1)
        self.assertEqual(
            response.data["results"][0]["category_name_en"],
            "Road Damage",
        )

    def test_inactive_categories_are_hidden_from_public_list(self):
        response = self.client.get(self.list_url)

        category_names = [
            category["category_name_en"]
            for category in response.data["results"]
        ]

        self.assertNotIn("Old Category", category_names)

    def test_superadmin_can_view_all_categories(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.get(self.list_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.assertEqual(len(response.data["results"]), 2)

    def test_guest_can_view_category_detail(self):
        response = self.client.get(self.detail_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.assertEqual(
            response.data["category_name_en"],
            "Road Damage",
        )

    # Category creation tests

    def test_superadmin_can_create_category(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.post(
            self.list_url,
            self.category_data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
        )

        self.assertTrue(
            Category.objects.filter(
                category_name_en="Water Supply"
            ).exists()
        )

    def test_registered_user_cannot_create_category(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            self.list_url,
            self.category_data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_municipality_staff_cannot_create_category(self):
        self.client.force_authenticate(user=self.staff_user)

        response = self.client.post(
            self.list_url,
            self.category_data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_district_admin_cannot_create_category(self):
        self.client.force_authenticate(user=self.admin_user)

        response = self.client.post(
            self.list_url,
            self.category_data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_guest_cannot_create_category(self):
        response = self.client.post(
            self.list_url,
            self.category_data,
            format="json",
        )

        self.assertIn(
            response.status_code,
            [
                status.HTTP_401_UNAUTHORIZED,
                status.HTTP_403_FORBIDDEN,
            ],
        )

    # Category update tests

    def test_superadmin_can_update_category(self):
        self.client.force_authenticate(user=self.superadmin)

        data = {
            "category_name_en": "Updated Road Damage",
            "category_name_ne": "परिमार्जित सडक क्षति",
            "description_en": "Updated description",
            "description_ne": "परिमार्जित विवरण",
            "is_active": True,
        }

        response = self.client.patch(
            self.detail_url,
            data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.category.refresh_from_db()

        self.assertEqual(
            self.category.category_name_en,
            "Updated Road Damage",
        )

    def test_superadmin_can_change_the_display_order(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.patch(
            self.detail_url, {"display_order": 5}, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.category.refresh_from_db()
        self.assertEqual(self.category.display_order, 5)

    def test_district_admin_cannot_change_the_display_order(self):
        self.client.force_authenticate(user=self.admin_user)

        response = self.client.patch(
            self.detail_url, {"display_order": 5}, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.category.refresh_from_db()
        self.assertEqual(self.category.display_order, 0)

    def test_registered_user_cannot_update_category(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.patch(
            self.detail_url,
            {"category_name_en": "Changed Name"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

    # Category deletion tests

    def test_superadmin_can_delete_unused_category(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.delete(self.detail_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_204_NO_CONTENT,
        )

        self.assertFalse(
            Category.objects.filter(
                id=self.category.id
            ).exists()
        )

    def test_category_in_use_cannot_be_deleted(self):
        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        self.client.force_authenticate(user=self.superadmin)

        response = self.client.delete(self.detail_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_409_CONFLICT,
        )

        self.assertTrue(
            Category.objects.filter(
                id=self.category.id
            ).exists()
        )

    def test_registered_user_cannot_delete_category(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.delete(self.detail_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )


class SeedCategoriesCommandTests(APITestCase):

    def seed(self, *args):
        output = StringIO()
        call_command("seed_categories", *args, stdout=output)
        return output.getvalue()

    def test_adds_the_default_categories_in_english_and_nepali(self):
        output = self.seed()

        self.assertIn("Created: 7", output)
        self.assertEqual(Category.objects.count(), 7)

        for category_data in DEFAULT_CATEGORIES:
            category = Category.objects.get(
                category_name_en=category_data["category_name_en"]
            )
            self.assertTrue(category.category_name_ne)
            self.assertTrue(category.description_en)
            self.assertTrue(category.description_ne)
            self.assertTrue(category.is_active)

        self.assertEqual(
            sorted(Category.objects.values_list(
                "category_name_en", flat=True
            )),
            [
                "Drainage and Sewage",
                "Others",
                "Public Infrastructure",
                "Roads and Footpaths",
                "Streetlights",
                "Waste Management",
                "Water Supply",
            ],
        )

    def test_running_again_adds_nothing(self):
        self.seed()
        output = self.seed()

        self.assertIn("Created: 0", output)
        self.assertIn("Existing: 7", output)
        self.assertEqual(Category.objects.count(), 7)

    def test_keeps_other_categories_and_administrator_changes(self):
        Category.objects.create(
            category_name_en="Road Damage",
            category_name_ne="सडक क्षति",
            description_en="Damaged roads and potholes",
            description_ne="क्षतिग्रस्त सडक",
        )
        Category.objects.create(
            category_name_en="Streetlights",
            category_name_ne="सडक बत्ती",
            description_en="Edited by an administrator",
            description_ne="प्रशासकले सम्पादन गरेको",
            is_active=False,
        )

        output = self.seed()

        self.assertIn("Created: 6", output)
        self.assertIn("Existing: 1", output)
        self.assertEqual(Category.objects.count(), 8)
        self.assertTrue(
            Category.objects.filter(category_name_en="Road Damage").exists()
        )

        streetlights = Category.objects.get(category_name_en="Streetlights")
        self.assertEqual(
            streetlights.description_en,
            "Edited by an administrator",
        )
        self.assertFalse(streetlights.is_active)

    def test_dry_run_saves_nothing(self):
        output = self.seed("--dry-run")

        self.assertIn("DRY RUN", output)
        self.assertIn("Created: 7", output)
        self.assertEqual(Category.objects.count(), 0)

    def test_seeded_categories_are_listed_publicly(self):
        self.seed()

        response = self.client.get(reverse("category-list-create"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 7)

    def test_others_is_listed_last(self):
        self.seed()
        # A category added later still comes before Others.
        Category.objects.create(
            category_name_en="Zoo and Parks",
            category_name_ne="चिडियाखाना र पार्क",
            description_en="Parks",
            description_ne="पार्क",
        )

        response = self.client.get(reverse("category-list-create"))
        names = [item["category_name_en"] for item in response.data["results"]]

        self.assertEqual(names[-1], "Others")
        self.assertEqual(names[:-1], sorted(names[:-1]))
        others = response.data["results"][-1]
        self.assertEqual(others["category_name_ne"], "अन्य")
        self.assertEqual(others["display_order"], 100)
