from io import BytesIO
from unittest import mock
from datetime import datetime, timezone as dt_timezone
from PIL import Image
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from django.urls import reverse

from rest_framework import status
from rest_framework.test import APITestCase

from apps.accounts.models import Role, User
from apps.categories.models import Category
from apps.geography.models import District, Municipality, Ward
from apps.issues.views import build_resolution_stats
from apps.issues.models import (
    Issue,
    IssueImage,
    IssueVote,
    IssueComment,
    IssueFlag,
    IssueSubscription,
    IssueNotification,
    IssueStatusHistory,
    IssueAssignmentHistory,
    IssuePriorityHistory,
    IssueReopenRequest,
)


class IssueCreationTests(APITestCase):

    def setUp(self):
        self.registered_role = Role.objects.get(
            role_name="Registered User"
        )

        self.staff_role = Role.objects.get(
            role_name="Municipality Staff"
        )

        self.user = User.objects.create_user(
            username="testissueuser",
            email="testissueuser@example.com",
            password="TestPassword123!",
            full_name="Test Issue User",
            role=self.registered_role,
        )

        self.staff_user = User.objects.create_user(
            username="teststaff",
            email="teststaff@example.com",
            password="TestPassword123!",
            full_name="Test Staff User",
            role=self.staff_role,
        )

        self.category = Category.objects.create(
            category_name_en="Road Damage",
            category_name_ne="सडक क्षति",
            description_en="Damaged roads",
            description_ne="क्षतिग्रस्त सडक",
            is_active=True,
        )

        self.district = District.objects.create(
            district_name="Test District",
            district_name_ne="परीक्षण जिल्ला",
        )

        self.municipality = Municipality.objects.create(
            district=self.district,
            municipality_name="Test Municipality",
            municipality_name_ne="परीक्षण नगरपालिका",
        )

        self.ward = Ward.objects.create(
            municipality=self.municipality,
            ward_number=1,
        )

        self.second_category = Category.objects.create(
            category_name_en="Water Supply",
            category_name_ne="खानेपानी",
            description_en="Water supply problems",
            description_ne="खानेपानी सम्बन्धी समस्या",
            is_active=True,
        )

        self.second_district = District.objects.create(
            district_name="Second Test District"
        )

        self.second_municipality = Municipality.objects.create(
            district=self.second_district,
            municipality_name="Second Test Municipality",
        )

        self.second_ward = Ward.objects.create(
            municipality=self.second_municipality,
            ward_number=2,
        )

        self.url = reverse("issue-create")

        self.issue_data = {
            "category": self.category.id,
            "ward": self.ward.id,
            "title": "Pothole on Main Road",
            "description": "There is a large pothole on the road.",
            "latitude": 27.7172,
            "longitude": 85.3240,
        }

    # Issue creation tests

    def test_registered_user_can_create_issue(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            self.url,
            self.issue_data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
        )

        self.assertEqual(Issue.objects.count(), 1)

        issue = Issue.objects.first()

        self.assertEqual(issue.user, self.user)
        self.assertEqual(issue.title, self.issue_data["title"])
        self.assertEqual(issue.status, "Submitted")

    def test_guest_cannot_create_issue(self):
        response = self.client.post(
            self.url,
            self.issue_data,
            format="json",
        )

        self.assertIn(response.status_code, [
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        ])

        self.assertEqual(Issue.objects.count(), 0)

    def test_municipality_staff_cannot_create_issue(self):
        self.client.force_authenticate(user=self.staff_user)

        response = self.client.post(
            self.url,
            self.issue_data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

        self.assertEqual(Issue.objects.count(), 0)

    def test_user_cannot_create_issue_with_inactive_category(self):
        self.client.force_authenticate(user=self.user)

        self.category.is_active = False
        self.category.save()

        response = self.client.post(
            self.url,
            self.issue_data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertEqual(Issue.objects.count(), 0)

    def test_required_fields_cannot_be_missing(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            self.url,
            {},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertEqual(Issue.objects.count(), 0)

    def test_invalid_latitude_is_rejected(self):
        self.client.force_authenticate(user=self.user)

        data = self.issue_data.copy()
        data["latitude"] = 100

        response = self.client.post(
            self.url,
            data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertEqual(Issue.objects.count(), 0)

    def test_invalid_longitude_is_rejected(self):
        self.client.force_authenticate(user=self.user)

        data = self.issue_data.copy()
        data["longitude"] = 200

        response = self.client.post(
            self.url,
            data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertEqual(Issue.objects.count(), 0)

    def test_user_cannot_set_issue_priority(self):
        self.client.force_authenticate(user=self.user)

        data = self.issue_data.copy()
        data["priority"] = "Urgent"

        response = self.client.post(
            self.url,
            data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
        )

        issue = Issue.objects.get()

        self.assertEqual(issue.priority, "Medium")

    # Issue voting tests

    def test_registered_user_can_upvote_issue(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            reverse("issue-vote", kwargs={"pk": issue.id})
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
        )

        self.assertTrue(
            IssueVote.objects.filter(
                issue=issue,
                user=self.user
            ).exists()
        )

    def test_user_cannot_upvote_same_issue_twice(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        self.client.force_authenticate(user=self.user)

        self.client.post(
            reverse("issue-vote", kwargs={"pk": issue.id})
        )

        response = self.client.post(
            reverse("issue-vote", kwargs={"pk": issue.id})
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertEqual(
            IssueVote.objects.filter(
                issue=issue,
                user=self.user
            ).count(),
            1
        )

    def test_registered_user_can_remove_upvote(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        IssueVote.objects.create(
            issue=issue,
            user=self.user
        )

        self.client.force_authenticate(user=self.user)

        response = self.client.delete(
            reverse("issue-unvote", kwargs={"pk": issue.id})
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.assertFalse(
            IssueVote.objects.filter(
                issue=issue,
                user=self.user
            ).exists()
        )

    def test_user_cannot_remove_vote_they_have_not_made(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        self.client.force_authenticate(user=self.user)

        response = self.client.delete(
            reverse("issue-unvote", kwargs={"pk": issue.id})
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND,
        )

    def test_guest_cannot_upvote_issue(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        response = self.client.post(
            reverse("issue-vote", kwargs={"pk": issue.id})
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_municipality_staff_cannot_upvote_issue(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        self.client.force_authenticate(user=self.staff_user)

        response = self.client.post(
            reverse("issue-vote", kwargs={"pk": issue.id})
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_user_cannot_upvote_nonexistent_issue(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            reverse("issue-vote", kwargs={"pk": 99999})
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND,
        )

    def test_issue_list_displays_vote_count(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        IssueVote.objects.create(
            issue=issue,
            user=self.user
        )

        response = self.client.get(reverse("issue-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["results"][0]["upvote_count"], 1)

    def create_issues_with_votes(self, count):
        voter = User.objects.create_user(
            username=f"voter{count}",
            email=f"voter{count}@example.com",
            password="TestPassword123!",
            full_name="Voter",
            role=self.registered_role,
        )

        for number in range(count):
            issue = Issue.objects.create(
                user=self.user,
                category=self.category,
                ward=self.ward,
                title=f"Issue {number}",
                description="Test description",
                latitude=27.7172,
                longitude=85.3240,
            )

            IssueVote.objects.create(issue=issue, user=self.user)
            IssueVote.objects.create(issue=issue, user=voter)

    def count_issue_list_queries(self, params=None):
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(reverse("issue-list"), params or {})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return len(queries), response

    def test_issue_list_query_count_does_not_grow_with_issues(self):
        self.create_issues_with_votes(2)
        small_query_count, response = self.count_issue_list_queries()

        self.assertEqual(len(response.data["results"]), 2)

        self.create_issues_with_votes(4)
        large_query_count, response = self.count_issue_list_queries()

        self.assertEqual(len(response.data["results"]), 6)
        self.assertEqual(small_query_count, large_query_count)

    def test_issue_list_returns_correct_vote_counts_for_each_issue(self):
        self.create_issues_with_votes(3)

        query_count, response = self.count_issue_list_queries()

        for public_issue in response.data["results"]:
            self.assertEqual(public_issue["upvote_count"], 2)

    def test_most_upvoted_sort_uses_vote_counts(self):
        self.create_issues_with_votes(1)

        popular_issue = Issue.objects.get(title="Issue 0")
        quiet_issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Quiet issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        query_count, response = self.count_issue_list_queries(
            {"sort": "most_upvoted"}
        )

        results = response.data["results"]

        self.assertEqual(results[0]["id"], popular_issue.id)
        self.assertEqual(results[0]["upvote_count"], 2)
        self.assertEqual(results[1]["id"], quiet_issue.id)
        self.assertEqual(results[1]["upvote_count"], 0)

    def test_issue_vote_count_is_zero_by_default(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        response = self.client.get(
            reverse("issue-detail", kwargs={"pk": issue.id})
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["upvote_count"], 0)

    # Issue map API tests

    def test_guest_can_view_issue_map(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Damaged road",
            description="Road needs repair.",
            latitude=27.7172,
            longitude=85.3240,
        )

        response = self.client.get(reverse("issue-map"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)

        map_issue = response.data["results"][0]

        self.assertEqual(map_issue["id"], issue.id)
        self.assertEqual(map_issue["title"], "Damaged road")

    def test_issue_map_returns_rounded_coordinates_and_category_names(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Damaged road",
            description="Road needs repair.",
            latitude=27.7172,
            longitude=85.3240,
        )

        response = self.client.get(reverse("issue-map"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        map_issue = response.data["results"][0]

        self.assertEqual(map_issue["latitude"], 27.72)
        self.assertEqual(map_issue["longitude"], 85.32)

        self.assertEqual(
            map_issue["category"]["name_en"],
            self.category.category_name_en,
        )
        self.assertEqual(
            map_issue["category"]["name_ne"],
            self.category.category_name_ne,
        )

        self.assertEqual(map_issue["status"], "Submitted")
        self.assertEqual(map_issue["priority"], "Medium")

        # Exact coordinates must remain unchanged in the database.
        issue.refresh_from_db()

        self.assertEqual(str(issue.latitude), "27.717200")
        self.assertEqual(str(issue.longitude), "85.324000")

    def test_issue_map_uses_same_public_precision_as_list_and_detail(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Broken streetlight",
            description="Streetlight is not working.",
            latitude=27.712345,
            longitude=85.316789,
        )

        map_response = self.client.get(reverse("issue-map"))
        list_response = self.client.get(reverse("issue-list"))
        detail_response = self.client.get(
            reverse("issue-detail", args=[issue.id])
        )

        map_issue = map_response.data["results"][0]
        list_issue = list_response.data["results"][0]

        for public_issue in [map_issue, list_issue, detail_response.data]:
            self.assertEqual(public_issue["latitude"], 27.71)
            self.assertEqual(public_issue["longitude"], 85.32)

    def test_issue_map_can_filter_by_category(self):
        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Damaged road",
            description="Road needs repair.",
            latitude=27.7172,
            longitude=85.3240,
        )

        Issue.objects.create(
            user=self.user,
            category=self.second_category,
            ward=self.ward,
            title="Water supply problem",
            description="No water supply.",
            latitude=27.7180,
            longitude=85.3250,
        )

        response = self.client.get(
            reverse("issue-map"),
            {"category": self.category.id},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(
            response.data["results"][0]["category"]["id"],
            self.category.id,
        )

    def test_issue_map_returns_100_issues_by_default(self):
        Issue.objects.bulk_create([
            Issue(
                user=self.user,
                category=self.category,
                ward=self.ward,
                title=f"Map issue {i}",
                description="Test map issue.",
                latitude=27.7172,
                longitude=85.3240,
            )
            for i in range(101)
        ])

        response = self.client.get(reverse("issue-map"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 101)
        self.assertEqual(len(response.data["results"]), 100)
        self.assertIsNotNone(response.data["next"])

    def test_issue_map_page_size_cannot_exceed_500(self):
        Issue.objects.bulk_create([
            Issue(
                user=self.user,
                category=self.category,
                ward=self.ward,
                title=f"Map issue {i}",
                description="Test map issue.",
                latitude=27.7172,
                longitude=85.3240,
            )
            for i in range(501)
        ])

        response = self.client.get(
            reverse("issue-map"),
            {"page_size": 1000},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 501)
        self.assertEqual(len(response.data["results"]), 500)
        self.assertIsNotNone(response.data["next"])

    def test_issue_map_filters_by_visible_map_area(self):
        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Issue inside map area",
            description="Inside the visible map.",
            latitude=27.7172,
            longitude=85.3240,
        )

        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Issue outside map area",
            description="Outside the visible map.",
            latitude=27.8000,
            longitude=85.4000,
        )

        response = self.client.get(
            reverse("issue-map"),
            {
                "min_lat": 27.7000,
                "max_lat": 27.7300,
                "min_lng": 85.3000,
                "max_lng": 85.3500,
            },
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(
            response.data["results"][0]["title"],
            "Issue inside map area",
        )

    def test_issue_map_area_uses_public_locations_only(self):
        # Stored at 27.717213, shown publicly as 27.72. Boxes that contain
        # the exact location but not the public one must not find it, or
        # shrinking boxes could reveal where the issue really is.
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Precisely located issue",
            description="Exact location must stay private.",
            latitude=27.717213,
            longitude=85.324087,
        )

        def found(min_lat, max_lat, min_lng, max_lng):
            response = self.client.get(
                reverse("issue-map"),
                {
                    "min_lat": min_lat,
                    "max_lat": max_lat,
                    "min_lng": min_lng,
                    "max_lng": max_lng,
                },
            )
            self.assertEqual(response.status_code, status.HTTP_200_OK)
            return issue.id in {
                result["id"] for result in response.data["results"]
            }

        # A tight box around the exact location: not found.
        self.assertFalse(found(27.7172, 27.7173, 85.3240, 85.3241))
        # A box around the public location: found.
        self.assertTrue(found(27.72, 27.72, 85.32, 85.32))
        # Every box splitting the public cell gives the same answer.
        self.assertFalse(found(27.7150, 27.7199, 85.3150, 85.3249))

    def test_issue_map_rejects_incomplete_map_boundaries(self):
        response = self.client.get(
            reverse("issue-map"),
            {
                "min_lat": 27.7000,
                "max_lat": 27.7300,
            },
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_issue_map_rejects_non_numeric_map_boundaries(self):
        response = self.client.get(
            reverse("issue-map"),
            {
                "min_lat": "abc",
                "max_lat": 27.7300,
                "min_lng": 85.3000,
                "max_lng": 85.3500,
            },
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_issue_map_rejects_invalid_map_boundary_ranges(self):
        response = self.client.get(
            reverse("issue-map"),
            {
                "min_lat": 28.0000,
                "max_lat": 27.0000,
                "min_lng": 85.3000,
                "max_lng": 85.3500,
            },
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_issue_map_filters_by_district(self):
        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Kathmandu issue",
            description="Test issue.",
            latitude=27.7172,
            longitude=85.3240,
        )

        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.second_ward,
            title="Other district issue",
            description="Test issue.",
            latitude=27.5000,
            longitude=85.0000,
        )

        response = self.client.get(
            reverse("issue-map"),
            {"district": self.district.id},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(
            response.data["results"][0]["title"],
            "Kathmandu issue",
        )

    def test_issue_map_filters_by_municipality(self):
        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="First municipality issue",
            description="Test issue.",
            latitude=27.7172,
            longitude=85.3240,
        )

        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.second_ward,
            title="Second municipality issue",
            description="Test issue.",
            latitude=27.5000,
            longitude=85.0000,
        )

        response = self.client.get(
            reverse("issue-map"),
            {"municipality": self.municipality.id},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(
            response.data["results"][0]["title"],
            "First municipality issue",
        )

    def test_issue_map_filters_by_ward(self):
        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="First ward issue",
            description="Test issue.",
            latitude=27.7172,
            longitude=85.3240,
        )

        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.second_ward,
            title="Second ward issue",
            description="Test issue.",
            latitude=27.5000,
            longitude=85.0000,
        )

        response = self.client.get(
            reverse("issue-map"),
            {"ward": self.ward.id},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(
            response.data["results"][0]["title"],
            "First ward issue",
        )

    def test_issue_map_filters_by_status(self):
        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Submitted issue",
            description="Test issue.",
            latitude=27.7172,
            longitude=85.3240,
        )

        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Resolved issue",
            description="Test issue.",
            latitude=27.7172,
            longitude=85.3240,
            status="Resolved",
        )

        response = self.client.get(
            reverse("issue-map"),
            {"status": "Resolved"},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(
            response.data["results"][0]["title"],
            "Resolved issue",
        )

    def test_issue_map_rejects_non_numeric_filter_id(self):
        response = self.client.get(
            reverse("issue-map"),
            {"category": "abc"},
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_issue_map_rejects_zero_filter_id(self):
        response = self.client.get(
            reverse("issue-map"),
            {"district": "0"},
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_issue_map_returns_empty_for_nonexistent_filter_id(self):
        response = self.client.get(
            reverse("issue-map"),
            {"category": "999999"},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 0)

    def test_issue_map_rejects_invalid_status(self):
        response = self.client.get(
            reverse("issue-map"),
            {"status": "InvalidStatus"},
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    # Public issue listing and detail tests

    def test_guest_can_view_issue_list(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title=self.issue_data["title"],
            description=self.issue_data["description"],
            latitude=self.issue_data["latitude"],
            longitude=self.issue_data["longitude"],
        )

        response = self.client.get(reverse("issue-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["results"]), 1)

        public_issue = response.data["results"][0]

        self.assertEqual(public_issue["latitude"], 27.72)
        self.assertEqual(public_issue["longitude"], 85.32)

        ward_details = public_issue["ward_details"]

        self.assertEqual(ward_details["id"], self.ward.id)
        self.assertEqual(ward_details["ward_number"], 1)
        self.assertEqual(ward_details["municipality"], self.municipality.id)
        self.assertEqual(
            ward_details["municipality_name"],
            "Test Municipality",
        )
        self.assertEqual(
            ward_details["municipality_name_ne"],
            "परीक्षण नगरपालिका",
        )
        self.assertEqual(ward_details["district"], self.district.id)
        self.assertEqual(
            ward_details["district_name"],
            "Test District",
        )
        self.assertEqual(
            ward_details["district_name_ne"],
            "परीक्षण जिल्ला",
        )

        issue.refresh_from_db()
        self.assertEqual(float(issue.latitude), 27.7172)
        self.assertEqual(float(issue.longitude), 85.3240)

    def test_public_issue_list_includes_status_priority_and_category(self):
        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title=self.issue_data["title"],
            description=self.issue_data["description"],
            latitude=self.issue_data["latitude"],
            longitude=self.issue_data["longitude"],
            status="In Progress",
            priority="High",
        )

        response = self.client.get(reverse("issue-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        public_issue = response.data["results"][0]

        self.assertEqual(public_issue["status"], "In Progress")
        self.assertEqual(public_issue["priority"], "High")
        self.assertEqual(public_issue["category"], self.category.id)
        self.assertEqual(
            public_issue["category_details"],
            {
                "id": self.category.id,
                "name_en": self.category.category_name_en,
                "name_ne": self.category.category_name_ne,
            },
        )

    def test_public_issue_detail_includes_status_priority_and_category(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title=self.issue_data["title"],
            description=self.issue_data["description"],
            latitude=self.issue_data["latitude"],
            longitude=self.issue_data["longitude"],
            status="Resolved",
            priority="Urgent",
        )

        response = self.client.get(
            reverse("issue-detail", args=[issue.id])
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], "Resolved")
        self.assertEqual(response.data["priority"], "Urgent")
        self.assertEqual(
            response.data["category_details"]["name_en"],
            self.category.category_name_en,
        )

    def test_public_issue_responses_do_not_expose_reporter(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title=self.issue_data["title"],
            description=self.issue_data["description"],
            latitude=self.issue_data["latitude"],
            longitude=self.issue_data["longitude"],
        )

        list_issue = self.client.get(reverse("issue-list")).data["results"][0]
        detail_issue = self.client.get(
            reverse("issue-detail", args=[issue.id])
        ).data

        for public_issue in [list_issue, detail_issue]:
            self.assertNotIn("user", public_issue)
            self.assertNotIn("assigned_to", public_issue)

    def test_reporter_cannot_set_status_or_priority_when_creating(self):
        self.client.force_authenticate(user=self.user)

        data = {
            **self.issue_data,
            "status": "Resolved",
            "priority": "Urgent",
        }

        response = self.client.post(self.url, data, format="json")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["status"], "Submitted")
        self.assertEqual(response.data["priority"], "Medium")
        self.assertEqual(
            response.data["category_details"]["id"],
            self.category.id,
        )

        issue = Issue.objects.get(pk=response.data["id"])
        self.assertEqual(issue.status, "Submitted")
        self.assertEqual(issue.priority, "Medium")

    def test_guest_can_view_issue_details(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title=self.issue_data["title"],
            description=self.issue_data["description"],
            latitude=self.issue_data["latitude"],
            longitude=self.issue_data["longitude"],
        )

        response = self.client.get(
            reverse("issue-detail", kwargs={"pk": issue.id})
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["title"], issue.title)
        self.assertEqual(response.data["latitude"], 27.72)
        self.assertEqual(response.data["longitude"], 85.32)

        ward_details = response.data["ward_details"]

        self.assertEqual(ward_details["id"], self.ward.id)
        self.assertEqual(ward_details["ward_number"], 1)
        self.assertEqual(ward_details["municipality"], self.municipality.id)
        self.assertEqual(
            ward_details["municipality_name"],
            "Test Municipality",
        )
        self.assertEqual(
            ward_details["municipality_name_ne"],
            "परीक्षण नगरपालिका",
        )
        self.assertEqual(ward_details["district"], self.district.id)
        self.assertEqual(
            ward_details["district_name"],
            "Test District",
        )
        self.assertEqual(
            ward_details["district_name_ne"],
            "परीक्षण जिल्ला",
        )

        issue.refresh_from_db()
        self.assertEqual(float(issue.latitude), 27.7172)
        self.assertEqual(float(issue.longitude), 85.3240)

    def test_nonexistent_issue_returns_404(self):
        response = self.client.get(
            reverse("issue-detail", kwargs={"pk": 9999})
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND,
        )

    # Issue filtering tests

    def test_filter_issues_by_category(self):
        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Road Damage Issue",
            description="Damaged road",
            latitude=27.7172,
            longitude=85.3240,
        )

        Issue.objects.create(
            user=self.user,
            category=self.second_category,
            ward=self.second_ward,
            title="Water Supply Issue",
            description="No water supply",
            latitude=27.7000,
            longitude=85.3000,
        )

        response = self.client.get(
            reverse("issue-list"),
            {"category": self.category.id},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["results"]), 1)
        self.assertEqual(
            response.data["results"][0]["title"],
            "Road Damage Issue",
        )

    def test_filter_issues_by_district(self):
        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="First District Issue",
            description="Issue in first district",
            latitude=27.7172,
            longitude=85.3240,
        )

        Issue.objects.create(
            user=self.user,
            category=self.second_category,
            ward=self.second_ward,
            title="Second District Issue",
            description="Issue in second district",
            latitude=27.7000,
            longitude=85.3000,
        )

        response = self.client.get(
            reverse("issue-list"),
            {"district": self.district.id},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["results"]), 1)
        self.assertEqual(
            response.data["results"][0]["title"],
            "First District Issue",
        )

    def test_filter_issues_by_municipality(self):
        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="First Municipality Issue",
            description="Issue in first municipality",
            latitude=27.7172,
            longitude=85.3240,
        )

        Issue.objects.create(
            user=self.user,
            category=self.second_category,
            ward=self.second_ward,
            title="Second Municipality Issue",
            description="Issue in second municipality",
            latitude=27.7000,
            longitude=85.3000,
        )

        response = self.client.get(
            reverse("issue-list"),
            {"municipality": self.municipality.id},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["results"]), 1)
        self.assertEqual(
            response.data["results"][0]["title"],
            "First Municipality Issue",
        )

    def test_filter_issues_by_ward(self):
        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Ward 1 Issue",
            description="Issue in ward 1",
            latitude=27.7172,
            longitude=85.3240,
        )

        Issue.objects.create(
            user=self.user,
            category=self.second_category,
            ward=self.second_ward,
            title="Ward 2 Issue",
            description="Issue in ward 2",
            latitude=27.7000,
            longitude=85.3000,
        )

        response = self.client.get(
            reverse("issue-list"),
            {"ward": self.ward.id},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["results"]), 1)
        self.assertEqual(
            response.data["results"][0]["title"],
            "Ward 1 Issue",
        )

    # Issue search tests

    def test_search_issues_by_title(self):
        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Pothole on Main Road",
            description="Damaged road surface",
            latitude=27.7172,
            longitude=85.3240,
        )

        Issue.objects.create(
            user=self.user,
            category=self.second_category,
            ward=self.second_ward,
            title="Water Supply Problem",
            description="No water available",
            latitude=27.7000,
            longitude=85.3000,
        )

        response = self.client.get(
            reverse("issue-list"),
            {"search": "Pothole"},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["results"]), 1)
        self.assertEqual(
            response.data["results"][0]["title"],
            "Pothole on Main Road",
        )

    def test_search_issues_by_description(self):
        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Road Problem",
            description="Large pothole near the school",
            latitude=27.7172,
            longitude=85.3240,
        )

        Issue.objects.create(
            user=self.user,
            category=self.second_category,
            ward=self.second_ward,
            title="Water Supply Problem",
            description="No water available",
            latitude=27.7000,
            longitude=85.3000,
        )

        response = self.client.get(
            reverse("issue-list"),
            {"search": "pothole"},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["results"]), 1)
        self.assertEqual(
            response.data["results"][0]["title"],
            "Road Problem",
        )

    def test_search_issues_with_category_filter(self):
        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Pothole on Main Road",
            description="Damaged road surface",
            latitude=27.7172,
            longitude=85.3240,
        )

        Issue.objects.create(
            user=self.user,
            category=self.second_category,
            ward=self.second_ward,
            title="Pothole near Water Supply",
            description="Damaged road surface",
            latitude=27.7000,
            longitude=85.3000,
        )

        response = self.client.get(
            reverse("issue-list"),
            {
                "search": "Pothole",
                "category": self.category.id,
            },
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["results"]), 1)
        self.assertEqual(
            response.data["results"][0]["title"],
            "Pothole on Main Road",
        )

    # Issue status filtering tests

    def test_filter_issues_by_status(self):
        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Submitted Issue",
            description="A newly reported issue",
            latitude=27.7172,
            longitude=85.3240,
            status="Submitted",
        )

        Issue.objects.create(
            user=self.user,
            category=self.second_category,
            ward=self.second_ward,
            title="Resolved Issue",
            description="An issue that has been resolved",
            latitude=27.7000,
            longitude=85.3000,
            status="Resolved",
        )

        response = self.client.get(
            reverse("issue-list"),
            {"status": "Submitted"},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["results"]), 1)
        self.assertEqual(
            response.data["results"][0]["title"],
            "Submitted Issue",
        )

    # Issue sorting tests

    def test_issues_are_sorted_by_newest_first_by_default(self):
        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Older Issue",
            description="An older issue",
            latitude=27.7172,
            longitude=85.3240,
        )

        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Newer Issue",
            description="A newer issue",
            latitude=27.7172,
            longitude=85.3240,
        )

        response = self.client.get(reverse("issue-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data["results"][0]["title"],
            "Newer Issue",
        )

    def test_issues_are_sorted_by_oldest_first(self):
        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Older Issue",
            description="An older issue",
            latitude=27.7172,
            longitude=85.3240,
        )

        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Newer Issue",
            description="A newer issue",
            latitude=27.7172,
            longitude=85.3240,
        )

        response = self.client.get(
            reverse("issue-list"),
            {"sort": "oldest"},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data["results"][0]["title"],
            "Older Issue",
        )

    def test_issues_are_sorted_by_highest_priority_first(self):
        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Low Priority Issue",
            description="A low priority issue",
            latitude=27.7172,
            longitude=85.3240,
            priority="Low",
        )

        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Urgent Priority Issue",
            description="An urgent priority issue",
            latitude=27.7172,
            longitude=85.3240,
            priority="Urgent",
        )

        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="High Priority Issue",
            description="A high priority issue",
            latitude=27.7172,
            longitude=85.3240,
            priority="High",
        )

        response = self.client.get(
            reverse("issue-list"),
            {"sort": "priority"},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data["results"][0]["title"],
            "Urgent Priority Issue",
        )

    def test_issues_are_sorted_by_recently_updated_first(self):
        older_issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Older Updated Issue",
            description="An older updated issue",
            latitude=27.7172,
            longitude=85.3240,
        )

        Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Recently Updated Issue",
            description="A recently updated issue",
            latitude=27.7172,
            longitude=85.3240,
        )

        Issue.objects.filter(pk=older_issue.pk).update(
            updated_at=timezone.now() - timedelta(days=1)
        )

        response = self.client.get(
            reverse("issue-list"),
            {"sort": "recently_updated"},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data["results"][0]["title"],
            "Recently Updated Issue",
        )

    def test_issues_are_sorted_by_most_upvoted_first(self):
        issue_with_more_votes = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Issue with more votes",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        issue_with_fewer_votes = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Issue with fewer votes",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        IssueVote.objects.create(
            issue=issue_with_more_votes,
            user=self.user
        )

        IssueVote.objects.create(
            issue=issue_with_more_votes,
            user=self.staff_user
        )

        IssueVote.objects.create(
            issue=issue_with_fewer_votes,
            user=self.user
        )

        response = self.client.get(
            reverse("issue-list"),
            {"sort": "most_upvoted"}
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )

        self.assertEqual(
            response.data["results"][0]["id"],
            issue_with_more_votes.id
        )

    # Issue pagination tests

    def test_issue_list_returns_maximum_10_issues_per_page(self):
        for i in range(12):
            Issue.objects.create(
                user=self.user,
                category=self.category,
                ward=self.ward,
                title=f"Test Issue {i}",
                description=f"Description for issue {i}",
                latitude=27.7172,
                longitude=85.3240,
            )

        response = self.client.get(reverse("issue-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["results"]), 10)
        self.assertEqual(response.data["count"], 12)

    def test_issue_list_returns_remaining_issues_on_second_page(self):
        for i in range(12):
            Issue.objects.create(
                user=self.user,
                category=self.category,
                ward=self.ward,
                title=f"Test Issue {i}",
                description=f"Description for issue {i}",
                latitude=27.7172,
                longitude=85.3240,
            )

        response = self.client.get(
            reverse("issue-list") + "?page=2"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["results"]), 2)
        self.assertEqual(response.data["count"], 12)

    def test_issue_list_contains_pagination_metadata(self):
        for i in range(12):
            Issue.objects.create(
                user=self.user,
                category=self.category,
                ward=self.ward,
                title=f"Test Issue {i}",
                description=f"Description for issue {i}",
                latitude=27.7172,
                longitude=85.3240,
            )

        response = self.client.get(reverse("issue-list"))

        self.assertIn("count", response.data)
        self.assertIn("next", response.data)
        self.assertIn("previous", response.data)
        self.assertIn("results", response.data)

        self.assertIsNotNone(response.data["next"])
        self.assertIsNone(response.data["previous"])

    # Issue comment tests

    def test_registered_user_can_create_comment(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            reverse("issue-comment-list-create", kwargs={"pk": issue.id}),
            {"content": "This issue needs attention."},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            IssueComment.objects.filter(
                issue=issue,
                user=self.user,
                content="This issue needs attention."
            ).exists()
        )

    def test_guest_cannot_create_comment(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        response = self.client.post(
            reverse("issue-comment-list-create", kwargs={"pk": issue.id}),
            {"content": "Guest comment"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED
        )

    def test_municipality_staff_cannot_create_comment(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        self.client.force_authenticate(user=self.staff_user)

        response = self.client.post(
            reverse("issue-comment-list-create", kwargs={"pk": issue.id}),
            {"content": "Staff comment"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN
        )

    def test_guest_can_view_issue_comments(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        IssueComment.objects.create(
            issue=issue,
            user=self.user,
            content="Public comment",
        )

        response = self.client.get(
            reverse("issue-comment-list-create", kwargs={"pk": issue.id})
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["results"]), 1)

    def test_user_can_edit_own_comment(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        comment = IssueComment.objects.create(
            issue=issue,
            user=self.user,
            content="Original comment",
        )

        self.client.force_authenticate(user=self.user)

        response = self.client.patch(
            reverse("issue-comment-detail", kwargs={"pk": comment.id}),
            {"content": "Updated comment"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        comment.refresh_from_db()
        self.assertEqual(comment.content, "Updated comment")

    def test_user_can_delete_own_comment(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        comment = IssueComment.objects.create(
            issue=issue,
            user=self.user,
            content="Comment to delete",
        )

        self.client.force_authenticate(user=self.user)

        response = self.client.delete(
            reverse("issue-comment-detail", kwargs={"pk": comment.id})
        )

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(
            IssueComment.objects.filter(pk=comment.id).exists()
        )

    def test_user_cannot_edit_another_users_comment(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        comment = IssueComment.objects.create(
            issue=issue,
            user=self.user,
            content="Original comment",
        )

        another_user = User.objects.create_user(
            username="anotheruser",
            email="anotheruser@example.com",
            password="TestPassword123!",
            full_name="Another User",
            role=self.registered_role,
        )

        self.client.force_authenticate(user=another_user)

        response = self.client.patch(
            reverse("issue-comment-detail", kwargs={"pk": comment.id}),
            {"content": "Trying to edit"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

        comment.refresh_from_db()
        self.assertEqual(comment.content, "Original comment")

    def test_user_cannot_delete_another_users_comment(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        comment = IssueComment.objects.create(
            issue=issue,
            user=self.user,
            content="Original comment",
        )

        another_user = User.objects.create_user(
            username="anotheruser",
            email="anotheruser@example.com",
            password="TestPassword123!",
            full_name="Another User",
            role=self.registered_role,
        )

        self.client.force_authenticate(user=another_user)

        response = self.client.delete(
            reverse("issue-comment-detail", kwargs={"pk": comment.id})
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertTrue(
            IssueComment.objects.filter(pk=comment.id).exists()
        )

    # Issue flag tests

    def test_registered_user_can_flag_issue(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            reverse("issue-flag", kwargs={"pk": issue.id}),
            {
                "reason": "Misleading",
                "details": "This issue contains misleading information.",
            },
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED
        )

        self.assertTrue(
            IssueFlag.objects.filter(
                issue=issue,
                user=self.user,
                reason="Misleading",
                details="This issue contains misleading information.",
                status="Pending"
            ).exists()
        )

    def test_user_cannot_flag_same_issue_twice(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        IssueFlag.objects.create(
            issue=issue,
            user=self.user,
            reason="First flag"
        )

        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            reverse("issue-flag", kwargs={"pk": issue.id}),
            {"reason": "Fake"},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

    def test_guest_cannot_flag_issue(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        response = self.client.post(
            reverse("issue-flag", kwargs={"pk": issue.id}),
            {"reason": "Inappropriate"},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED
        )

    def test_municipality_staff_cannot_flag_issue(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        self.client.force_authenticate(user=self.staff_user)

        response = self.client.post(
            reverse("issue-flag", kwargs={"pk": issue.id}),
            {"reason": "Inappropriate"},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN
        )

    def test_cannot_flag_nonexistent_issue(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            reverse("issue-flag", kwargs={"pk": 99999}),
            {"reason": "Inappropriate"},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND
        )

    def test_cannot_flag_issue_without_reason(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            reverse("issue-flag", kwargs={"pk": issue.id}),
            {},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

    def test_user_cannot_set_flag_status(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            reverse("issue-flag", kwargs={"pk": issue.id}),
            {
                "reason": "Inappropriate",
                "status": "Dismissed"
            },
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED
        )

        flag = IssueFlag.objects.get(issue=issue, user=self.user)
        self.assertEqual(flag.status, "Pending")

    # Issue subscription tests

    def test_registered_user_can_subscribe_to_issue(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            reverse("issue-subscribe", kwargs={"pk": issue.id}),
            format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            IssueSubscription.objects.filter(
                issue=issue,
                user=self.user
            ).exists()
        )

    def test_user_cannot_subscribe_to_same_issue_twice(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        IssueSubscription.objects.create(
            issue=issue,
            user=self.user
        )

        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            reverse("issue-subscribe", kwargs={"pk": issue.id}),
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

    def test_guest_cannot_subscribe_to_issue(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        response = self.client.post(
            reverse("issue-subscribe", kwargs={"pk": issue.id}),
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED
        )

    def test_municipality_staff_cannot_subscribe_to_issue(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        self.client.force_authenticate(user=self.staff_user)

        response = self.client.post(
            reverse("issue-subscribe", kwargs={"pk": issue.id}),
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN
        )

    def test_cannot_subscribe_to_nonexistent_issue(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            reverse("issue-subscribe", kwargs={"pk": 99999}),
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND
        )

    def test_registered_user_can_unsubscribe_from_issue(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        IssueSubscription.objects.create(
            issue=issue,
            user=self.user
        )

        self.client.force_authenticate(user=self.user)

        response = self.client.delete(
            reverse("issue-unsubscribe", kwargs={"pk": issue.id})
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_204_NO_CONTENT
        )

        self.assertFalse(
            IssueSubscription.objects.filter(
                issue=issue,
                user=self.user
            ).exists()
        )

    def test_user_cannot_unsubscribe_if_not_subscribed(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        self.client.force_authenticate(user=self.user)

        response = self.client.delete(
            reverse("issue-unsubscribe", kwargs={"pk": issue.id})
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND
        )

    # Issue notification tests

    def test_registered_user_can_view_own_notifications(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        notification = IssueNotification.objects.create(
            issue=issue,
            recipient=self.user,
            message="Your issue status has been updated.",
        )

        self.client.force_authenticate(user=self.user)

        response = self.client.get(
            reverse("issue-notification-list")
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["results"]), 1)
        self.assertEqual(
            response.data["results"][0]["id"],
            notification.id
        )
        self.assertEqual(
            response.data["results"][0]["message"],
            "Your issue status has been updated."
        )

    def test_user_cannot_view_another_users_notifications(self):
        another_user = User.objects.create_user(
            username="anotheruser",
            email="anotheruser@example.com",
            password="TestPassword123!",
            full_name="Another User",
            role=self.registered_role,
        )

        issue = Issue.objects.create(
            user=another_user,
            category=self.category,
            ward=self.ward,
            title="Another User Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        IssueNotification.objects.create(
            issue=issue,
            recipient=another_user,
            message="This notification belongs to another user.",
        )

        self.client.force_authenticate(user=self.user)

        response = self.client.get(
            reverse("issue-notification-list")
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["results"]), 0)

    def test_user_with_no_notifications_receives_empty_list(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.get(
            reverse("issue-notification-list")
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["results"]), 0)

    def test_guest_cannot_view_notifications(self):
        response = self.client.get(
            reverse("issue-notification-list")
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED
        )

    def test_municipality_staff_can_view_own_notifications(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        IssueNotification.objects.create(
            issue=issue,
            recipient=self.staff_user,
            message="Issue assigned to you.",
        )

        self.client.force_authenticate(user=self.staff_user)

        response = self.client.get(
            reverse("issue-notification-list")
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(
            response.data["results"][0]["message"],
            "Issue assigned to you.",
        )

    def test_registered_user_can_mark_own_notification_as_read(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        notification = IssueNotification.objects.create(
            issue=issue,
            recipient=self.user,
            message="Your issue status has been updated.",
        )

        self.client.force_authenticate(user=self.user)

        response = self.client.patch(
            reverse(
                "issue-notification-mark-read",
                kwargs={"pk": notification.id}
            )
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        notification.refresh_from_db()
        self.assertTrue(notification.is_read)

    def test_user_cannot_mark_another_users_notification_as_read(self):
        another_user = User.objects.create_user(
            username="anotheruser",
            email="anotheruser@example.com",
            password="TestPassword123!",
            full_name="Another User",
            role=self.registered_role,
        )

        issue = Issue.objects.create(
            user=another_user,
            category=self.category,
            ward=self.ward,
            title="Another User Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        notification = IssueNotification.objects.create(
            issue=issue,
            recipient=another_user,
            message="Another user's notification.",
        )

        self.client.force_authenticate(user=self.user)

        response = self.client.patch(
            reverse(
                "issue-notification-mark-read",
                kwargs={"pk": notification.id}
            )
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

        notification.refresh_from_db()
        self.assertFalse(notification.is_read)

    def test_guest_cannot_mark_notification_as_read(self):
        response = self.client.patch(
            reverse(
                "issue-notification-mark-read",
                kwargs={"pk": 1}
            )
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED
        )

    def test_municipality_staff_can_mark_own_notification_as_read(self):
        issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Test Issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

        notification = IssueNotification.objects.create(
            issue=issue,
            recipient=self.staff_user,
            message="Issue assigned to you.",
        )

        self.client.force_authenticate(user=self.staff_user)

        response = self.client.patch(
            reverse(
                "issue-notification-mark-read",
                kwargs={"pk": notification.id}
            )
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )

        notification.refresh_from_db()
        self.assertTrue(notification.is_read)

    def test_marking_nonexistent_notification_returns_404(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.patch(
            reverse(
                "issue-notification-mark-read",
                kwargs={"pk": 99999}
            )
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND
        )


class IssueAssignmentTests(APITestCase):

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

        self.district = District.objects.create(
            district_name="Assignment Test District"
        )

        self.municipality = Municipality.objects.create(
            district=self.district,
            municipality_name="Assignment Test Municipality"
        )

        self.ward = Ward.objects.create(
            municipality=self.municipality,
            ward_number=1
        )

        self.second_district = District.objects.create(
            district_name="Other Assignment District"
        )

        self.second_municipality = Municipality.objects.create(
            district=self.second_district,
            municipality_name="Other Assignment Municipality"
        )

        self.second_ward = Ward.objects.create(
            municipality=self.second_municipality,
            ward_number=2
        )

        self.category = Category.objects.create(
            category_name_en="Assignment Test Category",
            category_name_ne="परीक्षण श्रेणी",
            description_en="Assignment testing",
            description_ne="परीक्षण",
            is_active=True
        )

        self.registered_user = User.objects.create_user(
            username="assignmentuser",
            email="assignmentuser@example.com",
            password="TestPassword123!",
            full_name="Assignment User",
            role=self.registered_role
        )

        self.staff_user = User.objects.create_user(
            username="assignmentstaff",
            email="assignmentstaff@example.com",
            password="TestPassword123!",
            full_name="Assignment Staff",
            role=self.staff_role,
            municipality=self.municipality
        )

        self.other_staff = User.objects.create_user(
            username="otherassignmentstaff",
            email="otherassignmentstaff@example.com",
            password="TestPassword123!",
            full_name="Other Assignment Staff",
            role=self.staff_role,
            municipality=self.second_municipality
        )

        self.district_admin = User.objects.create_user(
            username="assignmentadmin",
            email="assignmentadmin@example.com",
            password="TestPassword123!",
            full_name="Assignment Admin",
            role=self.admin_role,
            district=self.district
        )

        self.other_district_admin = User.objects.create_user(
            username="otherassignmentadmin",
            email="otherassignmentadmin@example.com",
            password="TestPassword123!",
            full_name="Other Assignment Admin",
            role=self.admin_role,
            district=self.second_district
        )

        self.superadmin = User.objects.create_user(
            username="assignmentsuperadmin",
            email="assignmentsuperadmin@example.com",
            password="TestPassword123!",
            full_name="Assignment Superadmin",
            role=self.superadmin_role
        )

        self.issue = Issue.objects.create(
            user=self.registered_user,
            category=self.category,
            ward=self.ward,
            title="Issue for Assignment",
            description="Testing issue assignment",
            latitude=27.7172,
            longitude=85.3240
        )

        self.url = reverse(
            "issue-assign",
            kwargs={"pk": self.issue.id}
        )

    def test_district_admin_can_assign_issue_in_own_district(self):
        self.client.force_authenticate(user=self.district_admin)

        response = self.client.patch(
            self.url,
            {"assigned_to": self.staff_user.id},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )

        self.issue.refresh_from_db()

        self.assertEqual(self.issue.assigned_to, self.staff_user)
        self.assertEqual(self.issue.status, "Assigned")

        history = IssueStatusHistory.objects.get(
            issue=self.issue
        )

        self.assertEqual(history.previous_status, "Submitted")
        self.assertEqual(history.new_status, "Assigned")
        self.assertEqual(history.changed_by, self.district_admin)

    def test_district_admin_cannot_assign_issue_outside_own_district(self):
        other_issue = Issue.objects.create(
            user=self.registered_user,
            category=self.category,
            ward=self.second_ward,
            title="Issue in Other District",
            description="Testing district restriction",
            latitude=27.7000,
            longitude=85.3000
        )

        self.client.force_authenticate(user=self.district_admin)

        response = self.client.patch(
            reverse("issue-assign", kwargs={"pk": other_issue.id}),
            {"assigned_to": self.other_staff.id},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN
        )

    def test_superadmin_can_assign_issue(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.patch(
            self.url,
            {"assigned_to": self.staff_user.id},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )

        self.issue.refresh_from_db()

        self.assertEqual(self.issue.assigned_to, self.staff_user)
        self.assertEqual(self.issue.status, "Assigned")

    def test_registered_user_cannot_assign_issue(self):
        self.client.force_authenticate(user=self.registered_user)

        response = self.client.patch(
            self.url,
            {"assigned_to": self.staff_user.id},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN
        )

    def test_municipality_staff_cannot_assign_issue(self):
        self.client.force_authenticate(user=self.staff_user)

        response = self.client.patch(
            self.url,
            {"assigned_to": self.staff_user.id},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN
        )

    def test_issue_cannot_be_assigned_to_staff_from_another_municipality(self):
        self.client.force_authenticate(user=self.district_admin)

        response = self.client.patch(
            self.url,
            {"assigned_to": self.other_staff.id},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

    def test_issue_cannot_be_assigned_to_non_staff_user(self):
        self.client.force_authenticate(user=self.district_admin)

        response = self.client.patch(
            self.url,
            {"assigned_to": self.registered_user.id},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

    def test_assignment_returns_404_for_nonexistent_issue(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.patch(
            reverse("issue-assign", kwargs={"pk": 99999}),
            {"assigned_to": self.staff_user.id},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND
        )


class IssueReopeningAndFeedbackTests(APITestCase):

    def setUp(self):
        from apps.issues.models import IssueReopenRequest, IssueFeedback

        self.IssueReopenRequest = IssueReopenRequest
        self.IssueFeedback = IssueFeedback

        self.registered_role = Role.objects.get(
            role_name="Registered User"
        )
        self.admin_role = Role.objects.get(
            role_name="District Admin"
        )
        self.superadmin_role = Role.objects.get(
            role_name="Superadmin"
        )

        self.district = District.objects.create(
            district_name="Reopening Test District"
        )

        self.municipality = Municipality.objects.create(
            district=self.district,
            municipality_name="Reopening Test Municipality"
        )

        self.ward = Ward.objects.create(
            municipality=self.municipality,
            ward_number=1
        )

        self.other_district = District.objects.create(
            district_name="Other Reopening District"
        )

        self.other_municipality = Municipality.objects.create(
            district=self.other_district,
            municipality_name="Other Reopening Municipality"
        )

        self.other_ward = Ward.objects.create(
            municipality=self.other_municipality,
            ward_number=2
        )

        self.category = Category.objects.create(
            category_name_en="Reopening Test Category",
            category_name_ne="पुनः खोल्ने परीक्षण",
            description_en="Testing reopening and feedback",
            description_ne="पुनः खोल्ने र प्रतिक्रिया परीक्षण",
            is_active=True
        )

        self.reporter = User.objects.create_user(
            username="reopeningreporter",
            email="reopeningreporter@example.com",
            password="TestPassword123!",
            full_name="Reopening Reporter",
            role=self.registered_role
        )

        self.other_user = User.objects.create_user(
            username="otherreopeninguser",
            email="otherreopeninguser@example.com",
            password="TestPassword123!",
            full_name="Other Reopening User",
            role=self.registered_role
        )

        self.district_admin = User.objects.create_user(
            username="reopeningadmin",
            email="reopeningadmin@example.com",
            password="TestPassword123!",
            full_name="Reopening Admin",
            role=self.admin_role,
            district=self.district
        )

        self.other_district_admin = User.objects.create_user(
            username="otherreopeningadmin",
            email="otherreopeningadmin@example.com",
            password="TestPassword123!",
            full_name="Other Reopening Admin",
            role=self.admin_role,
            district=self.other_district
        )

        self.superadmin = User.objects.create_user(
            username="reopeningsuperadmin",
            email="reopeningsuperadmin@example.com",
            password="TestPassword123!",
            full_name="Reopening Superadmin",
            role=self.superadmin_role
        )

        self.issue = Issue.objects.create(
            user=self.reporter,
            category=self.category,
            ward=self.ward,
            title="Issue for Reopening Test",
            description="Testing issue reopening and feedback",
            latitude=27.7172,
            longitude=85.3240,
            status="Resolved"
        )

        self.resolution_history = IssueStatusHistory.objects.create(
            issue=self.issue,
            previous_status="In Progress",
            new_status="Resolved",
            changed_by=self.district_admin,
            remarks="Issue resolved."
        )

        self.reopen_url = reverse(
            "issue-reopen-request",
            kwargs={"pk": self.issue.id}
        )

        self.feedback_url = reverse(
            "issue-feedback",
            kwargs={"pk": self.issue.id}
        )

    def create_reopen_request(self):
        return self.IssueReopenRequest.objects.create(
            issue=self.issue,
            user=self.reporter,
            reason="The issue has occurred again."
        )

    # Reopening request tests

    def test_reporter_can_request_issue_reopening(self):
        self.client.force_authenticate(user=self.reporter)

        response = self.client.post(
            self.reopen_url,
            {"reason": "The issue has occurred again."},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED
        )

        self.assertTrue(
            self.IssueReopenRequest.objects.filter(
                issue=self.issue,
                user=self.reporter,
                status="Pending"
            ).exists()
        )

    def test_another_user_cannot_request_issue_reopening(self):
        self.client.force_authenticate(user=self.other_user)

        response = self.client.post(
            self.reopen_url,
            {"reason": "I want this issue reopened."},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN
        )

    def test_reopening_request_requires_a_reason(self):
        self.client.force_authenticate(user=self.reporter)

        response = self.client.post(
            self.reopen_url,
            {},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

    def test_reopening_request_is_rejected_after_seven_days(self):
        IssueStatusHistory.objects.filter(
            issue=self.issue,
            new_status="Resolved"
        ).update(
            created_at=timezone.now() - timedelta(days=8)
        )

        self.client.force_authenticate(user=self.reporter)

        response = self.client.post(
            self.reopen_url,
            {"reason": "The issue has occurred again."},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

    def test_unresolved_issue_cannot_be_reopened(self):
        self.issue.status = "In Progress"
        self.issue.save()

        self.client.force_authenticate(user=self.reporter)

        response = self.client.post(
            self.reopen_url,
            {"reason": "Please reopen this issue."},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

    def test_duplicate_pending_reopening_request_is_rejected(self):
        self.create_reopen_request()

        self.client.force_authenticate(user=self.reporter)

        response = self.client.post(
            self.reopen_url,
            {"reason": "Another reopening request."},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

    def test_guest_cannot_request_issue_reopening(self):
        response = self.client.post(
            self.reopen_url,
            {"reason": "Please reopen this issue."},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED
        )

    # Reopening request review tests

    def test_district_admin_can_approve_reopening_request(self):
        reopen_request = self.create_reopen_request()

        self.client.force_authenticate(user=self.district_admin)

        response = self.client.patch(
            reverse(
                "issue-reopen-request-review",
                kwargs={"pk": reopen_request.id}
            ),
            {
                "status": "Approved",
                "review_remarks": "Reopening approved."
            },
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )

        self.issue.refresh_from_db()
        reopen_request.refresh_from_db()

        self.assertEqual(self.issue.status, "Under Review")
        self.assertEqual(reopen_request.status, "Approved")
        self.assertEqual(
            reopen_request.reviewed_by,
            self.district_admin
        )

        history = IssueStatusHistory.objects.filter(
            issue=self.issue,
            new_status="Under Review"
        ).first()

        self.assertIsNotNone(history)
        self.assertEqual(history.previous_status, "Resolved")
        self.assertEqual(history.changed_by, self.district_admin)

        notification = IssueNotification.objects.get(
            issue=self.issue,
            recipient=self.reporter
        )

        self.assertEqual(
            notification.message,
            f"Your reopening request for issue #{self.issue.id} has been approved."
        )
        self.assertFalse(notification.is_read)

    def review_reopen_request(self, reopen_request, decision, remarks=""):
        self.client.force_authenticate(user=self.district_admin)

        return self.client.patch(
            reverse(
                "issue-reopen-request-review",
                kwargs={"pk": reopen_request.id}
            ),
            {"status": decision, "review_remarks": remarks},
            format="json"
        )

    def move_resolution_back(self, days):
        IssueStatusHistory.objects.filter(
            pk=self.resolution_history.pk
        ).update(created_at=timezone.now() - timedelta(days=days))

    def test_rejection_is_recorded_in_status_history(self):
        reopen_request = self.create_reopen_request()

        response = self.review_reopen_request(
            reopen_request,
            "Rejected",
            "The issue has already been resolved.",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        entry = IssueStatusHistory.objects.filter(
            issue=self.issue
        ).latest("created_at")

        self.assertEqual(entry.entry_type, "Reopen Rejected")
        self.assertEqual(entry.previous_status, "Resolved")
        self.assertEqual(entry.new_status, "Resolved")
        self.assertEqual(entry.changed_by, self.district_admin)
        self.assertEqual(
            entry.remarks,
            "Reopening request rejected. The issue has already been resolved.",
        )

        self.issue.refresh_from_db()
        self.assertEqual(self.issue.status, "Resolved")

    def test_rejection_without_remarks_has_no_trailing_space(self):
        reopen_request = self.create_reopen_request()

        self.review_reopen_request(reopen_request, "Rejected")

        entry = IssueStatusHistory.objects.filter(
            issue=self.issue
        ).latest("created_at")

        self.assertEqual(entry.remarks, "Reopening request rejected.")

    def test_approval_is_recorded_as_status_change(self):
        reopen_request = self.create_reopen_request()

        self.review_reopen_request(reopen_request, "Approved")

        entry = IssueStatusHistory.objects.filter(
            issue=self.issue
        ).latest("created_at")

        self.assertEqual(entry.entry_type, "Status Change")
        self.assertEqual(entry.new_status, "Under Review")
        self.assertEqual(entry.remarks, "Issue reopened.")

    def test_public_status_history_shows_rejection_without_reviewer(self):
        reopen_request = self.create_reopen_request()
        self.review_reopen_request(reopen_request, "Rejected", "Fixed.")

        self.client.force_authenticate(user=None)
        response = self.client.get(
            reverse("issue-status-history", kwargs={"pk": self.issue.id})
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        entries = response.data
        self.assertEqual(
            [entry["entry_type"] for entry in entries],
            ["Status Change", "Reopen Rejected"],
        )
        self.assertNotIn("changed_by", entries[-1])
        self.assertNotIn("remarks", entries[-1])

    def test_rejection_does_not_restart_reopen_window(self):
        self.move_resolution_back(days=8)
        reopen_request = self.create_reopen_request()
        self.review_reopen_request(reopen_request, "Rejected")

        self.client.force_authenticate(user=self.reporter)
        response = self.client.post(
            self.reopen_url,
            {"reason": "Still broken."},
            format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_issue_can_be_closed_after_window_when_request_was_rejected(self):
        self.move_resolution_back(days=8)
        reopen_request = self.create_reopen_request()
        self.review_reopen_request(reopen_request, "Rejected")

        self.client.force_authenticate(user=self.superadmin)
        response = self.client.patch(
            reverse("issue-admin-status-update", kwargs={"pk": self.issue.id}),
            {"status": "Closed"},
            format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_rejection_does_not_change_resolution_time(self):
        now = timezone.now()
        Issue.objects.filter(pk=self.issue.pk).update(
            created_at=now - timedelta(days=3)
        )
        self.move_resolution_back(days=1)

        reopen_request = self.create_reopen_request()
        self.review_reopen_request(reopen_request, "Rejected")

        stats = build_resolution_stats(Issue.objects.filter(pk=self.issue.pk))

        self.assertEqual(stats["average_resolution_hours"], 48.0)

    def test_district_admin_can_reject_reopening_request(self):
        reopen_request = self.create_reopen_request()

        self.client.force_authenticate(user=self.district_admin)

        response = self.client.patch(
            reverse(
                "issue-reopen-request-review",
                kwargs={"pk": reopen_request.id}
            ),
            {
                "status": "Rejected",
                "review_remarks": "The issue has already been resolved."
            },
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )

        self.issue.refresh_from_db()
        reopen_request.refresh_from_db()

        self.assertEqual(self.issue.status, "Resolved")
        self.assertEqual(reopen_request.status, "Rejected")

        notification = IssueNotification.objects.get(
            issue=self.issue,
            recipient=self.reporter
        )

        self.assertEqual(
            notification.message,
            f"Your reopening request for issue #{self.issue.id} has been rejected."
        )
        self.assertFalse(notification.is_read)

    def test_district_admin_cannot_review_request_outside_own_district(self):
        other_issue = Issue.objects.create(
            user=self.reporter,
            category=self.category,
            ward=self.other_ward,
            title="Issue in Other District",
            description="Testing district restriction",
            latitude=27.7000,
            longitude=85.3000,
            status="Resolved"
        )

        reopen_request = self.IssueReopenRequest.objects.create(
            issue=other_issue,
            user=self.reporter,
            reason="Please reopen this issue."
        )

        self.client.force_authenticate(user=self.district_admin)

        response = self.client.patch(
            reverse(
                "issue-reopen-request-review",
                kwargs={"pk": reopen_request.id}
            ),
            {"status": "Approved"},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN
        )

    def test_superadmin_can_review_reopening_request(self):
        reopen_request = self.create_reopen_request()

        self.client.force_authenticate(user=self.superadmin)

        response = self.client.patch(
            reverse(
                "issue-reopen-request-review",
                kwargs={"pk": reopen_request.id}
            ),
            {"status": "Approved"},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )

    def test_registered_user_cannot_review_reopening_request(self):
        reopen_request = self.create_reopen_request()

        self.client.force_authenticate(user=self.reporter)

        response = self.client.patch(
            reverse(
                "issue-reopen-request-review",
                kwargs={"pk": reopen_request.id}
            ),
            {"status": "Approved"},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN
        )

    def test_invalid_reopening_review_status_is_rejected(self):
        reopen_request = self.create_reopen_request()

        self.client.force_authenticate(user=self.district_admin)

        response = self.client.patch(
            reverse(
                "issue-reopen-request-review",
                kwargs={"pk": reopen_request.id}
            ),
            {"status": "Pending"},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

    def test_already_reviewed_request_cannot_be_reviewed_again(self):
        reopen_request = self.create_reopen_request()
        reopen_request.status = "Rejected"
        reopen_request.save()

        self.client.force_authenticate(user=self.district_admin)

        response = self.client.patch(
            reverse(
                "issue-reopen-request-review",
                kwargs={"pk": reopen_request.id}
            ),
            {"status": "Approved"},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

    # Issue feedback tests

    def test_reporter_can_submit_feedback(self):
        self.client.force_authenticate(user=self.reporter)

        response = self.client.post(
            self.feedback_url,
            {
                "rating": 5,
                "comment": "The issue was resolved successfully."
            },
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED
        )

        self.assertTrue(
            self.IssueFeedback.objects.filter(
                issue=self.issue,
                user=self.reporter,
                rating=5
            ).exists()
        )

    def test_feedback_can_be_submitted_without_rating_or_comment(self):
        self.client.force_authenticate(user=self.reporter)

        response = self.client.post(
            self.feedback_url,
            {},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED
        )

    def test_feedback_rating_cannot_exceed_five(self):
        self.client.force_authenticate(user=self.reporter)

        response = self.client.post(
            self.feedback_url,
            {
                "rating": 6,
                "comment": "Testing invalid rating."
            },
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

    def test_feedback_rating_cannot_be_less_than_one(self):
        self.client.force_authenticate(user=self.reporter)

        response = self.client.post(
            self.feedback_url,
            {
                "rating": 0,
                "comment": "Testing invalid rating."
            },
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

    def test_another_user_cannot_submit_feedback(self):
        self.client.force_authenticate(user=self.other_user)

        response = self.client.post(
            self.feedback_url,
            {
                "rating": 4,
                "comment": "Testing feedback permission."
            },
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

    def test_feedback_cannot_be_submitted_for_unresolved_issue(self):
        self.issue.status = "In Progress"
        self.issue.save()

        self.client.force_authenticate(user=self.reporter)

        response = self.client.post(
            self.feedback_url,
            {
                "rating": 4,
                "comment": "Testing unresolved issue."
            },
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

    def test_reporter_cannot_submit_feedback_twice(self):
        self.IssueFeedback.objects.create(
            issue=self.issue,
            user=self.reporter,
            rating=4,
            comment="First feedback."
        )

        self.client.force_authenticate(user=self.reporter)

        response = self.client.post(
            self.feedback_url,
            {
                "rating": 5,
                "comment": "Second feedback."
            },
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

    def test_guest_cannot_submit_feedback(self):
        response = self.client.post(
            self.feedback_url,
            {
                "rating": 5,
                "comment": "Guest feedback."
            },
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED
        )


class IssueDashboardTests(APITestCase):

    def setUp(self):
        from apps.issues.models import IssueFeedback

        self.IssueFeedback = IssueFeedback

        self.registered_role, _ = Role.objects.get_or_create(
            role_name="Registered User"
        )
        self.admin_role, _ = Role.objects.get_or_create(
            role_name="District Admin"
        )
        self.superadmin_role, _ = Role.objects.get_or_create(
            role_name="Superadmin"
        )
        self.staff_role, _ = Role.objects.get_or_create(
            role_name="Municipality Staff"
        )

        self.district_a = District.objects.create(
            district_name="Dashboard District A"
        )
        self.district_b = District.objects.create(
            district_name="Dashboard District B"
        )

        self.municipality_a = Municipality.objects.create(
            district=self.district_a,
            municipality_name="Dashboard Municipality A"
        )
        self.municipality_b = Municipality.objects.create(
            district=self.district_b,
            municipality_name="Dashboard Municipality B"
        )

        self.ward_a = Ward.objects.create(
            municipality=self.municipality_a,
            ward_number=1
        )
        self.ward_b = Ward.objects.create(
            municipality=self.municipality_b,
            ward_number=1
        )

        self.category = Category.objects.create(
            category_name_en="Dashboard Test Category",
            category_name_ne="ड्यासबोर्ड परीक्षण",
            description_en="Dashboard testing",
            description_ne="ड्यासबोर्ड परीक्षण",
            is_active=True
        )

        self.reporter = User.objects.create_user(
            username="dashboardreporter",
            email="dashboardreporter@example.com",
            password="TestPassword123!",
            full_name="Dashboard Reporter",
            role=self.registered_role
        )

        self.district_admin = User.objects.create_user(
            username="dashboardadmin",
            email="dashboardadmin@example.com",
            password="TestPassword123!",
            full_name="Dashboard Admin",
            role=self.admin_role,
            district=self.district_a
        )

        self.superadmin = User.objects.create_user(
            username="dashboardsuperadmin",
            email="dashboardsuperadmin@example.com",
            password="TestPassword123!",
            full_name="Dashboard Superadmin",
            role=self.superadmin_role
        )

        self.municipality_staff = User.objects.create_user(
            username="dashboardstaff",
            email="dashboardstaff@example.com",
            password="TestPassword123!",
            full_name="Dashboard Staff",
            role=self.staff_role,
            municipality=self.municipality_a
        )

        self.issue_a1 = self.create_issue(
            "Dashboard Issue A1",
            self.ward_a,
            "Submitted",
            "Urgent"
        )

        self.issue_a2 = self.create_issue(
            "Dashboard Issue A2",
            self.ward_a,
            "Resolved",
            "Low"
        )

        self.issue_b1 = self.create_issue(
            "Dashboard Issue B1",
            self.ward_b,
            "In Progress",
            "High"
        )

        self.dashboard_url = reverse("issue-dashboard")

    def create_issue(self, title, ward, issue_status, priority):
        return Issue.objects.create(
            user=self.reporter,
            category=self.category,
            ward=ward,
            title=title,
            description="Testing dashboard analytics.",
            latitude=27.7172,
            longitude=85.3240,
            status=issue_status,
            priority=priority
        )

    def test_superadmin_can_view_all_dashboard_statistics(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.get(self.dashboard_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["total_issues"], 3)

    def test_district_admin_only_sees_own_district(self):
        self.client.force_authenticate(user=self.district_admin)

        response = self.client.get(self.dashboard_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["total_issues"], 2)

    def test_municipality_staff_only_sees_own_municipality(self):
        self.client.force_authenticate(user=self.municipality_staff)

        response = self.client.get(self.dashboard_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["total_issues"], 2)

    def test_municipality_staff_cannot_see_other_municipality_in_same_district(self):
        municipality_c = Municipality.objects.create(
            district=self.district_a,
            municipality_name="Dashboard Municipality C"
        )

        ward_c = Ward.objects.create(
            municipality=municipality_c,
            ward_number=1
        )

        self.create_issue(
            "Dashboard Issue C1",
            ward_c,
            "Submitted",
            "Medium"
        )

        # Municipality Staff should only see Municipality A.
        self.client.force_authenticate(user=self.municipality_staff)

        staff_response = self.client.get(self.dashboard_url)

        self.assertEqual(
            staff_response.status_code,
            status.HTTP_200_OK
        )
        self.assertEqual(staff_response.data["total_issues"], 2)

        # District Admin should see both municipalities in District A.
        self.client.force_authenticate(user=self.district_admin)

        admin_response = self.client.get(self.dashboard_url)

        self.assertEqual(
            admin_response.status_code,
            status.HTTP_200_OK
        )
        self.assertEqual(admin_response.data["total_issues"], 3)

    def test_dashboard_location_statistics_respect_geographic_scope(self):
        municipality_c = Municipality.objects.create(
            district=self.district_a,
            municipality_name="Dashboard Municipality C"
        )

        ward_c = Ward.objects.create(
            municipality=municipality_c,
            ward_number=1
        )

        self.create_issue(
            "Dashboard Issue C1",
            ward_c,
            "Submitted",
            "Medium"
        )

        self.client.force_authenticate(user=self.municipality_staff)

        response = self.client.get(self.dashboard_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.assertEqual(len(response.data["district_counts"]), 1)
        self.assertEqual(len(response.data["municipality_counts"]), 1)
        self.assertEqual(len(response.data["ward_counts"]), 1)

        self.assertEqual(
            response.data["municipality_counts"][0]
            ["ward__municipality__municipality_name"],
            "Dashboard Municipality A"
        )

    def test_registered_user_cannot_access_dashboard(self):
        self.client.force_authenticate(user=self.reporter)

        response = self.client.get(self.dashboard_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN
        )

    def test_guest_cannot_access_dashboard(self):
        response = self.client.get(self.dashboard_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED
        )

    def test_dashboard_returns_status_and_priority_counts(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.get(self.dashboard_url)

        self.assertEqual(response.data["total_issues"], 3)

        self.assertEqual(
            response.data["status_counts"]["Submitted"], 1
        )
        self.assertEqual(
            response.data["status_counts"]["Resolved"], 1
        )
        self.assertEqual(
            response.data["status_counts"]["In Progress"], 1
        )

        self.assertEqual(
            response.data["priority_counts"]["Urgent"], 1
        )
        self.assertEqual(
            response.data["priority_counts"]["High"], 1
        )
        self.assertEqual(
            response.data["priority_counts"]["Low"], 1
        )

    def test_dashboard_returns_category_and_location_statistics(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.get(self.dashboard_url)

        self.assertEqual(len(response.data["category_counts"]), 1)
        self.assertEqual(len(response.data["district_counts"]), 2)
        self.assertEqual(len(response.data["municipality_counts"]), 2)
        self.assertEqual(len(response.data["ward_counts"]), 2)

    def test_dashboard_returns_feedback_statistics(self):
        self.IssueFeedback.objects.create(
            issue=self.issue_a2,
            user=self.reporter,
            rating=4,
            comment="Good resolution."
        )

        self.client.force_authenticate(user=self.superadmin)

        response = self.client.get(self.dashboard_url)

        self.assertEqual(
            response.data["feedback"]["total_feedback"], 1
        )
        self.assertEqual(
            response.data["feedback"]["rated_feedback"], 1
        )
        self.assertEqual(
            response.data["feedback"]["average_rating"], 4.0
        )

    def test_dashboard_feedback_statistics_respect_geographic_scope(self):
        self.IssueFeedback.objects.create(
            issue=self.issue_a2,
            user=self.reporter,
            rating=4,
            comment="District A feedback."
        )

        self.IssueFeedback.objects.create(
            issue=self.issue_b1,
            user=self.reporter,
            rating=2,
            comment="District B feedback."
        )

        # Municipality Staff should only see feedback for Municipality A.
        self.client.force_authenticate(user=self.municipality_staff)

        staff_response = self.client.get(self.dashboard_url)

        self.assertEqual(staff_response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            staff_response.data["feedback"]["total_feedback"], 1
        )

        # District Admin should only see feedback for District A.
        self.client.force_authenticate(user=self.district_admin)

        admin_response = self.client.get(self.dashboard_url)

        self.assertEqual(admin_response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            admin_response.data["feedback"]["total_feedback"], 1
        )

        # Superadmin should see feedback from both districts.
        self.client.force_authenticate(user=self.superadmin)

        superadmin_response = self.client.get(self.dashboard_url)

        self.assertEqual(
            superadmin_response.data["feedback"]["total_feedback"], 2
        )

    def test_admin_without_district_cannot_access_dashboard(self):
        unassigned_admin = User.objects.create_user(
            username="unassigneddashboardadmin",
            email="unassigneddashboardadmin@example.com",
            password="TestPassword123!",
            full_name="Unassigned Dashboard Admin",
            role=self.admin_role
        )

        self.client.force_authenticate(user=unassigned_admin)

        response = self.client.get(self.dashboard_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN
        )
        self.assertEqual(
            response.data["detail"],
            "No district assigned to this account."
        )

    def test_staff_without_municipality_cannot_access_dashboard(self):
        unassigned_staff = User.objects.create_user(
            username="unassigneddashboardstaff",
            email="unassigneddashboardstaff@example.com",
            password="TestPassword123!",
            full_name="Unassigned Dashboard Staff",
            role=self.staff_role
        )

        self.client.force_authenticate(user=unassigned_staff)

        response = self.client.get(self.dashboard_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN
        )
        self.assertEqual(
            response.data["detail"],
            "No municipality assigned to this account."
        )

    def test_weekly_filter_returns_current_week_issues(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.get(
            self.dashboard_url,
            {"period": "week"}
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["total_issues"], 3)

    def test_monthly_filter_returns_current_month_issues(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.get(
            self.dashboard_url,
            {"period": "month"}
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["total_issues"], 3)

    def test_custom_date_filter_returns_matching_issues(self):
        from django.utils import timezone
        from datetime import timedelta

        Issue.objects.filter(pk=self.issue_b1.pk).update(
            created_at=timezone.now() - timedelta(days=10)
        )

        today = timezone.localdate()

        self.client.force_authenticate(user=self.superadmin)

        response = self.client.get(
            self.dashboard_url,
            {
                "period": "custom",
                "start_date": today.isoformat(),
                "end_date": today.isoformat()
            }
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["total_issues"], 2)

    def test_invalid_date_period_is_rejected(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.get(
            self.dashboard_url,
            {"period": "invalid"}
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

    def test_custom_filter_requires_both_dates(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.get(
            self.dashboard_url,
            {
                "period": "custom",
                "start_date": "2026-12-01"
            }
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

    def test_custom_filter_rejects_invalid_date_format(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.get(
            self.dashboard_url,
            {
                "period": "custom",
                "start_date": "01-12-2026",
                "end_date": "2026-12-15"
            }
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

    def test_custom_filter_rejects_start_date_after_end_date(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.get(
            self.dashboard_url,
            {
                "period": "custom",
                "start_date": "2026-12-20",
                "end_date": "2026-12-01"
            }
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )


class IssueEditDeleteTests(APITestCase):

    def setUp(self):
        self.registered_role = Role.objects.get(
            role_name="Registered User"
        )

        self.staff_role = Role.objects.get(
            role_name="Municipality Staff"
        )

        self.user = User.objects.create_user(
            username="editdeleteuser",
            email="editdeleteuser@example.com",
            password="TestPassword123!",
            full_name="Edit Delete User",
            role=self.registered_role,
        )

        self.other_user = User.objects.create_user(
            username="otheruser",
            email="otheruser@example.com",
            password="TestPassword123!",
            full_name="Other User",
            role=self.registered_role,
        )

        self.staff_user = User.objects.create_user(
            username="editdeletestaff",
            email="editdeletestaff@example.com",
            password="TestPassword123!",
            full_name="Edit Delete Staff",
            role=self.staff_role,
        )

        self.category = Category.objects.create(
            category_name_en="Road Damage",
            category_name_ne="Road Damage",
            description_en="Damaged roads",
            description_ne="Damaged roads",
            is_active=True,
        )

        self.district = District.objects.create(
            district_name="Edit Delete District"
        )

        self.municipality = Municipality.objects.create(
            district=self.district,
            municipality_name="Edit Delete Municipality",
        )

        self.ward = Ward.objects.create(
            municipality=self.municipality,
            ward_number=1,
        )

        self.issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Original Issue Title",
            description="Original issue description",
            latitude=27.717200,
            longitude=85.324000,
        )

        self.url = reverse(
            "issue-edit-delete",
            kwargs={"pk": self.issue.id}
        )

    def test_user_can_edit_own_submitted_issue(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.patch(
            self.url,
            {"title": "Updated Issue Title"},
            format="json"
        )

        self.issue.refresh_from_db()

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self.issue.title, "Updated Issue Title")

    def test_user_can_edit_own_under_review_issue(self):
        self.issue.status = "Under Review"
        self.issue.save()

        self.client.force_authenticate(user=self.user)

        response = self.client.patch(
            self.url,
            {"description": "Updated description"},
            format="json"
        )

        self.issue.refresh_from_db()

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            self.issue.description,
            "Updated description"
        )

    def test_user_cannot_edit_another_users_issue(self):
        self.client.force_authenticate(user=self.other_user)

        response = self.client.patch(
            self.url,
            {"title": "Unauthorized Update"},
            format="json"
        )

        self.issue.refresh_from_db()

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(
            self.issue.title,
            "Original Issue Title"
        )

    def test_user_cannot_edit_issue_after_assignment(self):
        self.issue.status = "Assigned"
        self.issue.save()

        self.client.force_authenticate(user=self.user)

        response = self.client.patch(
            self.url,
            {"title": "Unauthorized Update"},
            format="json"
        )

        self.issue.refresh_from_db()

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(
            self.issue.title,
            "Original Issue Title"
        )

    def test_user_can_delete_own_submitted_issue(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.delete(self.url)

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(
            Issue.objects.filter(pk=self.issue.id).exists()
        )

    def test_user_can_delete_own_under_review_issue(self):
        self.issue.status = "Under Review"
        self.issue.save()

        self.client.force_authenticate(user=self.user)

        response = self.client.delete(self.url)

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(
            Issue.objects.filter(pk=self.issue.id).exists()
        )

    def test_user_cannot_delete_another_users_issue(self):
        self.client.force_authenticate(user=self.other_user)

        response = self.client.delete(self.url)

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertTrue(
            Issue.objects.filter(pk=self.issue.id).exists()
        )

    def test_user_cannot_delete_issue_after_assignment(self):
        self.issue.status = "Assigned"
        self.issue.save()

        self.client.force_authenticate(user=self.user)

        response = self.client.delete(self.url)

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(
            Issue.objects.filter(pk=self.issue.id).exists()
        )

    def test_guest_cannot_edit_issue(self):
        response = self.client.patch(
            self.url,
            {"title": "Guest Update"},
            format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_municipality_staff_cannot_edit_issue(self):
        self.client.force_authenticate(user=self.staff_user)

        response = self.client.patch(
            self.url,
            {"title": "Staff Update"},
            format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


class IssueImageUploadTests(APITestCase):

    def setUp(self):
        self.registered_role = Role.objects.get(
            role_name="Registered User"
        )

        self.user = User.objects.create_user(
            username="imageuser",
            email="imageuser@example.com",
            password="TestPassword123!",
            full_name="Image Test User",
            role=self.registered_role,
        )

        self.other_user = User.objects.create_user(
            username="otherimageuser",
            email="otherimageuser@example.com",
            password="TestPassword123!",
            full_name="Other Image User",
            role=self.registered_role,
        )

        self.category = Category.objects.create(
            category_name_en="Image Test Category",
            category_name_ne="Image Test Category",
            description_en="Image test",
            description_ne="Image test",
            is_active=True,
        )

        self.district = District.objects.create(
            district_name="Image Test District"
        )

        self.municipality = Municipality.objects.create(
            district=self.district,
            municipality_name="Image Test Municipality",
        )

        self.ward = Ward.objects.create(
            municipality=self.municipality,
            ward_number=1,
        )

        self.issue = Issue.objects.create(
            user=self.user,
            category=self.category,
            ward=self.ward,
            title="Image Test Issue",
            description="Testing issue image uploads.",
            latitude=27.717200,
            longitude=85.324000,
        )

        self.url = reverse(
            "issue-image-list-create",
            kwargs={"pk": self.issue.id}
        )

    def get_test_image(self):
        image_buffer = BytesIO()

        image = Image.new(
            "RGB",
            (100, 100),
            color="red"
        )

        image.save(image_buffer, format="PNG")

        return SimpleUploadedFile(
            "test.png",
            image_buffer.getvalue(),
            content_type="image/png"
        )

    def test_reporter_can_upload_image(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            self.url,
            {
                "image": self.get_test_image(),
                "image_type": "Reporter",
            },
            format="multipart"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED
        )

        self.assertEqual(
            IssueImage.objects.filter(
                issue=self.issue,
                image_type="Reporter"
            ).count(),
            1
        )

    def test_another_user_cannot_upload_reporter_image(self):
        self.client.force_authenticate(user=self.other_user)

        response = self.client.post(
            self.url,
            {
                "image": self.get_test_image(),
                "image_type": "Reporter",
            },
            format="multipart"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN
        )

        self.assertEqual(
            IssueImage.objects.filter(issue=self.issue).count(),
            0
        )

    def test_guest_cannot_upload_image(self):
        response = self.client.post(
            self.url,
            {
                "image": self.get_test_image(),
                "image_type": "Reporter",
            },
            format="multipart"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED
        )

    def test_reporter_cannot_upload_after_assignment(self):
        self.issue.status = "Assigned"
        self.issue.save()

        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            self.url,
            {
                "image": self.get_test_image(),
                "image_type": "Reporter",
            },
            format="multipart"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN
        )

    def test_reporter_cannot_upload_more_than_three_images(self):
        self.client.force_authenticate(user=self.user)

        for _ in range(3):
            response = self.client.post(
                self.url,
                {
                    "image": self.get_test_image(),
                    "image_type": "Reporter",
                },
                format="multipart"
            )

            self.assertEqual(
                response.status_code,
                status.HTTP_201_CREATED
            )

        response = self.client.post(
            self.url,
            {
                "image": self.get_test_image(),
                "image_type": "Reporter",
            },
            format="multipart"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

        self.assertEqual(
            IssueImage.objects.filter(
                issue=self.issue,
                image_type="Reporter"
            ).count(),
            3
        )

    def test_guest_can_view_issue_image_list(self):
        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )

    def test_reporter_can_delete_own_image(self):
        self.client.force_authenticate(user=self.user)

        image = IssueImage.objects.create(
            issue=self.issue,
            uploaded_by=self.user,
            image_data=self.get_test_image().read(),
            file_name="test.png",
            content_type="image/png",
            image_type="Reporter"
        )

        url = reverse(
            "issue-image-delete",
            kwargs={"pk": image.id}
        )

        response = self.client.delete(url)

        self.assertEqual(
            response.status_code,
            status.HTTP_204_NO_CONTENT
        )

        self.assertFalse(
            IssueImage.objects.filter(pk=image.id).exists()
        )

    def test_another_user_cannot_delete_reporter_image(self):
        image = IssueImage.objects.create(
            issue=self.issue,
            uploaded_by=self.user,
            image_data=self.get_test_image().read(),
            file_name="test.png",
            content_type="image/png",
            image_type="Reporter"
        )

        self.client.force_authenticate(user=self.other_user)

        url = reverse(
            "issue-image-delete",
            kwargs={"pk": image.id}
        )

        response = self.client.delete(url)

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND
        )

        self.assertTrue(
            IssueImage.objects.filter(pk=image.id).exists()
        )

    def test_reporter_cannot_delete_image_after_assignment(self):
        image = IssueImage.objects.create(
            issue=self.issue,
            uploaded_by=self.user,
            image_data=self.get_test_image().read(),
            file_name="test.png",
            content_type="image/png",
            image_type="Reporter"
        )

        self.issue.status = "Assigned"
        self.issue.save()

        self.client.force_authenticate(user=self.user)

        url = reverse(
            "issue-image-delete",
            kwargs={"pk": image.id}
        )

        response = self.client.delete(url)

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND
        )

    def test_guest_can_retrieve_image(self):
        image = IssueImage.objects.create(
            issue=self.issue,
            uploaded_by=self.user,
            image_data=self.get_test_image().read(),
            file_name="test.png",
            content_type="image/png",
            image_type="Reporter"
        )

        url = reverse(
            "issue-image-detail",
            kwargs={"pk": image.id}
        )

        response = self.client.get(url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )

        self.assertEqual(
            response["Content-Type"],
            "image/png"
        )

    def get_test_image_in_format(self, image_format, file_name, content_type):
        image_buffer = BytesIO()

        image = Image.new(
            "RGB",
            (100, 100),
            color="blue"
        )

        image.save(image_buffer, format=image_format)

        return SimpleUploadedFile(
            file_name,
            image_buffer.getvalue(),
            content_type=content_type
        )

    def test_jpeg_and_webp_images_are_accepted(self):
        self.client.force_authenticate(user=self.user)

        for image_format, file_name, content_type in [
            ("JPEG", "test.jpg", "image/jpeg"),
            ("WEBP", "test.webp", "image/webp"),
        ]:
            response = self.client.post(
                self.url,
                {
                    "image": self.get_test_image_in_format(
                        image_format,
                        file_name,
                        content_type
                    ),
                    "image_type": "Reporter",
                },
                format="multipart"
            )

            self.assertEqual(
                response.status_code,
                status.HTTP_201_CREATED
            )
            self.assertEqual(response.data["content_type"], content_type)

    def test_unsupported_image_format_is_rejected(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            self.url,
            {
                "image": self.get_test_image_in_format(
                    "GIF",
                    "test.gif",
                    "image/gif"
                ),
                "image_type": "Reporter",
            },
            format="multipart"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )
        self.assertEqual(IssueImage.objects.count(), 0)

    def test_image_content_type_is_detected_from_file(self):
        self.client.force_authenticate(user=self.user)

        image_buffer = BytesIO()
        Image.new("RGB", (100, 100), color="red").save(
            image_buffer,
            format="PNG"
        )

        mislabelled_image = SimpleUploadedFile(
            "test.png",
            image_buffer.getvalue(),
            content_type="text/html"
        )

        response = self.client.post(
            self.url,
            {
                "image": mislabelled_image,
                "image_type": "Reporter",
            },
            format="multipart"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED
        )

        image = IssueImage.objects.get(issue=self.issue)
        self.assertEqual(image.content_type, "image/png")

    def test_stored_image_with_unsupported_type_is_served_as_download(self):
        image = IssueImage.objects.create(
            issue=self.issue,
            uploaded_by=self.user,
            image_data=b"<html>not an image</html>",
            file_name="legacy.html",
            content_type="text/html",
            image_type="Reporter"
        )

        response = self.client.get(
            reverse(
                "issue-image-detail",
                kwargs={"pk": image.id}
            )
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )
        self.assertEqual(
            response["Content-Type"],
            "application/octet-stream"
        )
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")

    def test_image_larger_than_five_mb_is_rejected(self):
        image_buffer = BytesIO()

        image = Image.effect_noise(
            (3000, 3000),
            100
        ).convert("RGB")

        image.save(image_buffer, format="PNG")
        image_data = image_buffer.getvalue()

        self.assertGreater(
            len(image_data),
            5 * 1024 * 1024
        )

        large_image = SimpleUploadedFile(
            "large_test.png",
            image_data,
            content_type="image/png"
        )

        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            self.url,
            {
                "image": large_image,
                "image_type": "Reporter",
            },
            format="multipart"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

        self.assertEqual(
            IssueImage.objects.filter(
                issue=self.issue
            ).count(),
            0
        )

    def create_progress_user(
        self,
        role_name,
        username,
        municipality=None,
        district=None
    ):
        role = Role.objects.get(role_name=role_name)

        return User.objects.create_user(
            username=username,
            email=f"{username}@example.com",
            password="TestPassword123!",
            full_name=username,
            role=role,
            municipality=municipality,
            district=district
        )

    def test_assigned_staff_can_upload_progress_image(self):
        staff = self.create_progress_user(
            "Municipality Staff",
            "progressstaff",
            municipality=self.municipality
        )

        self.issue.assigned_to = staff
        self.issue.save()

        self.client.force_authenticate(user=staff)

        response = self.client.post(
            self.url,
            {
                "image": self.get_test_image(),
                "image_type": "Progress",
            },
            format="multipart"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED
        )

        self.assertEqual(
            IssueImage.objects.filter(
                issue=self.issue,
                image_type="Progress"
            ).count(),
            1
        )

    def test_unassigned_staff_cannot_upload_progress_image(self):
        staff = self.create_progress_user(
            "Municipality Staff",
            "unassignedprogressstaff",
            municipality=self.municipality
        )

        self.client.force_authenticate(user=staff)

        response = self.client.post(
            self.url,
            {
                "image": self.get_test_image(),
                "image_type": "Progress",
            },
            format="multipart"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN
        )

    def test_district_admin_can_upload_progress_image_in_own_district(self):
        admin = self.create_progress_user(
            "District Admin",
            "progressdistrictadmin",
            district=self.district
        )

        self.client.force_authenticate(user=admin)

        response = self.client.post(
            self.url,
            {
                "image": self.get_test_image(),
                "image_type": "Progress",
            },
            format="multipart"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED
        )

    def test_district_admin_cannot_upload_progress_image_outside_district(self):
        other_district = District.objects.create(
            district_name="Other Image District"
        )

        admin = self.create_progress_user(
            "District Admin",
            "otherprogressadmin",
            district=other_district
        )

        self.client.force_authenticate(user=admin)

        response = self.client.post(
            self.url,
            {
                "image": self.get_test_image(),
                "image_type": "Progress",
            },
            format="multipart"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN
        )

    def test_superadmin_can_upload_progress_image(self):
        superadmin = self.create_progress_user(
            "Superadmin",
            "progresssuperadmin"
        )

        self.client.force_authenticate(user=superadmin)

        response = self.client.post(
            self.url,
            {
                "image": self.get_test_image(),
                "image_type": "Progress",
            },
            format="multipart"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED
        )

    def test_progress_images_are_limited_to_three(self):
        staff = self.create_progress_user(
            "Municipality Staff",
            "progresslimitstaff",
            municipality=self.municipality
        )

        self.issue.assigned_to = staff
        self.issue.save()

        image_data = self.get_test_image().read()

        for number in range(3):
            IssueImage.objects.create(
                issue=self.issue,
                uploaded_by=staff,
                image_data=image_data,
                file_name=f"progress{number}.png",
                content_type="image/png",
                image_type="Progress"
            )

        self.client.force_authenticate(user=staff)

        response = self.client.post(
            self.url,
            {
                "image": self.get_test_image(),
                "image_type": "Progress",
            },
            format="multipart"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

        self.assertEqual(
            IssueImage.objects.filter(
                issue=self.issue,
                image_type="Progress"
            ).count(),
            3
        )


class IssueDuplicateCheckTests(APITestCase):

    def setUp(self):
        self.registered_role = Role.objects.get(
            role_name="Registered User"
        )

        self.user = User.objects.create_user(
            username="duplicatecheckuser",
            email="duplicatecheck@example.com",
            password="TestPassword123!",
            full_name="Duplicate Check User",
            role=self.registered_role,
        )

        self.category = Category.objects.create(
            category_name_en="Duplicate Test Road",
            category_name_ne="सडक परीक्षण",
            description_en="Road damage",
            description_ne="सडक क्षति",
            is_active=True,
        )

        self.second_category = Category.objects.create(
            category_name_en="Duplicate Test Water",
            category_name_ne="पानी परीक्षण",
            description_en="Water problems",
            description_ne="पानीको समस्या",
            is_active=True,
        )

        self.district = District.objects.create(
            district_name="Duplicate Test District"
        )

        self.municipality = Municipality.objects.create(
            district=self.district,
            municipality_name="Duplicate Test Municipality",
        )

        self.ward = Ward.objects.create(
            municipality=self.municipality,
            ward_number=1,
        )

        self.check_url = reverse("issue-duplicate-check")
        self.create_url = reverse("issue-create")

        self.issue_data = {
            "category": self.category.id,
            "ward": self.ward.id,
            "title": "Pothole near Main Road",
            "description": "A large pothole needs repair.",
            "latitude": 27.7172,
            "longitude": 85.3240,
        }

        self.client.force_authenticate(user=self.user)

    def create_existing_issue(
        self,
        category=None,
        latitude=27.7172,
        longitude=85.3240,
    ):
        return Issue.objects.create(
            user=self.user,
            category=category or self.category,
            ward=self.ward,
            title="Existing road damage",
            description="Previously reported road damage.",
            latitude=latitude,
            longitude=longitude,
        )

    def test_finds_issue_within_100_metres(self):
        self.create_existing_issue(
            latitude=27.7177,
            longitude=85.3240,
        )

        response = self.client.post(
            self.check_url,
            {
                "category": self.category.id,
                "latitude": 27.7172,
                "longitude": 85.3240,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(len(response.data["possible_duplicates"]), 1)
        self.assertLessEqual(
            response.data["possible_duplicates"][0]["distance_meters"],
            100,
        )

        public_issue = response.data["possible_duplicates"][0]["issue"]

        self.assertEqual(public_issue["latitude"], 27.72)
        self.assertEqual(public_issue["longitude"], 85.32)

    def test_does_not_find_issue_outside_100_metres(self):
        self.create_existing_issue(
            latitude=27.7200,
            longitude=85.3240,
        )

        response = self.client.post(
            self.check_url,
            {
                "category": self.category.id,
                "latitude": 27.7172,
                "longitude": 85.3240,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 0)
        self.assertEqual(len(response.data["possible_duplicates"]), 0)

    def test_does_not_find_issue_from_different_category(self):
        self.create_existing_issue(
            category=self.second_category,
        )

        response = self.client.post(
            self.check_url,
            {
                "category": self.category.id,
                "latitude": 27.7172,
                "longitude": 85.3240,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 0)

    def test_invalid_coordinates_are_rejected(self):
        response = self.client.post(
            self.check_url,
            {
                "category": self.category.id,
                "latitude": 100,
                "longitude": 85.3240,
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_issue_can_still_be_created_when_duplicate_exists(self):
        self.create_existing_issue()

        response = self.client.post(
            self.create_url,
            self.issue_data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
        )
        self.assertEqual(Issue.objects.count(), 2)


class MyIssuesTests(APITestCase):

    def setUp(self):
        self.registered_role = Role.objects.get(
            role_name="Registered User"
        )

        self.user = User.objects.create_user(
            username="myissuesuser",
            email="myissuesuser@example.com",
            password="TestPassword123!",
            full_name="My Issues User",
            role=self.registered_role,
        )

        self.other_user = User.objects.create_user(
            username="otherreporter",
            email="otherreporter@example.com",
            password="TestPassword123!",
            full_name="Other Reporter",
            role=self.registered_role,
        )

        self.staff_user = User.objects.create_user(
            username="myissuesstaff",
            email="myissuesstaff@example.com",
            password="TestPassword123!",
            full_name="Staff User",
            role=Role.objects.get(role_name="Municipality Staff"),
        )

        self.category = Category.objects.create(
            category_name_en="Road Damage",
            category_name_ne="सडक क्षति",
            description_en="Damaged roads",
            description_ne="क्षतिग्रस्त सडक",
            is_active=True,
        )

        self.district = District.objects.create(
            district_name="Test District",
        )

        self.municipality = Municipality.objects.create(
            district=self.district,
            municipality_name="Test Municipality",
        )

        self.ward = Ward.objects.create(
            municipality=self.municipality,
            ward_number=1,
        )

        self.my_url = reverse("my-issue-list")
        self.following_url = reverse("followed-issue-list")

    def create_issue(self, user, title):
        return Issue.objects.create(
            user=user,
            category=self.category,
            ward=self.ward,
            title=title,
            description="Test description",
            latitude=27.717245,
            longitude=85.324012,
        )

    def test_user_sees_only_own_issues_newest_first(self):
        first_issue = self.create_issue(self.user, "First issue")
        second_issue = self.create_issue(self.user, "Second issue")
        self.create_issue(self.other_user, "Someone else's issue")

        self.client.force_authenticate(user=self.user)
        response = self.client.get(self.my_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 2)

        result_ids = [issue["id"] for issue in response.data["results"]]
        self.assertEqual(result_ids, [second_issue.id, first_issue.id])

    def test_own_issues_include_exact_location_and_status(self):
        self.create_issue(self.user, "My issue")

        self.client.force_authenticate(user=self.user)
        my_issue = self.client.get(self.my_url).data["results"][0]

        self.assertEqual(my_issue["latitude"], "27.717245")
        self.assertEqual(my_issue["longitude"], "85.324012")
        self.assertEqual(my_issue["status"], "Submitted")
        self.assertEqual(my_issue["priority"], "Medium")
        self.assertEqual(
            my_issue["category_details"]["name_en"],
            "Road Damage",
        )

    def test_user_with_no_issues_gets_empty_list(self):
        self.create_issue(self.other_user, "Someone else's issue")

        self.client.force_authenticate(user=self.user)
        response = self.client.get(self.my_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 0)

    def test_user_sees_followed_issues_most_recent_first(self):
        older_follow = self.create_issue(self.other_user, "Followed first")
        newer_follow = self.create_issue(self.other_user, "Followed second")
        self.create_issue(self.other_user, "Not followed")

        IssueSubscription.objects.create(issue=older_follow, user=self.user)
        IssueSubscription.objects.create(issue=newer_follow, user=self.user)

        self.client.force_authenticate(user=self.user)
        response = self.client.get(self.following_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 2)

        result_ids = [issue["id"] for issue in response.data["results"]]
        self.assertEqual(result_ids, [newer_follow.id, older_follow.id])

    def test_followed_issues_use_approximate_location(self):
        issue = self.create_issue(self.other_user, "Followed issue")
        IssueSubscription.objects.create(issue=issue, user=self.user)

        self.client.force_authenticate(user=self.user)
        followed_issue = self.client.get(
            self.following_url
        ).data["results"][0]

        self.assertEqual(followed_issue["latitude"], 27.72)
        self.assertEqual(followed_issue["longitude"], 85.32)
        self.assertNotIn("user", followed_issue)

    def test_followed_issues_include_correct_vote_counts(self):
        issue = self.create_issue(self.other_user, "Followed issue")
        IssueSubscription.objects.create(issue=issue, user=self.user)
        IssueVote.objects.create(issue=issue, user=self.user)
        IssueVote.objects.create(issue=issue, user=self.other_user)

        self.client.force_authenticate(user=self.user)
        followed_issue = self.client.get(
            self.following_url
        ).data["results"][0]

        self.assertEqual(followed_issue["upvote_count"], 2)

    def test_unfollowed_issue_is_removed_from_followed_list(self):
        issue = self.create_issue(self.other_user, "Followed issue")
        IssueSubscription.objects.create(issue=issue, user=self.user)

        self.client.force_authenticate(user=self.user)
        self.client.delete(reverse("issue-unsubscribe", args=[issue.id]))

        response = self.client.get(self.following_url)

        self.assertEqual(response.data["count"], 0)

    def test_guest_cannot_view_my_or_followed_issues(self):
        for url in [self.my_url, self.following_url]:
            response = self.client.get(url)

            self.assertIn(
                response.status_code,
                [status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN],
            )

    def test_staff_cannot_view_my_or_followed_issues(self):
        self.client.force_authenticate(user=self.staff_user)

        for url in [self.my_url, self.following_url]:
            response = self.client.get(url)

            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


class IssueNotificationTriggerTests(APITestCase):

    def setUp(self):
        registered_role = Role.objects.get(role_name="Registered User")
        staff_role = Role.objects.get(role_name="Municipality Staff")
        admin_role = Role.objects.get(role_name="District Admin")

        self.district = District.objects.create(district_name="Test District")
        self.municipality = Municipality.objects.create(
            district=self.district,
            municipality_name="Test Municipality",
        )
        self.ward = Ward.objects.create(
            municipality=self.municipality,
            ward_number=1,
        )

        self.category = Category.objects.create(
            category_name_en="Road Damage",
            category_name_ne="सडक क्षति",
            description_en="Damaged roads",
            description_ne="क्षतिग्रस्त सडक",
            is_active=True,
        )

        def create_user(username, role, **extra):
            return User.objects.create_user(
                username=username,
                email=f"{username}@example.com",
                password="TestPassword123!",
                full_name=username,
                role=role,
                **extra,
            )

        self.reporter = create_user("notifyreporter", registered_role)
        self.follower = create_user("notifyfollower", registered_role)
        self.staff = create_user(
            "notifystaff",
            staff_role,
            municipality=self.municipality,
            district=self.district,
        )
        self.second_staff = create_user(
            "notifystaff2",
            staff_role,
            municipality=self.municipality,
            district=self.district,
        )
        self.district_admin = create_user(
            "notifyadmin",
            admin_role,
            district=self.district,
        )

    def create_issue(self, **extra):
        return Issue.objects.create(
            user=self.reporter,
            category=self.category,
            ward=self.ward,
            title="Pothole on Main Road",
            description="There is a large pothole.",
            latitude=27.7172,
            longitude=85.3240,
            **extra,
        )

    def notifications_for(self, user):
        return list(
            IssueNotification.objects.filter(
                recipient=user
            ).order_by("created_at", "id")
        )

    def assign(self, issue, staff):
        self.client.force_authenticate(user=self.district_admin)

        return self.client.patch(
            reverse("issue-assign", args=[issue.id]),
            {"assigned_to": staff.id},
            format="json",
        )

    def update_status(self, issue, new_status):
        self.client.force_authenticate(user=self.staff)

        return self.client.patch(
            reverse("issue-status-update", args=[issue.id]),
            {"status": new_status},
            format="json",
        )

    def test_reporter_is_notified_when_issue_is_submitted(self):
        self.client.force_authenticate(user=self.reporter)

        response = self.client.post(
            reverse("issue-create"),
            {
                "category": self.category.id,
                "ward": self.ward.id,
                "title": "Broken streetlight",
                "description": "The streetlight is not working.",
                "latitude": 27.7172,
                "longitude": 85.3240,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        notifications = self.notifications_for(self.reporter)

        self.assertEqual(len(notifications), 1)
        self.assertEqual(notifications[0].issue_id, response.data["id"])
        self.assertIn("has been submitted", notifications[0].message)
        self.assertFalse(notifications[0].is_read)

    def test_assignment_notifies_staff_reporter_and_followers(self):
        issue = self.create_issue()
        IssueSubscription.objects.create(issue=issue, user=self.follower)

        response = self.assign(issue, self.staff)

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        staff_notifications = self.notifications_for(self.staff)
        self.assertEqual(len(staff_notifications), 1)
        self.assertIn("assigned to you", staff_notifications[0].message)

        reporter_notifications = self.notifications_for(self.reporter)
        self.assertEqual(len(reporter_notifications), 1)
        self.assertIn(
            "from Submitted to Assigned",
            reporter_notifications[0].message,
        )

        follower_notifications = self.notifications_for(self.follower)
        self.assertEqual(len(follower_notifications), 1)
        self.assertIn("you follow", follower_notifications[0].message)

        self.assertEqual(self.notifications_for(self.district_admin), [])

    def test_reassignment_notifies_only_new_staff_member(self):
        issue = self.create_issue()
        self.assign(issue, self.staff)
        IssueNotification.objects.all().delete()

        response = self.assign(issue, self.second_staff)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(self.notifications_for(self.second_staff)), 1)
        self.assertEqual(self.notifications_for(self.staff), [])
        self.assertEqual(self.notifications_for(self.reporter), [])

    def test_status_change_notifies_reporter_and_followers(self):
        issue = self.create_issue(status="Assigned", assigned_to=self.staff)
        IssueSubscription.objects.create(issue=issue, user=self.follower)

        response = self.update_status(issue, "In Progress")

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        reporter_notifications = self.notifications_for(self.reporter)
        self.assertEqual(len(reporter_notifications), 1)
        self.assertIn(
            "from Assigned to In Progress",
            reporter_notifications[0].message,
        )

        self.assertEqual(len(self.notifications_for(self.follower)), 1)
        self.assertEqual(self.notifications_for(self.staff), [])

    def test_reporter_is_notified_when_issue_is_resolved(self):
        issue = self.create_issue(
            status="In Progress",
            assigned_to=self.staff,
        )

        self.update_status(issue, "Resolved")

        reporter_notifications = self.notifications_for(self.reporter)

        self.assertEqual(len(reporter_notifications), 1)
        self.assertIn("has been resolved", reporter_notifications[0].message)
        self.assertIn("within 7 days", reporter_notifications[0].message)

    def test_reporter_following_own_issue_is_notified_once(self):
        issue = self.create_issue(status="Assigned", assigned_to=self.staff)
        IssueSubscription.objects.create(issue=issue, user=self.reporter)

        self.update_status(issue, "In Progress")

        self.assertEqual(len(self.notifications_for(self.reporter)), 1)

    def test_reporter_is_notified_when_someone_comments(self):
        issue = self.create_issue()

        self.client.force_authenticate(user=self.follower)
        response = self.client.post(
            reverse("issue-comment-list-create", args=[issue.id]),
            {"content": "This is getting worse."},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        reporter_notifications = self.notifications_for(self.reporter)
        self.assertEqual(len(reporter_notifications), 1)
        self.assertIn("New comment", reporter_notifications[0].message)

    def test_reporter_is_not_notified_about_own_comment(self):
        issue = self.create_issue()

        self.client.force_authenticate(user=self.reporter)
        self.client.post(
            reverse("issue-comment-list-create", args=[issue.id]),
            {"content": "Adding more details."},
            format="json",
        )

        self.assertEqual(self.notifications_for(self.reporter), [])

    def test_approved_reopening_notifies_requester_once_and_followers(self):
        issue = self.create_issue(status="Resolved", assigned_to=self.staff)
        IssueSubscription.objects.create(issue=issue, user=self.follower)
        IssueStatusHistory.objects.create(
            issue=issue,
            previous_status="In Progress",
            new_status="Resolved",
            changed_by=self.staff,
        )

        self.client.force_authenticate(user=self.reporter)
        reopen_response = self.client.post(
            reverse("issue-reopen-request", args=[issue.id]),
            {"reason": "The pothole has reappeared."},
            format="json",
        )

        self.client.force_authenticate(user=self.district_admin)
        review_response = self.client.patch(
            reverse(
                "issue-reopen-request-review",
                args=[reopen_response.data["id"]],
            ),
            {"status": "Approved"},
            format="json",
        )

        self.assertEqual(review_response.status_code, status.HTTP_200_OK)

        reporter_notifications = self.notifications_for(self.reporter)
        self.assertEqual(len(reporter_notifications), 1)
        self.assertIn("approved", reporter_notifications[0].message)

        follower_notifications = self.notifications_for(self.follower)
        self.assertEqual(len(follower_notifications), 1)
        self.assertIn(
            "from Resolved to Under Review",
            follower_notifications[0].message,
        )

    def test_long_titles_are_shortened_in_notifications(self):
        issue = self.create_issue(status="Assigned", assigned_to=self.staff)
        issue.title = "A" * 255
        issue.save(update_fields=["title"])

        self.update_status(issue, "In Progress")

        message = self.notifications_for(self.reporter)[0].message

        self.assertLessEqual(len(message), 255)
        self.assertIn("...", message)

    def test_unread_count_and_mark_all_as_read(self):
        issue = self.create_issue()

        for message in ["First", "Second"]:
            IssueNotification.objects.create(
                issue=issue,
                recipient=self.reporter,
                message=message,
            )

        other_notification = IssueNotification.objects.create(
            issue=issue,
            recipient=self.follower,
            message="Not yours",
        )

        self.client.force_authenticate(user=self.reporter)

        count_response = self.client.get(
            reverse("issue-notification-unread-count")
        )
        self.assertEqual(count_response.data["unread_count"], 2)

        read_all_response = self.client.patch(
            reverse("issue-notification-mark-all-read")
        )
        self.assertEqual(read_all_response.data["marked_as_read"], 2)

        count_response = self.client.get(
            reverse("issue-notification-unread-count")
        )
        self.assertEqual(count_response.data["unread_count"], 0)

        other_notification.refresh_from_db()
        self.assertFalse(other_notification.is_read)

    def test_guest_cannot_use_notification_count_endpoints(self):
        for method, url_name in [
            ("get", "issue-notification-unread-count"),
            ("patch", "issue-notification-mark-all-read"),
        ]:
            response = getattr(self.client, method)(reverse(url_name))

            self.assertIn(
                response.status_code,
                [status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN],
            )


class IssueAssignmentHistoryTests(APITestCase):

    def setUp(self):
        registered_role = Role.objects.get(role_name="Registered User")
        staff_role = Role.objects.get(role_name="Municipality Staff")
        admin_role = Role.objects.get(role_name="District Admin")
        superadmin_role = Role.objects.get(role_name="Superadmin")

        self.district = District.objects.create(district_name="Test District")
        self.municipality = Municipality.objects.create(
            district=self.district,
            municipality_name="Test Municipality",
        )
        self.ward = Ward.objects.create(
            municipality=self.municipality,
            ward_number=1,
        )

        self.other_district = District.objects.create(
            district_name="Other District"
        )
        self.other_municipality = Municipality.objects.create(
            district=self.other_district,
            municipality_name="Other Municipality",
        )

        self.category = Category.objects.create(
            category_name_en="Road Damage",
            category_name_ne="सडक क्षति",
            description_en="Damaged roads",
            description_ne="क्षतिग्रस्त सडक",
            is_active=True,
        )

        def create_user(username, role, **extra):
            return User.objects.create_user(
                username=username,
                email=f"{username}@example.com",
                password="TestPassword123!",
                full_name=username.title(),
                role=role,
                **extra,
            )

        self.reporter = create_user("historyreporter", registered_role)
        self.staff = create_user(
            "historystaff",
            staff_role,
            municipality=self.municipality,
            district=self.district,
        )
        self.second_staff = create_user(
            "historystaff2",
            staff_role,
            municipality=self.municipality,
            district=self.district,
        )
        self.other_staff = create_user(
            "otherstaff",
            staff_role,
            municipality=self.other_municipality,
            district=self.other_district,
        )
        self.district_admin = create_user(
            "historyadmin",
            admin_role,
            district=self.district,
        )
        self.other_district_admin = create_user(
            "otheradmin",
            admin_role,
            district=self.other_district,
        )
        self.superadmin = create_user("historysuper", superadmin_role)

        self.issue = Issue.objects.create(
            user=self.reporter,
            category=self.category,
            ward=self.ward,
            title="Pothole on Main Road",
            description="There is a large pothole.",
            latitude=27.7172,
            longitude=85.3240,
        )

        self.history_url = reverse(
            "issue-assignment-history",
            args=[self.issue.id],
        )

    def assign(self, staff, assigned_by=None):
        self.client.force_authenticate(user=assigned_by or self.district_admin)

        return self.client.patch(
            reverse("issue-assign", args=[self.issue.id]),
            {"assigned_to": staff.id},
            format="json",
        )

    def test_first_assignment_is_recorded(self):
        self.assign(self.staff)

        history = IssueAssignmentHistory.objects.get(issue=self.issue)

        self.assertIsNone(history.previous_assignee)
        self.assertEqual(history.new_assignee, self.staff)
        self.assertEqual(history.assigned_by, self.district_admin)

    def test_reassignment_records_previous_and_new_assignee(self):
        self.assign(self.staff)
        self.assign(self.second_staff, assigned_by=self.superadmin)

        latest = IssueAssignmentHistory.objects.filter(
            issue=self.issue
        ).order_by("-id").first()

        self.assertEqual(IssueAssignmentHistory.objects.count(), 2)
        self.assertEqual(latest.previous_assignee, self.staff)
        self.assertEqual(latest.new_assignee, self.second_staff)
        self.assertEqual(latest.assigned_by, self.superadmin)

    def test_assigning_same_staff_again_is_not_recorded(self):
        self.assign(self.staff)
        self.assign(self.staff)

        self.assertEqual(IssueAssignmentHistory.objects.count(), 1)

    def test_failed_assignment_is_not_recorded(self):
        response = self.assign(self.other_staff)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(IssueAssignmentHistory.objects.count(), 0)

    def test_district_admin_can_view_history_oldest_first(self):
        self.assign(self.staff)
        self.assign(self.second_staff)

        self.client.force_authenticate(user=self.district_admin)
        response = self.client.get(self.history_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 2)

        first, second = response.data

        self.assertIsNone(first["previous_assignee"])
        self.assertEqual(first["new_assignee"]["id"], self.staff.id)
        self.assertEqual(second["previous_assignee"]["id"], self.staff.id)
        self.assertEqual(second["new_assignee"]["id"], self.second_staff.id)
        self.assertEqual(
            second["assigned_by"],
            {
                "id": self.district_admin.id,
                "full_name": self.district_admin.full_name,
                "role": "District Admin",
            },
        )

    def test_superadmin_and_municipality_staff_can_view_history(self):
        self.assign(self.staff)

        for user in [self.superadmin, self.second_staff]:
            self.client.force_authenticate(user=user)
            response = self.client.get(self.history_url)

            self.assertEqual(response.status_code, status.HTTP_200_OK)
            self.assertEqual(len(response.data), 1)

    def test_users_outside_issue_area_cannot_view_history(self):
        self.assign(self.staff)

        for user in [self.other_district_admin, self.other_staff]:
            self.client.force_authenticate(user=user)
            response = self.client.get(self.history_url)

            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_registered_user_and_guest_cannot_view_history(self):
        self.client.force_authenticate(user=self.reporter)
        response = self.client.get(self.history_url)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=None)
        response = self.client.get(self.history_url)
        self.assertIn(
            response.status_code,
            [status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN],
        )

    def test_history_for_nonexistent_issue_returns_404(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.get(
            reverse("issue-assignment-history", args=[99999])
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


class IssuePriorityUpdateTests(APITestCase):

    def setUp(self):
        registered_role = Role.objects.get(role_name="Registered User")
        staff_role = Role.objects.get(role_name="Municipality Staff")
        admin_role = Role.objects.get(role_name="District Admin")
        superadmin_role = Role.objects.get(role_name="Superadmin")

        self.district = District.objects.create(district_name="Test District")
        self.municipality = Municipality.objects.create(
            district=self.district,
            municipality_name="Test Municipality",
        )
        self.ward = Ward.objects.create(
            municipality=self.municipality,
            ward_number=1,
        )
        self.other_district = District.objects.create(
            district_name="Other District"
        )

        self.category = Category.objects.create(
            category_name_en="Road Damage",
            category_name_ne="सडक क्षति",
            description_en="Damaged roads",
            description_ne="क्षतिग्रस्त सडक",
            is_active=True,
        )

        def create_user(username, role, **extra):
            return User.objects.create_user(
                username=username,
                email=f"{username}@example.com",
                password="TestPassword123!",
                full_name=username,
                role=role,
                **extra,
            )

        self.reporter = create_user("priorityreporter", registered_role)
        self.follower = create_user("priorityfollower", registered_role)
        self.staff = create_user(
            "prioritystaff",
            staff_role,
            municipality=self.municipality,
            district=self.district,
        )
        self.district_admin = create_user(
            "priorityadmin",
            admin_role,
            district=self.district,
        )
        self.other_district_admin = create_user(
            "priorityotheradmin",
            admin_role,
            district=self.other_district,
        )
        self.superadmin = create_user("prioritysuper", superadmin_role)

        self.issue = Issue.objects.create(
            user=self.reporter,
            category=self.category,
            ward=self.ward,
            title="Pothole on Main Road",
            description="There is a large pothole.",
            latitude=27.7172,
            longitude=85.3240,
        )

        self.url = reverse("issue-priority-update", args=[self.issue.id])

    def change_priority(self, user, data):
        self.client.force_authenticate(user=user)
        return self.client.patch(self.url, data, format="json")

    def test_district_admin_can_change_priority_in_own_district(self):
        response = self.change_priority(
            self.district_admin,
            {"priority": "Urgent", "remarks": "Busy road near a school."},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["previous_priority"], "Medium")
        self.assertEqual(response.data["new_priority"], "Urgent")
        self.assertEqual(
            response.data["remarks"],
            "Busy road near a school.",
        )

        self.issue.refresh_from_db()
        self.assertEqual(self.issue.priority, "Urgent")

    def test_priority_change_is_recorded_in_history(self):
        self.change_priority(self.district_admin, {"priority": "High"})
        self.change_priority(self.superadmin, {"priority": "Low"})

        history = list(
            IssuePriorityHistory.objects.filter(
                issue=self.issue
            ).order_by("id")
        )

        self.assertEqual(len(history), 2)
        self.assertEqual(history[0].previous_priority, "Medium")
        self.assertEqual(history[0].new_priority, "High")
        self.assertEqual(history[0].changed_by, self.district_admin)
        self.assertEqual(history[1].previous_priority, "High")
        self.assertEqual(history[1].new_priority, "Low")
        self.assertEqual(history[1].changed_by, self.superadmin)

    def test_superadmin_can_change_priority_anywhere(self):
        response = self.change_priority(self.superadmin, {"priority": "High"})

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_district_admin_cannot_change_priority_outside_district(self):
        response = self.change_priority(
            self.other_district_admin,
            {"priority": "High"},
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.issue.refresh_from_db()
        self.assertEqual(self.issue.priority, "Medium")

    def test_staff_reporter_and_guest_cannot_change_priority(self):
        for user in [self.staff, self.reporter]:
            response = self.change_priority(user, {"priority": "High"})
            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=None)
        response = self.client.patch(
            self.url,
            {"priority": "High"},
            format="json",
        )
        self.assertIn(
            response.status_code,
            [status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN],
        )

        self.issue.refresh_from_db()
        self.assertEqual(self.issue.priority, "Medium")

    def test_invalid_priority_is_rejected(self):
        response = self.change_priority(
            self.district_admin,
            {"priority": "Critical"},
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(IssuePriorityHistory.objects.count(), 0)

    def test_unchanged_priority_is_rejected(self):
        response = self.change_priority(
            self.district_admin,
            {"priority": "Medium"},
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(IssuePriorityHistory.objects.count(), 0)

    def test_priority_cannot_change_for_resolved_or_closed_issues(self):
        for issue_status in ["Resolved", "Closed"]:
            self.issue.status = issue_status
            self.issue.save(update_fields=["status"])

            response = self.change_priority(
                self.district_admin,
                {"priority": "High"},
            )

            self.assertEqual(
                response.status_code,
                status.HTTP_400_BAD_REQUEST,
            )

        self.assertEqual(IssuePriorityHistory.objects.count(), 0)

    def test_priority_change_notifies_reporter_and_followers(self):
        IssueSubscription.objects.create(issue=self.issue, user=self.follower)

        self.change_priority(self.district_admin, {"priority": "Urgent"})

        reporter_notification = IssueNotification.objects.get(
            recipient=self.reporter
        )
        follower_notification = IssueNotification.objects.get(
            recipient=self.follower
        )

        self.assertIn(
            "from Medium to Urgent",
            reporter_notification.message,
        )
        self.assertIn("you follow", follower_notification.message)
        self.assertFalse(
            IssueNotification.objects.filter(
                recipient=self.district_admin
            ).exists()
        )

    def test_new_priority_is_shown_in_public_issue_detail(self):
        self.change_priority(self.district_admin, {"priority": "High"})

        self.client.force_authenticate(user=None)
        response = self.client.get(
            reverse("issue-detail", args=[self.issue.id])
        )

        self.assertEqual(response.data["priority"], "High")

    def test_priority_change_for_nonexistent_issue_returns_404(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.patch(
            reverse("issue-priority-update", args=[99999]),
            {"priority": "High"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


class IssueAdminStatusUpdateTests(APITestCase):

    def setUp(self):
        registered_role = Role.objects.get(role_name="Registered User")
        staff_role = Role.objects.get(role_name="Municipality Staff")
        admin_role = Role.objects.get(role_name="District Admin")
        superadmin_role = Role.objects.get(role_name="Superadmin")

        self.district = District.objects.create(district_name="Test District")
        self.municipality = Municipality.objects.create(
            district=self.district,
            municipality_name="Test Municipality",
        )
        self.ward = Ward.objects.create(
            municipality=self.municipality,
            ward_number=1,
        )
        self.other_district = District.objects.create(
            district_name="Other District"
        )

        self.category = Category.objects.create(
            category_name_en="Road Damage",
            category_name_ne="सडक क्षति",
            description_en="Damaged roads",
            description_ne="क्षतिग्रस्त सडक",
            is_active=True,
        )

        def create_user(username, role, **extra):
            return User.objects.create_user(
                username=username,
                email=f"{username}@example.com",
                password="TestPassword123!",
                full_name=username,
                role=role,
                **extra,
            )

        self.reporter = create_user("closereporter", registered_role)
        self.follower = create_user("closefollower", registered_role)
        self.staff = create_user(
            "closestaff",
            staff_role,
            municipality=self.municipality,
            district=self.district,
        )
        self.district_admin = create_user(
            "closeadmin",
            admin_role,
            district=self.district,
        )
        self.other_district_admin = create_user(
            "closeotheradmin",
            admin_role,
            district=self.other_district,
        )
        self.superadmin = create_user("closesuper", superadmin_role)

        self.issue = Issue.objects.create(
            user=self.reporter,
            category=self.category,
            ward=self.ward,
            title="Pothole on Main Road",
            description="There is a large pothole.",
            latitude=27.7172,
            longitude=85.3240,
        )

        self.url = reverse("issue-admin-status-update", args=[self.issue.id])

    def resolve_issue(self, days_ago):
        self.issue.status = "Resolved"
        self.issue.assigned_to = self.staff
        self.issue.save(update_fields=["status", "assigned_to"])

        history = IssueStatusHistory.objects.create(
            issue=self.issue,
            previous_status="In Progress",
            new_status="Resolved",
            changed_by=self.staff,
        )

        IssueStatusHistory.objects.filter(pk=history.pk).update(
            created_at=timezone.now() - timedelta(days=days_ago)
        )

    def change_status(self, user, new_status, **extra):
        self.client.force_authenticate(user=user)

        return self.client.patch(
            self.url,
            {"status": new_status, **extra},
            format="json",
        )

    def test_district_admin_can_move_submitted_issue_to_under_review(self):
        response = self.change_status(
            self.district_admin,
            "Under Review",
            remarks="Checking the location.",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["previous_status"], "Submitted")
        self.assertEqual(response.data["new_status"], "Under Review")

        self.issue.refresh_from_db()
        self.assertEqual(self.issue.status, "Under Review")

        history = IssueStatusHistory.objects.get(issue=self.issue)
        self.assertEqual(history.changed_by, self.district_admin)
        self.assertEqual(history.remarks, "Checking the location.")

    def test_admin_can_close_issue_after_reopen_window(self):
        self.resolve_issue(days_ago=8)

        response = self.change_status(self.superadmin, "Closed")

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.issue.refresh_from_db()
        self.assertEqual(self.issue.status, "Closed")
        self.assertTrue(
            IssueStatusHistory.objects.filter(
                issue=self.issue,
                previous_status="Resolved",
                new_status="Closed",
                changed_by=self.superadmin,
            ).exists()
        )

    def test_issue_cannot_be_closed_during_reopen_window(self):
        self.resolve_issue(days_ago=3)

        response = self.change_status(self.district_admin, "Closed")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("7-day", response.data["detail"])

        self.issue.refresh_from_db()
        self.assertEqual(self.issue.status, "Resolved")

    def test_issue_with_pending_reopen_request_cannot_be_closed(self):
        from apps.issues.models import IssueReopenRequest

        self.resolve_issue(days_ago=8)
        IssueReopenRequest.objects.create(
            issue=self.issue,
            user=self.reporter,
            reason="Still broken.",
        )

        response = self.change_status(self.district_admin, "Closed")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("pending reopening", response.data["detail"])

    def test_invalid_admin_transitions_are_rejected(self):
        invalid_cases = [
            ("Submitted", "Closed"),
            ("Submitted", "Resolved"),
            ("Assigned", "Closed"),
            ("In Progress", "Closed"),
            ("Closed", "Under Review"),
            ("Submitted", "Unknown"),
        ]

        for current_status, new_status in invalid_cases:
            self.issue.status = current_status
            self.issue.save(update_fields=["status"])

            response = self.change_status(self.district_admin, new_status)

            self.assertEqual(
                response.status_code,
                status.HTTP_400_BAD_REQUEST,
                (current_status, new_status),
            )

        self.assertEqual(IssueStatusHistory.objects.count(), 0)

    def test_district_admin_cannot_update_issue_outside_district(self):
        response = self.change_status(
            self.other_district_admin,
            "Under Review",
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.issue.refresh_from_db()
        self.assertEqual(self.issue.status, "Submitted")

    def test_staff_reporter_and_guest_cannot_use_admin_status_update(self):
        for user in [self.staff, self.reporter]:
            response = self.change_status(user, "Under Review")
            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=None)
        response = self.client.patch(
            self.url,
            {"status": "Under Review"},
            format="json",
        )
        self.assertIn(
            response.status_code,
            [status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN],
        )

    def test_closing_notifies_reporter_and_followers(self):
        IssueSubscription.objects.create(issue=self.issue, user=self.follower)
        self.resolve_issue(days_ago=8)

        self.change_status(self.district_admin, "Closed")

        reporter_notification = IssueNotification.objects.get(
            recipient=self.reporter
        )
        follower_notification = IssueNotification.objects.get(
            recipient=self.follower
        )

        self.assertIn("from Resolved to Closed", reporter_notification.message)
        self.assertIn("you follow", follower_notification.message)

    def test_closed_issue_cannot_be_reopened(self):
        self.resolve_issue(days_ago=8)
        self.change_status(self.district_admin, "Closed")

        self.client.force_authenticate(user=self.reporter)
        response = self.client.post(
            reverse("issue-reopen-request", args=[self.issue.id]),
            {"reason": "It is broken again."},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_admin_status_update_for_nonexistent_issue_returns_404(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.patch(
            reverse("issue-admin-status-update", args=[99999]),
            {"status": "Under Review"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


class IssueStatusHistoryViewTests(APITestCase):

    def setUp(self):
        registered_role = Role.objects.get(role_name="Registered User")
        staff_role = Role.objects.get(role_name="Municipality Staff")
        admin_role = Role.objects.get(role_name="District Admin")
        superadmin_role = Role.objects.get(role_name="Superadmin")

        self.district = District.objects.create(district_name="Test District")
        self.municipality = Municipality.objects.create(
            district=self.district,
            municipality_name="Test Municipality",
        )
        self.ward = Ward.objects.create(
            municipality=self.municipality,
            ward_number=1,
        )
        self.other_district = District.objects.create(
            district_name="Other District"
        )
        self.other_municipality = Municipality.objects.create(
            district=self.other_district,
            municipality_name="Other Municipality",
        )

        self.category = Category.objects.create(
            category_name_en="Road Damage",
            category_name_ne="सडक क्षति",
            description_en="Damaged roads",
            description_ne="क्षतिग्रस्त सडक",
            is_active=True,
        )

        def create_user(username, role, **extra):
            return User.objects.create_user(
                username=username,
                email=f"{username}@example.com",
                password="TestPassword123!",
                full_name=username.title(),
                role=role,
                **extra,
            )

        self.reporter = create_user("timelinereporter", registered_role)
        self.staff = create_user(
            "timelinestaff",
            staff_role,
            municipality=self.municipality,
            district=self.district,
        )
        self.other_staff = create_user(
            "timelineotherstaff",
            staff_role,
            municipality=self.other_municipality,
            district=self.other_district,
        )
        self.district_admin = create_user(
            "timelineadmin",
            admin_role,
            district=self.district,
        )
        self.other_district_admin = create_user(
            "timelineotheradmin",
            admin_role,
            district=self.other_district,
        )
        self.superadmin = create_user("timelinesuper", superadmin_role)

        self.issue = Issue.objects.create(
            user=self.reporter,
            category=self.category,
            ward=self.ward,
            title="Pothole on Main Road",
            description="There is a large pothole.",
            latitude=27.7172,
            longitude=85.3240,
            status="In Progress",
            assigned_to=self.staff,
        )

        IssueStatusHistory.objects.create(
            issue=self.issue,
            previous_status="Submitted",
            new_status="Assigned",
            changed_by=self.district_admin,
            remarks="Issue assigned to Municipality Staff.",
        )
        IssueStatusHistory.objects.create(
            issue=self.issue,
            previous_status="Assigned",
            new_status="In Progress",
            changed_by=self.staff,
            remarks="Repair crew scheduled.",
        )

        self.url = reverse("issue-status-history", args=[self.issue.id])

    def test_guest_can_view_status_timeline_oldest_first(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 2)
        self.assertEqual(
            [
                (entry["previous_status"], entry["new_status"])
                for entry in response.data
            ],
            [("Submitted", "Assigned"), ("Assigned", "In Progress")],
        )
        self.assertIn("created_at", response.data[0])

    def test_public_timeline_hides_staff_and_remarks(self):
        for user in [None, self.reporter, self.other_staff,
                     self.other_district_admin]:
            self.client.force_authenticate(user=user)
            response = self.client.get(self.url)

            self.assertEqual(response.status_code, status.HTTP_200_OK)

            for entry in response.data:
                self.assertNotIn("changed_by", entry)
                self.assertNotIn("remarks", entry)

    def test_responsible_staff_and_admins_see_full_details(self):
        for user in [self.staff, self.district_admin, self.superadmin]:
            self.client.force_authenticate(user=user)
            response = self.client.get(self.url)

            self.assertEqual(response.status_code, status.HTTP_200_OK)

            latest = response.data[-1]

            self.assertEqual(latest["remarks"], "Repair crew scheduled.")
            self.assertEqual(
                latest["changed_by"],
                {
                    "id": self.staff.id,
                    "full_name": self.staff.full_name,
                    "role": "Municipality Staff",
                },
            )

    def test_new_status_change_appears_in_timeline(self):
        self.client.force_authenticate(user=self.staff)
        self.client.patch(
            reverse("issue-status-update", args=[self.issue.id]),
            {"status": "Resolved"},
            format="json",
        )

        self.client.force_authenticate(user=None)
        response = self.client.get(self.url)

        self.assertEqual(len(response.data), 3)
        self.assertEqual(response.data[-1]["new_status"], "Resolved")

    def test_hidden_issue_timeline_is_not_public(self):
        Issue.objects.filter(pk=self.issue.pk).update(is_hidden=True)

        for user in [None, self.other_staff, self.other_district_admin]:
            self.client.force_authenticate(user=user)
            response = self.client.get(self.url)

            self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_reporter_and_responsible_users_can_view_hidden_issue_timeline(self):
        Issue.objects.filter(pk=self.issue.pk).update(is_hidden=True)

        for user in [self.reporter, self.staff, self.district_admin,
                     self.superadmin]:
            self.client.force_authenticate(user=user)
            response = self.client.get(self.url)

            self.assertEqual(response.status_code, status.HTTP_200_OK)
            self.assertEqual(len(response.data), 2)

    def test_missing_issue_timeline_returns_404(self):
        response = self.client.get(
            reverse("issue-status-history", args=[999999])
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_issue_without_changes_has_empty_timeline(self):
        new_issue = Issue.objects.create(
            user=self.reporter,
            category=self.category,
            ward=self.ward,
            title="Broken streetlight",
            description="Not working.",
            latitude=27.7172,
            longitude=85.3240,
        )

        response = self.client.get(
            reverse("issue-status-history", args=[new_issue.id])
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, [])

    def test_timeline_only_includes_this_issues_changes(self):
        other_issue = Issue.objects.create(
            user=self.reporter,
            category=self.category,
            ward=self.ward,
            title="Other issue",
            description="Other.",
            latitude=27.7172,
            longitude=85.3240,
        )
        IssueStatusHistory.objects.create(
            issue=other_issue,
            previous_status="Submitted",
            new_status="Under Review",
            changed_by=self.district_admin,
        )

        response = self.client.get(self.url)

        self.assertEqual(len(response.data), 2)

    def test_timeline_for_nonexistent_issue_returns_404(self):
        response = self.client.get(
            reverse("issue-status-history", args=[99999])
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


class IssueAssignmentValidationTests(APITestCase):

    def setUp(self):
        registered_role = Role.objects.get(role_name="Registered User")
        staff_role = Role.objects.get(role_name="Municipality Staff")
        admin_role = Role.objects.get(role_name="District Admin")

        self.district = District.objects.create(district_name="Test District")
        self.municipality = Municipality.objects.create(
            district=self.district,
            municipality_name="Test Municipality",
        )
        self.ward = Ward.objects.create(
            municipality=self.municipality,
            ward_number=1,
        )

        self.category = Category.objects.create(
            category_name_en="Road Damage",
            category_name_ne="सडक क्षति",
            description_en="Damaged roads",
            description_ne="क्षतिग्रस्त सडक",
            is_active=True,
        )

        def create_user(username, role, **extra):
            return User.objects.create_user(
                username=username,
                email=f"{username}@example.com",
                password="TestPassword123!",
                full_name=username,
                role=role,
                **extra,
            )

        self.reporter = create_user("validationreporter", registered_role)
        self.staff = create_user(
            "validationstaff",
            staff_role,
            municipality=self.municipality,
            district=self.district,
        )
        self.second_staff = create_user(
            "validationstaff2",
            staff_role,
            municipality=self.municipality,
            district=self.district,
        )
        self.district_admin = create_user(
            "validationadmin",
            admin_role,
            district=self.district,
        )

        self.issue = Issue.objects.create(
            user=self.reporter,
            category=self.category,
            ward=self.ward,
            title="Pothole on Main Road",
            description="There is a large pothole.",
            latitude=27.7172,
            longitude=85.3240,
        )

        self.url = reverse("issue-assign", args=[self.issue.id])
        self.client.force_authenticate(user=self.district_admin)

    def assign(self, data):
        return self.client.patch(self.url, data, format="json")

    def assert_nothing_changed(self, expected_assignee=None,
                               expected_status="Submitted"):
        self.issue.refresh_from_db()
        self.assertEqual(self.issue.assigned_to, expected_assignee)
        self.assertEqual(self.issue.status, expected_status)
        self.assertEqual(IssueAssignmentHistory.objects.count(), 0)

    def test_null_assignee_returns_validation_error(self):
        response = self.assign({"assigned_to": None})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("assigned_to", response.data)
        self.assert_nothing_changed()

    def test_missing_assignee_returns_validation_error(self):
        response = self.assign({})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("assigned_to", response.data)
        self.assert_nothing_changed()

    def test_nonexistent_assignee_returns_validation_error(self):
        response = self.assign({"assigned_to": 99999})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assert_nothing_changed()

    def test_inactive_staff_cannot_be_assigned(self):
        self.staff.is_active = False
        self.staff.save(update_fields=["is_active"])

        response = self.assign({"assigned_to": self.staff.id})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("inactive", str(response.data["assigned_to"]))
        self.assert_nothing_changed()

    def test_resolved_and_closed_issues_cannot_be_reassigned(self):
        for issue_status in ["Resolved", "Closed"]:
            self.issue.status = issue_status
            self.issue.assigned_to = self.staff
            self.issue.save(update_fields=["status", "assigned_to"])

            response = self.assign({"assigned_to": self.second_staff.id})

            self.assertEqual(
                response.status_code,
                status.HTTP_400_BAD_REQUEST,
            )
            self.assertIn("cannot be reassigned", str(response.data))
            self.assert_nothing_changed(
                expected_assignee=self.staff,
                expected_status=issue_status,
            )

        self.assertEqual(IssueNotification.objects.count(), 0)

    def test_in_progress_issue_can_still_be_reassigned(self):
        self.issue.status = "In Progress"
        self.issue.assigned_to = self.staff
        self.issue.save(update_fields=["status", "assigned_to"])

        response = self.assign({"assigned_to": self.second_staff.id})

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.issue.refresh_from_db()
        self.assertEqual(self.issue.assigned_to, self.second_staff)
        self.assertEqual(self.issue.status, "In Progress")


class AdminIssueViewTests(APITestCase):

    def setUp(self):
        registered_role = Role.objects.get(role_name="Registered User")
        staff_role = Role.objects.get(role_name="Municipality Staff")
        admin_role = Role.objects.get(role_name="District Admin")
        superadmin_role = Role.objects.get(role_name="Superadmin")

        self.district = District.objects.create(district_name="Test District")
        self.municipality = Municipality.objects.create(
            district=self.district,
            municipality_name="Test Municipality",
        )
        self.ward = Ward.objects.create(
            municipality=self.municipality,
            ward_number=1,
        )

        self.other_district = District.objects.create(
            district_name="Other District"
        )
        self.other_municipality = Municipality.objects.create(
            district=self.other_district,
            municipality_name="Other Municipality",
        )
        self.other_ward = Ward.objects.create(
            municipality=self.other_municipality,
            ward_number=1,
        )

        self.category = Category.objects.create(
            category_name_en="Road Damage",
            category_name_ne="सडक क्षति",
            description_en="Damaged roads",
            description_ne="क्षतिग्रस्त सडक",
            is_active=True,
        )

        def create_user(username, role, **extra):
            return User.objects.create_user(
                username=username,
                email=f"{username}@example.com",
                password="TestPassword123!",
                full_name=username.title(),
                role=role,
                **extra,
            )

        self.reporter = create_user("adminviewreporter", registered_role)
        self.staff = create_user(
            "adminviewstaff",
            staff_role,
            municipality=self.municipality,
            district=self.district,
        )
        self.second_staff = create_user(
            "adminviewstaff2",
            staff_role,
            municipality=self.municipality,
            district=self.district,
        )
        self.other_staff = create_user(
            "adminviewotherstaff",
            staff_role,
            municipality=self.other_municipality,
            district=self.other_district,
        )
        self.district_admin = create_user(
            "adminviewadmin",
            admin_role,
            district=self.district,
        )
        self.superadmin = create_user("adminviewsuper", superadmin_role)

        self.assigned_issue = self.create_issue(
            "Assigned pothole",
            status="Assigned",
            assigned_to=self.staff,
            priority="Urgent",
        )
        self.unassigned_issue = self.create_issue("Unassigned streetlight")
        self.other_district_issue = self.create_issue(
            "Other district issue",
            ward=self.other_ward,
        )

        self.list_url = reverse("admin-issue-list")
        self.assigned_url = reverse("staff-assigned-issue-list")

    def create_issue(self, title, ward=None, **extra):
        return Issue.objects.create(
            user=self.reporter,
            category=self.category,
            ward=ward or self.ward,
            title=title,
            description="Test description",
            latitude=27.717245,
            longitude=85.324012,
            **extra,
        )

    def get_ids(self, response):
        return {issue["id"] for issue in response.data["results"]}

    def test_district_admin_sees_only_own_district_issues(self):
        self.client.force_authenticate(user=self.district_admin)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            self.get_ids(response),
            {self.assigned_issue.id, self.unassigned_issue.id},
        )

    def test_superadmin_sees_all_issues(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.get(self.list_url)

        self.assertEqual(response.data["count"], 3)

    def test_admin_list_includes_reporter_assignee_and_exact_location(self):
        self.client.force_authenticate(user=self.district_admin)

        response = self.client.get(self.list_url, {"unassigned": "false"})
        issue = response.data["results"][0]

        self.assertEqual(issue["latitude"], "27.717245")
        self.assertEqual(issue["longitude"], "85.324012")
        self.assertEqual(
            issue["reporter"],
            {
                "id": self.reporter.id,
                "full_name": self.reporter.full_name,
                "email": self.reporter.email,
            },
        )
        self.assertEqual(issue["assigned_to"], self.staff.id)
        self.assertEqual(
            issue["assigned_to_details"]["full_name"],
            self.staff.full_name,
        )

    def test_unassigned_filter(self):
        self.client.force_authenticate(user=self.district_admin)

        unassigned = self.client.get(self.list_url, {"unassigned": "true"})
        assigned = self.client.get(self.list_url, {"unassigned": "false"})

        self.assertEqual(self.get_ids(unassigned), {self.unassigned_issue.id})
        self.assertEqual(self.get_ids(assigned), {self.assigned_issue.id})

    def test_assigned_to_and_priority_filters(self):
        self.client.force_authenticate(user=self.district_admin)

        by_staff = self.client.get(
            self.list_url,
            {"assigned_to": self.staff.id},
        )
        by_priority = self.client.get(self.list_url, {"priority": "Urgent"})

        self.assertEqual(self.get_ids(by_staff), {self.assigned_issue.id})
        self.assertEqual(self.get_ids(by_priority), {self.assigned_issue.id})

    def test_inactive_days_filter_returns_stale_open_issues(self):
        resolved_issue = self.create_issue("Old resolved", status="Resolved")
        old_date = timezone.now() - timedelta(days=10)

        Issue.objects.filter(
            pk__in=[self.unassigned_issue.pk, resolved_issue.pk]
        ).update(updated_at=old_date)

        self.client.force_authenticate(user=self.district_admin)
        response = self.client.get(self.list_url, {"inactive_days": "7"})

        self.assertEqual(self.get_ids(response), {self.unassigned_issue.id})

    def test_shared_filters_and_sorting_work_for_admins(self):
        self.client.force_authenticate(user=self.district_admin)

        by_status = self.client.get(self.list_url, {"status": "Assigned"})
        by_search = self.client.get(self.list_url, {"search": "streetlight"})
        by_priority = self.client.get(self.list_url, {"sort": "priority"})

        self.assertEqual(self.get_ids(by_status), {self.assigned_issue.id})
        self.assertEqual(self.get_ids(by_search), {self.unassigned_issue.id})
        self.assertEqual(
            by_priority.data["results"][0]["id"],
            self.assigned_issue.id,
        )

    def test_invalid_admin_filters_are_rejected(self):
        self.client.force_authenticate(user=self.district_admin)

        for params in [
            {"assigned_to": "abc"},
            {"unassigned": "yes"},
            {"priority": "Critical"},
            {"inactive_days": "0"},
            {"inactive_days": "-3"},
        ]:
            response = self.client.get(self.list_url, params)

            self.assertEqual(
                response.status_code,
                status.HTTP_400_BAD_REQUEST,
                params,
            )

    def test_staff_residents_and_guests_cannot_use_admin_list(self):
        for user in [self.staff, self.reporter]:
            self.client.force_authenticate(user=user)
            response = self.client.get(self.list_url)
            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=None)
        response = self.client.get(self.list_url)
        self.assertIn(
            response.status_code,
            [status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN],
        )

    def test_responsible_users_can_view_admin_issue_detail(self):
        url = reverse("admin-issue-detail", args=[self.assigned_issue.id])

        for user in [self.district_admin, self.superadmin, self.second_staff]:
            self.client.force_authenticate(user=user)
            response = self.client.get(url)

            self.assertEqual(response.status_code, status.HTTP_200_OK)
            self.assertEqual(response.data["reporter"]["id"], self.reporter.id)
            self.assertEqual(response.data["latitude"], "27.717245")

    def test_other_users_cannot_view_admin_issue_detail(self):
        url = reverse("admin-issue-detail", args=[self.assigned_issue.id])

        for user in [self.other_staff, self.reporter]:
            self.client.force_authenticate(user=user)
            response = self.client.get(url)

            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.superadmin)
        response = self.client.get(reverse("admin-issue-detail", args=[99999]))
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_staff_sees_only_issues_assigned_to_them(self):
        self.create_issue(
            "Assigned to someone else",
            status="Assigned",
            assigned_to=self.second_staff,
        )

        self.client.force_authenticate(user=self.staff)
        response = self.client.get(self.assigned_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self.get_ids(response), {self.assigned_issue.id})
        self.assertEqual(
            response.data["results"][0]["reporter"]["id"],
            self.reporter.id,
        )

    def test_staff_assigned_list_supports_status_filter(self):
        self.client.force_authenticate(user=self.staff)

        response = self.client.get(self.assigned_url, {"status": "Resolved"})

        self.assertEqual(response.data["count"], 0)

    def test_only_staff_can_use_assigned_list(self):
        for user in [self.district_admin, self.reporter]:
            self.client.force_authenticate(user=user)
            response = self.client.get(self.assigned_url)
            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


class IssueFlagModerationTests(APITestCase):

    def setUp(self):
        registered_role = Role.objects.get(role_name="Registered User")
        staff_role = Role.objects.get(role_name="Municipality Staff")
        admin_role = Role.objects.get(role_name="District Admin")
        superadmin_role = Role.objects.get(role_name="Superadmin")

        self.district = District.objects.create(district_name="Test District")
        self.municipality = Municipality.objects.create(
            district=self.district,
            municipality_name="Test Municipality",
        )
        self.ward = Ward.objects.create(
            municipality=self.municipality,
            ward_number=1,
        )

        self.other_district = District.objects.create(
            district_name="Other District"
        )
        self.other_municipality = Municipality.objects.create(
            district=self.other_district,
            municipality_name="Other Municipality",
        )
        self.other_ward = Ward.objects.create(
            municipality=self.other_municipality,
            ward_number=1,
        )

        self.category = Category.objects.create(
            category_name_en="Road Damage",
            category_name_ne="सडक क्षति",
            description_en="Damaged roads",
            description_ne="क्षतिग्रस्त सडक",
            is_active=True,
        )

        def create_user(username, role, **extra):
            return User.objects.create_user(
                username=username,
                email=f"{username}@example.com",
                password="TestPassword123!",
                full_name=username.title(),
                role=role,
                **extra,
            )

        self.reporter = create_user("flagreporter", registered_role)
        self.flagger = create_user("flagger", registered_role)
        self.second_flagger = create_user("flagger2", registered_role)
        self.staff = create_user(
            "flagstaff",
            staff_role,
            municipality=self.municipality,
            district=self.district,
        )
        self.district_admin = create_user(
            "flagadmin",
            admin_role,
            district=self.district,
        )
        self.other_district_admin = create_user(
            "flagotheradmin",
            admin_role,
            district=self.other_district,
        )
        self.superadmin = create_user("flagsuper", superadmin_role)

        self.issue = self.create_issue("Fake pothole report")
        self.other_issue = self.create_issue(
            "Other district issue",
            ward=self.other_ward,
        )

        self.flag = IssueFlag.objects.create(
            issue=self.issue,
            user=self.flagger,
            reason="Fake",
            details="There is no pothole here.",
        )
        self.second_flag = IssueFlag.objects.create(
            issue=self.issue,
            user=self.second_flagger,
            reason="Misleading",
        )
        self.other_flag = IssueFlag.objects.create(
            issue=self.other_issue,
            user=self.flagger,
            reason="Duplicate",
        )

        self.flag_list_url = reverse("admin-issue-flag-list")

    def create_issue(self, title, ward=None):
        return Issue.objects.create(
            user=self.reporter,
            category=self.category,
            ward=ward or self.ward,
            title=title,
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

    def review(self, flag, data, user=None):
        self.client.force_authenticate(user=user or self.district_admin)

        return self.client.patch(
            reverse("issue-flag-review", args=[flag.id]),
            data,
            format="json",
        )

    def set_visibility(self, issue, is_hidden, user=None):
        self.client.force_authenticate(user=user or self.district_admin)

        return self.client.patch(
            reverse("issue-visibility", args=[issue.id]),
            {"is_hidden": is_hidden},
            format="json",
        )

    # Flag reasons

    def test_flag_reason_must_be_a_fixed_choice(self):
        self.client.force_authenticate(user=self.reporter)

        response = self.client.post(
            reverse("issue-flag", args=[self.other_issue.id]),
            {"reason": "I do not like it"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("reason", response.data)

    def test_flag_accepts_each_reason_with_optional_details(self):
        for index, reason in enumerate(
            ["Inappropriate", "Fake", "Duplicate", "Misleading"]
        ):
            issue = self.create_issue(f"Issue {index}")
            self.client.force_authenticate(user=self.flagger)

            response = self.client.post(
                reverse("issue-flag", args=[issue.id]),
                {"reason": reason},
                format="json",
            )

            self.assertEqual(response.status_code, status.HTTP_201_CREATED)
            self.assertEqual(response.data["reason"], reason)
            self.assertEqual(response.data["details"], "")

    # Flag list

    def test_district_admin_sees_flags_in_own_district(self):
        self.client.force_authenticate(user=self.district_admin)

        response = self.client.get(self.flag_list_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            {flag["id"] for flag in response.data["results"]},
            {self.flag.id, self.second_flag.id},
        )

    def test_superadmin_sees_all_flags(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.get(self.flag_list_url)

        self.assertEqual(response.data["count"], 3)

    def test_flag_list_includes_issue_flagger_and_details(self):
        self.client.force_authenticate(user=self.district_admin)

        response = self.client.get(self.flag_list_url, {"reason": "Fake"})
        flag = response.data["results"][0]

        self.assertEqual(flag["issue"]["id"], self.issue.id)
        self.assertEqual(flag["issue"]["title"], self.issue.title)
        self.assertFalse(flag["issue"]["is_hidden"])
        self.assertEqual(flag["flagged_by"]["id"], self.flagger.id)
        self.assertEqual(flag["details"], "There is no pothole here.")
        self.assertEqual(flag["status"], "Pending")
        self.assertIsNone(flag["reviewed_by"])

    def test_flag_list_filters_by_status_and_rejects_invalid_values(self):
        self.review(self.flag, {"status": "Dismissed"})
        self.client.force_authenticate(user=self.district_admin)

        pending = self.client.get(self.flag_list_url, {"status": "Pending"})

        self.assertEqual(
            [flag["id"] for flag in pending.data["results"]],
            [self.second_flag.id],
        )

        for params in [{"status": "Open"}, {"reason": "Spam"}]:
            response = self.client.get(self.flag_list_url, params)
            self.assertEqual(
                response.status_code,
                status.HTTP_400_BAD_REQUEST,
            )

    def test_staff_and_residents_cannot_view_flags(self):
        for user in [self.staff, self.reporter]:
            self.client.force_authenticate(user=user)
            response = self.client.get(self.flag_list_url)
            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    # Reviewing flags

    def test_admin_can_dismiss_flag(self):
        response = self.review(
            self.flag,
            {"status": "Dismissed", "notes": "The pothole exists."},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], "Dismissed")
        self.assertEqual(
            response.data["reviewed_by"]["id"],
            self.district_admin.id,
        )

        self.flag.refresh_from_db()
        self.assertEqual(self.flag.review_notes, "The pothole exists.")
        self.assertIsNotNone(self.flag.reviewed_at)

        self.issue.refresh_from_db()
        self.assertFalse(self.issue.is_hidden)

        self.second_flag.refresh_from_db()
        self.assertEqual(self.second_flag.status, "Pending")

    def test_reviewing_flag_without_hiding_keeps_issue_public(self):
        response = self.review(self.flag, {"status": "Reviewed"})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.issue.refresh_from_db()
        self.assertFalse(self.issue.is_hidden)

    def test_reviewing_flag_can_hide_issue_and_settle_other_flags(self):
        response = self.review(
            self.flag,
            {"status": "Reviewed", "hide_issue": True, "notes": "Fake."},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data["issue"]["is_hidden"])

        self.issue.refresh_from_db()
        self.assertTrue(self.issue.is_hidden)

        self.second_flag.refresh_from_db()
        self.assertEqual(self.second_flag.status, "Reviewed")
        self.assertEqual(self.second_flag.reviewed_by, self.district_admin)

        notification = IssueNotification.objects.get(recipient=self.reporter)
        self.assertIn("hidden from public view", notification.message)

    def test_dismissed_flag_cannot_hide_issue(self):
        response = self.review(
            self.flag,
            {"status": "Dismissed", "hide_issue": True},
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.flag.refresh_from_db()
        self.assertEqual(self.flag.status, "Pending")

    def test_flag_cannot_be_reviewed_twice_or_set_to_pending(self):
        self.review(self.flag, {"status": "Dismissed"})

        repeated = self.review(self.flag, {"status": "Reviewed"})
        pending = self.review(self.second_flag, {"status": "Pending"})

        self.assertEqual(repeated.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(pending.status_code, status.HTTP_400_BAD_REQUEST)

    def test_district_admin_cannot_review_flags_outside_district(self):
        response = self.review(
            self.flag,
            {"status": "Dismissed"},
            user=self.other_district_admin,
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.flag.refresh_from_db()
        self.assertEqual(self.flag.status, "Pending")

    def test_superadmin_can_review_any_flag(self):
        response = self.review(
            self.other_flag,
            {"status": "Dismissed"},
            user=self.superadmin,
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_staff_cannot_review_flags_and_missing_flag_returns_404(self):
        response = self.review(self.flag, {"status": "Dismissed"}, user=self.staff)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.superadmin)
        response = self.client.patch(
            reverse("issue-flag-review", args=[99999]),
            {"status": "Dismissed"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    # Hidden issues

    def test_hidden_issue_is_removed_from_public_views(self):
        IssueSubscription.objects.create(issue=self.issue, user=self.flagger)
        self.set_visibility(self.issue, True)

        self.client.force_authenticate(user=None)

        list_ids = {
            issue["id"]
            for issue in self.client.get(reverse("issue-list")).data["results"]
        }
        map_ids = {
            issue["id"]
            for issue in self.client.get(reverse("issue-map")).data["results"]
        }
        detail = self.client.get(reverse("issue-detail", args=[self.issue.id]))

        self.assertNotIn(self.issue.id, list_ids)
        self.assertNotIn(self.issue.id, map_ids)
        self.assertEqual(detail.status_code, status.HTTP_404_NOT_FOUND)

        self.client.force_authenticate(user=self.flagger)
        following = self.client.get(reverse("followed-issue-list"))
        self.assertEqual(following.data["count"], 0)

    def test_hidden_issue_is_not_suggested_as_duplicate(self):
        visible_issue = self.create_issue("Visible pothole")
        self.set_visibility(self.issue, True)

        self.client.force_authenticate(user=self.flagger)
        response = self.client.post(
            reverse("issue-duplicate-check"),
            {
                "category": self.category.id,
                "latitude": 27.7172,
                "longitude": 85.3240,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        duplicate_ids = [
            match["issue"]["id"]
            for match in response.data["possible_duplicates"]
        ]

        self.assertIn(visible_issue.id, duplicate_ids)
        self.assertNotIn(self.issue.id, duplicate_ids)

    def test_reporter_and_responsible_staff_can_still_view_hidden_issue(self):
        self.set_visibility(self.issue, True)

        for user in [self.reporter, self.staff, self.district_admin]:
            self.client.force_authenticate(user=user)
            response = self.client.get(
                reverse("issue-detail", args=[self.issue.id])
            )

            self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.client.force_authenticate(user=self.reporter)
        mine = self.client.get(reverse("my-issue-list")).data["results"]
        hidden_by_id = {issue["id"]: issue["is_hidden"] for issue in mine}

        self.assertTrue(hidden_by_id[self.issue.id])
        self.assertFalse(hidden_by_id[self.other_issue.id])

    def test_admin_can_restore_hidden_issue(self):
        self.set_visibility(self.issue, True)

        response = self.set_visibility(self.issue, False)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, {"id": self.issue.id, "is_hidden": False})

        self.client.force_authenticate(user=None)
        detail = self.client.get(reverse("issue-detail", args=[self.issue.id]))
        self.assertEqual(detail.status_code, status.HTTP_200_OK)

        latest = IssueNotification.objects.filter(
            recipient=self.reporter
        ).order_by("-id").first()
        self.assertIn("visible to the public again", latest.message)

    def test_visibility_rejects_unchanged_value_and_other_districts(self):
        unchanged = self.set_visibility(self.issue, False)
        other_district = self.set_visibility(
            self.issue,
            True,
            user=self.other_district_admin,
        )
        staff = self.set_visibility(self.issue, True, user=self.staff)

        self.assertEqual(unchanged.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(other_district.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(staff.status_code, status.HTTP_403_FORBIDDEN)

        self.issue.refresh_from_db()
        self.assertFalse(self.issue.is_hidden)

    def test_admin_issue_list_filters_hidden_and_flagged(self):
        clean_issue = self.create_issue("Clean issue")
        self.set_visibility(self.issue, True)

        self.client.force_authenticate(user=self.district_admin)
        list_url = reverse("admin-issue-list")

        hidden = self.client.get(list_url, {"hidden": "true"})
        flagged = self.client.get(list_url, {"flagged": "true"})
        not_flagged = self.client.get(list_url, {"flagged": "false"})
        invalid = self.client.get(list_url, {"hidden": "maybe"})

        def ids(response):
            return {issue["id"] for issue in response.data["results"]}

        self.assertEqual(ids(hidden), {self.issue.id})
        self.assertTrue(hidden.data["results"][0]["is_hidden"])
        self.assertEqual(ids(flagged), {self.issue.id})
        self.assertEqual(ids(not_flagged), {clean_issue.id})
        self.assertEqual(invalid.status_code, status.HTTP_400_BAD_REQUEST)


class IssueFlagReasonMigrationTests(APITestCase):

    def test_free_text_reasons_are_converted_and_kept_in_details(self):
        import importlib

        from django.apps import apps as django_apps

        migration = importlib.import_module(
            "apps.issues.migrations.0015_convert_flag_reasons_to_choices"
        )

        role = Role.objects.get(role_name="Registered User")
        reporter = User.objects.create_user(
            username="migrationreporter",
            email="migrationreporter@example.com",
            password="TestPassword123!",
            full_name="Migration Reporter",
            role=role,
        )
        flagger = User.objects.create_user(
            username="migrationflagger",
            email="migrationflagger@example.com",
            password="TestPassword123!",
            full_name="Migration Flagger",
            role=role,
        )
        district = District.objects.create(district_name="Test District")
        municipality = Municipality.objects.create(
            district=district,
            municipality_name="Test Municipality",
        )
        ward = Ward.objects.create(municipality=municipality, ward_number=1)
        category = Category.objects.create(
            category_name_en="Road Damage",
            category_name_ne="सडक क्षति",
            description_en="Damaged roads",
            description_ne="क्षतिग्रस्त सडक",
            is_active=True,
        )

        def create_issue(title):
            return Issue.objects.create(
                user=reporter,
                category=category,
                ward=ward,
                title=title,
                description="Test description",
                latitude=27.7172,
                longitude=85.3240,
            )

        matching = IssueFlag.objects.create(
            issue=create_issue("First"),
            user=flagger,
            reason="fake",
        )
        free_text = IssueFlag.objects.create(
            issue=create_issue("Second"),
            user=flagger,
            reason="Spam content",
        )

        migration.convert_flag_reasons(django_apps, None)

        matching.refresh_from_db()
        free_text.refresh_from_db()

        self.assertEqual(matching.reason, "Fake")
        self.assertEqual(matching.details, "")
        self.assertEqual(free_text.reason, "Inappropriate")
        self.assertEqual(free_text.details, "Spam content")


class IssueCommentModerationTests(APITestCase):

    def setUp(self):
        registered_role = Role.objects.get(role_name="Registered User")
        staff_role = Role.objects.get(role_name="Municipality Staff")
        admin_role = Role.objects.get(role_name="District Admin")
        superadmin_role = Role.objects.get(role_name="Superadmin")

        self.district = District.objects.create(district_name="Test District")
        self.municipality = Municipality.objects.create(
            district=self.district,
            municipality_name="Test Municipality",
        )
        self.ward = Ward.objects.create(
            municipality=self.municipality,
            ward_number=1,
        )
        self.other_district = District.objects.create(
            district_name="Other District"
        )

        self.category = Category.objects.create(
            category_name_en="Road Damage",
            category_name_ne="सडक क्षति",
            description_en="Damaged roads",
            description_ne="क्षतिग्रस्त सडक",
            is_active=True,
        )

        def create_user(username, role, **extra):
            return User.objects.create_user(
                username=username,
                email=f"{username}@example.com",
                password="TestPassword123!",
                full_name=username.title(),
                role=role,
                **extra,
            )

        self.reporter = create_user("commentreporter", registered_role)
        self.commenter = create_user("commenter", registered_role)
        self.resident = create_user("commentresident", registered_role)
        self.staff = create_user(
            "commentstaff",
            staff_role,
            municipality=self.municipality,
            district=self.district,
        )
        self.district_admin = create_user(
            "commentadmin",
            admin_role,
            district=self.district,
        )
        self.other_district_admin = create_user(
            "commentotheradmin",
            admin_role,
            district=self.other_district,
        )
        self.superadmin = create_user("commentsuper", superadmin_role)

        self.issue = Issue.objects.create(
            user=self.reporter,
            category=self.category,
            ward=self.ward,
            title="Pothole on Main Road",
            description="There is a large pothole.",
            latitude=27.7172,
            longitude=85.3240,
        )

        self.comment = IssueComment.objects.create(
            issue=self.issue,
            user=self.commenter,
            content="Offensive comment",
        )
        self.kept_comment = IssueComment.objects.create(
            issue=self.issue,
            user=self.resident,
            content="Helpful comment",
        )

        self.comments_url = reverse(
            "issue-comment-list-create",
            args=[self.issue.id],
        )

    def remove(self, comment, data=None, user=None):
        self.client.force_authenticate(user=user or self.district_admin)

        return self.client.post(
            reverse("issue-comment-remove", args=[comment.id]),
            data or {},
            format="json",
        )

    def hide_issue(self):
        self.issue.is_hidden = True
        self.issue.save(update_fields=["is_hidden"])

    # Removing comments

    def test_admin_can_remove_comment_with_reason(self):
        response = self.remove(self.comment, {"reason": "Offensive language."})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data["is_removed"])
        self.assertEqual(response.data["removal_reason"], "Offensive language.")

        self.comment.refresh_from_db()
        self.assertTrue(self.comment.is_removed)
        self.assertEqual(self.comment.removed_by, self.district_admin)
        self.assertIsNotNone(self.comment.removed_at)
        self.assertEqual(self.comment.content, "Offensive comment")

    def test_removed_comment_is_hidden_from_public_thread(self):
        self.remove(self.comment)

        self.client.force_authenticate(user=None)
        response = self.client.get(self.comments_url)

        self.assertEqual(
            [comment["id"] for comment in response.data["results"]],
            [self.kept_comment.id],
        )

    def test_author_is_notified_with_reason(self):
        self.remove(self.comment, {"reason": "Offensive language."})

        notification = IssueNotification.objects.get(recipient=self.commenter)

        self.assertIn("removed by a moderator", notification.message)
        self.assertIn("Reason: Offensive language.", notification.message)

    def test_long_removal_reason_fits_notification(self):
        self.remove(self.comment, {"reason": "x" * 400})

        notification = IssueNotification.objects.get(recipient=self.commenter)

        self.assertLessEqual(len(notification.message), 255)
        self.assertTrue(notification.message.endswith("..."))

    def test_author_cannot_edit_or_delete_removed_comment(self):
        self.remove(self.comment)

        self.client.force_authenticate(user=self.commenter)
        url = reverse("issue-comment-detail", args=[self.comment.id])

        edit = self.client.patch(url, {"content": "Edited"}, format="json")
        delete = self.client.delete(url)

        self.assertEqual(edit.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(delete.status_code, status.HTTP_404_NOT_FOUND)
        self.assertTrue(IssueComment.objects.filter(pk=self.comment.pk).exists())

    def test_comment_cannot_be_removed_twice(self):
        self.remove(self.comment)

        response = self.remove(self.comment)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_superadmin_can_remove_any_comment(self):
        response = self.remove(self.comment, user=self.superadmin)

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_district_admin_cannot_remove_comments_outside_district(self):
        response = self.remove(self.comment, user=self.other_district_admin)

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.comment.refresh_from_db()
        self.assertFalse(self.comment.is_removed)

    def test_staff_and_residents_cannot_remove_comments(self):
        for user in [self.staff, self.reporter]:
            response = self.remove(self.comment, user=user)
            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        self.comment.refresh_from_db()
        self.assertFalse(self.comment.is_removed)

    def test_removing_missing_comment_returns_404(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.post(
            reverse("issue-comment-remove", args=[99999]),
            {},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    # Hidden issues

    def test_hidden_issue_comments_are_not_public(self):
        self.hide_issue()

        for user in [None, self.resident]:
            self.client.force_authenticate(user=user)
            response = self.client.get(self.comments_url)
            self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

        for user in [self.reporter, self.district_admin]:
            self.client.force_authenticate(user=user)
            response = self.client.get(self.comments_url)
            self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_hidden_issue_rejects_new_interactions(self):
        self.hide_issue()
        self.client.force_authenticate(user=self.resident)

        requests = [
            ("issue-vote", {}),
            ("issue-comment-list-create", {"content": "Hello"}),
            ("issue-flag", {"reason": "Fake"}),
            ("issue-subscribe", {}),
        ]

        for url_name, data in requests:
            response = self.client.post(
                reverse(url_name, args=[self.issue.id]),
                data,
                format="json",
            )

            self.assertEqual(
                response.status_code,
                status.HTTP_404_NOT_FOUND,
                url_name,
            )

        self.assertFalse(IssueVote.objects.filter(issue=self.issue).exists())
        self.assertFalse(IssueFlag.objects.filter(issue=self.issue).exists())
        self.assertFalse(
            IssueSubscription.objects.filter(issue=self.issue).exists()
        )

    def test_reporter_cannot_comment_on_own_hidden_issue(self):
        self.hide_issue()
        self.client.force_authenticate(user=self.reporter)

        response = self.client.post(
            self.comments_url,
            {"content": "Why was this hidden?"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("hidden", response.data["detail"])

    def test_visible_issue_interactions_still_work(self):
        self.client.force_authenticate(user=self.resident)

        vote = self.client.post(reverse("issue-vote", args=[self.issue.id]))
        comment = self.client.post(
            self.comments_url,
            {"content": "Same here."},
            format="json",
        )

        self.assertEqual(vote.status_code, status.HTTP_201_CREATED)
        self.assertEqual(comment.status_code, status.HTTP_201_CREATED)


class IssueDownvoteTests(APITestCase):

    def setUp(self):
        registered_role = Role.objects.get(role_name="Registered User")

        district = District.objects.create(district_name="Test District")
        municipality = Municipality.objects.create(
            district=district,
            municipality_name="Test Municipality",
        )
        self.ward = Ward.objects.create(municipality=municipality, ward_number=1)

        self.category = Category.objects.create(
            category_name_en="Road Damage",
            category_name_ne="सडक क्षति",
            description_en="Damaged roads",
            description_ne="क्षतिग्रस्त सडक",
            is_active=True,
        )

        def create_user(username):
            return User.objects.create_user(
                username=username,
                email=f"{username}@example.com",
                password="TestPassword123!",
                full_name=username.title(),
                role=registered_role,
            )

        self.reporter = create_user("votereporter")
        self.voter = create_user("voter")
        self.second_voter = create_user("voter2")
        self.third_voter = create_user("voter3")

        self.issue = self.create_issue("Pothole on Main Road")
        self.vote_url = reverse("issue-vote", args=[self.issue.id])
        self.unvote_url = reverse("issue-unvote", args=[self.issue.id])
        self.detail_url = reverse("issue-detail", args=[self.issue.id])

    def create_issue(self, title):
        return Issue.objects.create(
            user=self.reporter,
            category=self.category,
            ward=self.ward,
            title=title,
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

    def vote(self, user, data=None):
        self.client.force_authenticate(user=user)
        return self.client.post(self.vote_url, data or {}, format="json")

    def test_vote_without_type_is_an_upvote(self):
        response = self.vote(self.voter)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["vote_type"], "Up")
        self.assertEqual(response.data["upvote_count"], 1)
        self.assertEqual(response.data["downvote_count"], 0)
        self.assertEqual(
            IssueVote.objects.get(issue=self.issue, user=self.voter).vote_type,
            "Up",
        )

    def test_user_can_downvote(self):
        response = self.vote(self.voter, {"vote_type": "Down"})

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["detail"], "Issue downvoted successfully.")
        self.assertEqual(response.data["upvote_count"], 0)
        self.assertEqual(response.data["downvote_count"], 1)

    def test_repeating_same_vote_is_rejected(self):
        self.vote(self.voter, {"vote_type": "Down"})

        response = self.vote(self.voter, {"vote_type": "Down"})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("already downvoted", response.data["detail"])
        self.assertEqual(IssueVote.objects.count(), 1)

    def test_user_can_switch_between_upvote_and_downvote(self):
        self.vote(self.voter, {"vote_type": "Up"})

        to_down = self.vote(self.voter, {"vote_type": "Down"})

        self.assertEqual(to_down.status_code, status.HTTP_200_OK)
        self.assertEqual(to_down.data["upvote_count"], 0)
        self.assertEqual(to_down.data["downvote_count"], 1)

        to_up = self.vote(self.voter, {"vote_type": "Up"})

        self.assertEqual(to_up.status_code, status.HTTP_200_OK)
        self.assertEqual(to_up.data["upvote_count"], 1)
        self.assertEqual(IssueVote.objects.count(), 1)

    def test_user_can_remove_downvote(self):
        self.vote(self.voter, {"vote_type": "Down"})

        response = self.client.delete(self.unvote_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(IssueVote.objects.exists())

    def test_invalid_vote_type_is_rejected(self):
        response = self.vote(self.voter, {"vote_type": "Sideways"})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("vote_type", response.data)
        self.assertFalse(IssueVote.objects.exists())

    def test_issue_responses_show_separate_counts(self):
        self.vote(self.voter, {"vote_type": "Up"})
        self.vote(self.second_voter, {"vote_type": "Up"})
        self.vote(self.third_voter, {"vote_type": "Down"})

        self.client.force_authenticate(user=None)

        detail = self.client.get(self.detail_url)
        listed = self.client.get(reverse("issue-list")).data["results"][0]

        for data in [detail.data, listed]:
            self.assertEqual(data["upvote_count"], 2)
            self.assertEqual(data["downvote_count"], 1)
            self.assertNotIn("vote_count", data)

    def test_detail_shows_requesting_users_vote(self):
        self.vote(self.voter, {"vote_type": "Down"})

        self.client.force_authenticate(user=self.voter)
        voted = self.client.get(self.detail_url)

        self.client.force_authenticate(user=self.second_voter)
        not_voted = self.client.get(self.detail_url)

        self.client.force_authenticate(user=None)
        guest = self.client.get(self.detail_url)

        self.assertEqual(voted.data["user_vote"], "Down")
        self.assertIsNone(not_voted.data["user_vote"])
        self.assertIsNone(guest.data["user_vote"])

    def test_most_upvoted_sort_ignores_downvotes(self):
        downvoted_issue = self.create_issue("Downvoted issue")

        IssueVote.objects.create(issue=self.issue, user=self.voter)
        for user in [self.voter, self.second_voter, self.third_voter]:
            IssueVote.objects.create(
                issue=downvoted_issue,
                user=user,
                vote_type="Down",
            )

        response = self.client.get(
            reverse("issue-list"),
            {"sort": "most_upvoted"},
        )

        self.assertEqual(response.data["results"][0]["id"], self.issue.id)
        self.assertEqual(response.data["results"][1]["id"], downvoted_issue.id)

    def test_guest_cannot_vote(self):
        self.client.force_authenticate(user=None)

        response = self.client.post(
            self.vote_url,
            {"vote_type": "Down"},
            format="json",
        )

        self.assertIn(
            response.status_code,
            [status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN],
        )


class IssueHeatmapTests(APITestCase):

    def setUp(self):
        registered_role = Role.objects.get(role_name="Registered User")

        self.reporter = User.objects.create_user(
            username="heatmapreporter",
            email="heatmapreporter@example.com",
            password="TestPassword123!",
            full_name="Heatmap Reporter",
            role=registered_role,
        )

        self.district = District.objects.create(district_name="Test District")
        municipality = Municipality.objects.create(
            district=self.district,
            municipality_name="Test Municipality",
        )
        self.ward = Ward.objects.create(municipality=municipality, ward_number=1)

        other_district = District.objects.create(district_name="Other District")
        other_municipality = Municipality.objects.create(
            district=other_district,
            municipality_name="Other Municipality",
        )
        self.other_ward = Ward.objects.create(
            municipality=other_municipality,
            ward_number=1,
        )

        def create_category(name):
            return Category.objects.create(
                category_name_en=name,
                category_name_ne=name,
                description_en=name,
                description_ne=name,
                is_active=True,
            )

        self.road = create_category("Road Damage")
        self.waste = create_category("Waste")

        # Two issues about 100 m apart share a 2-decimal cell (27.72, 85.32).
        self.first = self.create_issue(27.7172, 85.3240)
        self.second = self.create_issue(27.7181, 85.3238)
        # A separate cell (27.67, 85.32) in another district and category.
        self.third = self.create_issue(
            27.6702,
            85.3201,
            category=self.waste,
            ward=self.other_ward,
            status="Resolved",
        )

        self.url = reverse("issue-heatmap")

    def create_issue(self, latitude, longitude, category=None, ward=None,
                     **extra):
        return Issue.objects.create(
            user=self.reporter,
            category=category or self.road,
            ward=ward or self.ward,
            title="Heatmap issue",
            description="Test description",
            latitude=latitude,
            longitude=longitude,
            **extra,
        )

    def cells(self, response):
        return {
            (point["latitude"], point["longitude"]): point["count"]
            for point in response.data["points"]
        }

    def test_nearby_issues_are_grouped_into_cells(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["precision"], 2)
        self.assertEqual(
            self.cells(response),
            {(27.72, 85.32): 2, (27.67, 85.32): 1},
        )
        self.assertEqual(response.data["total_issues"], 3)
        self.assertEqual(response.data["max_count"], 2)
        self.assertEqual(response.data["points"][0]["count"], 2)

    def test_precision_controls_cell_size(self):
        coarse = self.client.get(self.url, {"precision": "1"})

        self.assertEqual(self.cells(coarse), {(27.7, 85.3): 3})

    def test_cells_are_never_finer_than_public_locations(self):
        # About 110 m cells would show a lone issue far more precisely
        # than the 2 decimal (about 1 km) public location.
        response = self.client.get(self.url, {"precision": "3"})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_exact_coordinates_are_never_returned(self):
        response = self.client.get(self.url)

        for point in response.data["points"]:
            self.assertEqual(point["latitude"], round(point["latitude"], 2))
            self.assertEqual(point["longitude"], round(point["longitude"], 2))
            self.assertEqual(set(point), {"latitude", "longitude", "count"})

    def test_hidden_issues_are_excluded(self):
        self.second.is_hidden = True
        self.second.save(update_fields=["is_hidden"])

        response = self.client.get(self.url)

        self.assertEqual(self.cells(response)[(27.72, 85.32)], 1)
        self.assertEqual(response.data["total_issues"], 2)

    def test_category_status_and_area_filters(self):
        by_category = self.client.get(self.url, {"category": self.waste.id})
        by_status = self.client.get(self.url, {"status": "Submitted"})
        by_district = self.client.get(self.url, {"district": self.district.id})

        self.assertEqual(self.cells(by_category), {(27.67, 85.32): 1})
        self.assertEqual(self.cells(by_status), {(27.72, 85.32): 2})
        self.assertEqual(self.cells(by_district), {(27.72, 85.32): 2})

    def test_date_range_filter(self):
        Issue.objects.filter(pk=self.first.pk).update(
            created_at=timezone.now() - timedelta(days=30)
        )
        today = timezone.localdate()

        recent = self.client.get(
            self.url,
            {"date_from": (today - timedelta(days=7)).isoformat()},
        )
        older = self.client.get(
            self.url,
            {"date_to": (today - timedelta(days=20)).isoformat()},
        )

        self.assertEqual(recent.data["total_issues"], 2)
        self.assertEqual(older.data["total_issues"], 1)

    def test_map_supports_date_range_filter(self):
        Issue.objects.filter(pk=self.first.pk).update(
            created_at=timezone.now() - timedelta(days=30)
        )
        date_from = (timezone.localdate() - timedelta(days=7)).isoformat()

        response = self.client.get(reverse("issue-map"), {"date_from": date_from})

        result_ids = {issue["id"] for issue in response.data["results"]}
        self.assertEqual(result_ids, {self.second.id, self.third.id})

    def test_map_bounds_filter_applies_to_heatmap(self):
        response = self.client.get(
            self.url,
            {
                "min_lat": "27.70",
                "max_lat": "27.75",
                "min_lng": "85.30",
                "max_lng": "85.35",
            },
        )

        self.assertEqual(self.cells(response), {(27.72, 85.32): 2})

    def test_invalid_parameters_are_rejected(self):
        for params in [
            {"precision": "0"},
            {"precision": "3"},
            {"precision": "4"},
            {"precision": "abc"},
            {"date_from": "24-12-2026"},
            {"date_from": "2026-12-24", "date_to": "2026-12-01"},
            {"status": "Unknown"},
            {"min_lat": "27.7"},
        ]:
            response = self.client.get(self.url, params)

            self.assertEqual(
                response.status_code,
                status.HTTP_400_BAD_REQUEST,
                params,
            )

    def test_empty_result(self):
        Issue.objects.all().delete()

        response = self.client.get(self.url)

        self.assertEqual(response.data["points"], [])
        self.assertEqual(response.data["total_issues"], 0)
        self.assertEqual(response.data["max_count"], 0)


class IssueLocationValidationTests(APITestCase):

    def setUp(self):
        self.reporter = User.objects.create_user(
            username="locationreporter",
            email="locationreporter@example.com",
            password="TestPassword123!",
            full_name="Location Reporter",
            role=Role.objects.get(role_name="Registered User"),
        )

        district = District.objects.create(district_name="Test District")
        municipality = Municipality.objects.create(
            district=district,
            municipality_name="Test Municipality",
        )
        self.ward = Ward.objects.create(municipality=municipality, ward_number=1)

        self.category = Category.objects.create(
            category_name_en="Road Damage",
            category_name_ne="सडक क्षति",
            description_en="Damaged roads",
            description_ne="क्षतिग्रस्त सडक",
            is_active=True,
        )

        self.client.force_authenticate(user=self.reporter)

    def create(self, latitude, longitude):
        return self.client.post(
            reverse("issue-create"),
            {
                "category": self.category.id,
                "ward": self.ward.id,
                "title": "Location test",
                "description": "Testing the location check.",
                "latitude": latitude,
                "longitude": longitude,
            },
            format="json",
        )

    def create_existing_issue(self):
        return Issue.objects.create(
            user=self.reporter,
            category=self.category,
            ward=self.ward,
            title="Existing issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )

    def test_locations_across_the_valley_are_accepted(self):
        valley_locations = {
            "Kathmandu": (27.7172, 85.3240),
            "Patan, Lalitpur": (27.6727, 85.3250),
            "Bhaktapur": (27.6722, 85.4280),
            "Kirtipur": (27.6780, 85.2770),
            "Budhanilkantha": (27.7766, 85.3620),
            "Southern Lalitpur": (27.4300, 85.3600),
        }

        for name, (latitude, longitude) in valley_locations.items():
            response = self.create(latitude, longitude)

            self.assertEqual(
                response.status_code,
                status.HTTP_201_CREATED,
                name,
            )

    def test_locations_outside_the_valley_are_rejected(self):
        outside_locations = {
            "Pokhara": (28.2096, 83.9856),
            "Hetauda": (27.4280, 85.0322),
            "Nuwakot": (27.9200, 85.1600),
            "Far east": (27.7000, 85.7000),
        }

        for name, (latitude, longitude) in outside_locations.items():
            response = self.create(latitude, longitude)

            self.assertEqual(
                response.status_code,
                status.HTTP_400_BAD_REQUEST,
                name,
            )
            self.assertIn("Kathmandu Valley", str(response.data["location"]))

        self.assertFalse(Issue.objects.exists())

    def test_boundary_values_are_accepted(self):
        response = self.create(27.35, 85.15)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_editing_location_outside_the_valley_is_rejected(self):
        issue = self.create_existing_issue()

        response = self.client.patch(
            reverse("issue-edit-delete", args=[issue.id]),
            {"latitude": 28.2096, "longitude": 83.9856},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        issue.refresh_from_db()
        self.assertEqual(float(issue.latitude), 27.7172)

    def test_editing_one_coordinate_is_checked_with_the_existing_one(self):
        issue = self.create_existing_issue()
        url = reverse("issue-edit-delete", args=[issue.id])

        outside = self.client.patch(url, {"longitude": 83.9856}, format="json")
        inside = self.client.patch(url, {"latitude": 27.6727}, format="json")

        self.assertEqual(outside.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(inside.status_code, status.HTTP_200_OK)

    def test_editing_other_fields_does_not_require_location(self):
        issue = self.create_existing_issue()

        response = self.client.patch(
            reverse("issue-edit-delete", args=[issue.id]),
            {"title": "Updated title"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    @override_settings(ISSUE_LOCATION_BOUNDS={
        "min_latitude": 27.70,
        "max_latitude": 27.75,
        "min_longitude": 85.30,
        "max_longitude": 85.35,
    })
    def test_bounds_can_be_configured_in_settings(self):
        inside = self.create(27.7172, 85.3240)
        outside = self.create(27.6722, 85.4280)

        self.assertEqual(inside.status_code, status.HTTP_201_CREATED)
        self.assertEqual(outside.status_code, status.HTTP_400_BAD_REQUEST)


class DashboardResolutionStatsTests(APITestCase):

    def setUp(self):
        registered_role = Role.objects.get(role_name="Registered User")
        staff_role = Role.objects.get(role_name="Municipality Staff")
        admin_role = Role.objects.get(role_name="District Admin")
        superadmin_role = Role.objects.get(role_name="Superadmin")

        self.district = District.objects.create(district_name="Test District")
        self.municipality = Municipality.objects.create(
            district=self.district,
            municipality_name="Alpha Municipality",
        )
        self.ward = Ward.objects.create(
            municipality=self.municipality,
            ward_number=1,
        )
        self.second_municipality = Municipality.objects.create(
            district=self.district,
            municipality_name="Beta Municipality",
        )
        self.second_ward = Ward.objects.create(
            municipality=self.second_municipality,
            ward_number=1,
        )

        other_district = District.objects.create(district_name="Other District")
        other_municipality = Municipality.objects.create(
            district=other_district,
            municipality_name="Other Municipality",
        )
        self.other_ward = Ward.objects.create(
            municipality=other_municipality,
            ward_number=1,
        )

        def create_category(name):
            return Category.objects.create(
                category_name_en=name,
                category_name_ne=f"{name} NE",
                description_en=name,
                description_ne=name,
                is_active=True,
            )

        self.road = create_category("Road Damage")
        self.waste = create_category("Waste")

        def create_user(username, role, **extra):
            return User.objects.create_user(
                username=username,
                email=f"{username}@example.com",
                password="TestPassword123!",
                full_name=username,
                role=role,
                **extra,
            )

        self.reporter = create_user("statsreporter", registered_role)
        self.staff = create_user(
            "statsstaff",
            staff_role,
            municipality=self.municipality,
            district=self.district,
        )
        self.district_admin = create_user(
            "statsadmin",
            admin_role,
            district=self.district,
        )
        self.superadmin = create_user("statssuper", superadmin_role)

        now = timezone.now()

        # Resolved after 24 hours.
        self.fast = self.create_issue(
            "Fast fix",
            created_at=now - timedelta(days=5),
            resolved_after=timedelta(hours=24),
        )
        # Closed after 72 hours.
        self.slow = self.create_issue(
            "Slow fix",
            created_at=now - timedelta(days=10),
            resolved_after=timedelta(hours=72),
            status="Closed",
        )
        # Open for 40 days.
        self.oldest_open = self.create_issue(
            "Oldest open",
            created_at=now - timedelta(days=40),
            status="In Progress",
            priority="High",
        )
        # Open for 10 days, in the second municipality and category.
        self.open_issue = self.create_issue(
            "Open waste issue",
            created_at=now - timedelta(days=10),
            category=self.waste,
            ward=self.second_ward,
        )
        # Another district, ignored by the District Admin.
        self.create_issue(
            "Other district",
            created_at=now - timedelta(days=2),
            ward=self.other_ward,
            resolved_after=timedelta(hours=2),
        )

        self.url = reverse("issue-dashboard")

    def create_issue(self, title, created_at, resolved_after=None,
                     status="Resolved", category=None, ward=None,
                     priority="Medium"):
        if resolved_after is None and status == "Resolved":
            status = "Submitted"

        issue = Issue.objects.create(
            user=self.reporter,
            category=category or self.road,
            ward=ward or self.ward,
            title=title,
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
            status=status,
            priority=priority,
        )
        Issue.objects.filter(pk=issue.pk).update(created_at=created_at)

        if resolved_after is not None:
            history = IssueStatusHistory.objects.create(
                issue=issue,
                previous_status="In Progress",
                new_status="Resolved",
                changed_by=self.staff,
            )
            IssueStatusHistory.objects.filter(pk=history.pk).update(
                created_at=created_at + resolved_after
            )

        issue.refresh_from_db()
        return issue

    def get_resolution(self, user, params=None):
        self.client.force_authenticate(user=user)
        response = self.client.get(self.url, params or {})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return response.data["resolution"]

    def test_district_admin_resolution_summary(self):
        resolution = self.get_resolution(self.district_admin)

        self.assertEqual(resolution["resolved_issues"], 2)
        self.assertEqual(resolution["open_issues"], 2)
        self.assertEqual(resolution["resolution_rate"], 50.0)
        self.assertEqual(resolution["timed_resolutions"], 2)
        self.assertEqual(resolution["average_resolution_hours"], 48.0)
        self.assertEqual(resolution["fastest_resolution_hours"], 24.0)
        self.assertEqual(resolution["slowest_resolution_hours"], 72.0)

    def test_open_issue_ages(self):
        resolution = self.get_resolution(self.district_admin)

        self.assertEqual(resolution["open_over_7_days"], 2)
        self.assertEqual(resolution["open_over_30_days"], 1)

        longest = resolution["longest_waiting"]

        self.assertEqual(
            [issue["id"] for issue in longest],
            [self.oldest_open.id, self.open_issue.id],
        )
        self.assertEqual(longest[0]["days_open"], 40)
        self.assertEqual(longest[0]["priority"], "High")
        self.assertEqual(longest[0]["status"], "In Progress")

    def test_breakdown_by_category(self):
        by_category = {
            row["category__category_name_en"]: row
            for row in self.get_resolution(self.district_admin)["by_category"]
        }

        road = by_category["Road Damage"]
        waste = by_category["Waste"]

        self.assertEqual(road["total_issues"], 3)
        self.assertEqual(road["resolved_issues"], 2)
        self.assertEqual(road["resolution_rate"], 66.7)
        self.assertEqual(road["average_resolution_hours"], 48.0)
        self.assertEqual(road["category__category_name_ne"], "Road Damage NE")
        self.assertEqual(waste["resolved_issues"], 0)
        self.assertEqual(waste["resolution_rate"], 0.0)
        self.assertIsNone(waste["average_resolution_hours"])

    def test_breakdown_by_category_follows_the_display_order(self):
        def names():
            return [
                row["category__category_name_en"]
                for row in self.get_resolution(self.district_admin)["by_category"]
            ]

        self.assertEqual(names(), ["Road Damage", "Waste"])

        # A catch-all such as "Others" is given a high number to come last.
        self.road.display_order = 100
        self.road.save()

        self.assertEqual(names(), ["Waste", "Road Damage"])

    def test_breakdown_by_municipality(self):
        rows = self.get_resolution(self.district_admin)["by_municipality"]

        self.assertEqual(
            [row["ward__municipality__municipality_name"] for row in rows],
            ["Alpha Municipality", "Beta Municipality"],
        )
        self.assertEqual(rows[0]["total_issues"], 3)
        self.assertEqual(rows[1]["total_issues"], 1)

    def test_staff_sees_only_own_municipality(self):
        resolution = self.get_resolution(self.staff)

        self.assertEqual(resolution["resolved_issues"], 2)
        self.assertEqual(resolution["open_issues"], 1)
        self.assertEqual(len(resolution["by_municipality"]), 1)

    def test_superadmin_sees_all_issues(self):
        resolution = self.get_resolution(self.superadmin)

        self.assertEqual(resolution["resolved_issues"], 3)
        self.assertEqual(resolution["timed_resolutions"], 3)
        self.assertEqual(resolution["fastest_resolution_hours"], 2.0)

    def test_latest_resolution_is_used_for_reopened_issues(self):
        later = IssueStatusHistory.objects.create(
            issue=self.fast,
            previous_status="In Progress",
            new_status="Resolved",
            changed_by=self.staff,
        )
        IssueStatusHistory.objects.filter(pk=later.pk).update(
            created_at=self.fast.created_at + timedelta(hours=48)
        )

        resolution = self.get_resolution(self.district_admin)

        self.assertEqual(resolution["fastest_resolution_hours"], 48.0)
        self.assertEqual(resolution["average_resolution_hours"], 60.0)

    def test_resolved_issue_without_history_counts_towards_rate_only(self):
        self.create_issue(
            "Imported resolved issue",
            created_at=timezone.now() - timedelta(days=3),
            status="Closed",
        )

        resolution = self.get_resolution(self.district_admin)

        self.assertEqual(resolution["resolved_issues"], 3)
        self.assertEqual(resolution["timed_resolutions"], 2)
        self.assertEqual(resolution["average_resolution_hours"], 48.0)

    def test_period_filter_applies_to_resolution_stats(self):
        start_date = (timezone.localdate() - timedelta(days=7)).isoformat()
        end_date = timezone.localdate().isoformat()

        resolution = self.get_resolution(
            self.district_admin,
            {"period": "custom", "start_date": start_date, "end_date": end_date},
        )

        self.assertEqual(resolution["resolved_issues"], 1)
        self.assertEqual(resolution["open_issues"], 0)
        self.assertEqual(resolution["average_resolution_hours"], 24.0)

    def test_empty_dashboard_has_no_rates_or_times(self):
        Issue.objects.all().delete()

        resolution = self.get_resolution(self.superadmin)

        self.assertIsNone(resolution["resolution_rate"])
        self.assertIsNone(resolution["average_resolution_hours"])
        self.assertEqual(resolution["longest_waiting"], [])
        self.assertEqual(resolution["by_category"], [])


class ExpiredCookiePublicAccessTests(APITestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username="cookieuser",
            email="cookieuser@example.com",
            password="TestPassword123!",
            full_name="Cookie User",
            role=Role.objects.get(role_name="Registered User"),
            email_verified_at=timezone.now(),
        )

        district = District.objects.create(district_name="Test District")
        municipality = Municipality.objects.create(
            district=district,
            municipality_name="Test Municipality",
        )
        ward = Ward.objects.create(municipality=municipality, ward_number=1)
        category = Category.objects.create(
            category_name_en="Road Damage",
            category_name_ne="सडक क्षति",
            description_en="Damaged roads",
            description_ne="क्षतिग्रस्त सडक",
            is_active=True,
        )

        self.issue = Issue.objects.create(
            user=self.user,
            category=category,
            ward=ward,
            title="Pothole on Main Road",
            description="There is a large pothole.",
            latitude=27.7172,
            longitude=85.3240,
        )

        self.public_urls = [
            reverse("issue-list"),
            reverse("issue-detail", args=[self.issue.id]),
            reverse("issue-map"),
            reverse("issue-heatmap"),
            reverse("issue-comment-list-create", args=[self.issue.id]),
            reverse("issue-status-history", args=[self.issue.id]),
        ]

    def set_access_cookie(self, token):
        self.client.cookies["access_token"] = str(token)

    def expired_token(self, user=None):
        from rest_framework_simplejwt.tokens import AccessToken

        token = AccessToken.for_user(user or self.user)
        token.set_exp(from_time=timezone.now() - timedelta(hours=1))
        return token

    def valid_token(self, user=None):
        from rest_framework_simplejwt.tokens import AccessToken

        return AccessToken.for_user(user or self.user)

    def test_expired_cookie_can_view_public_pages(self):
        self.set_access_cookie(self.expired_token())

        for url in self.public_urls:
            response = self.client.get(url)
            self.assertEqual(response.status_code, status.HTTP_200_OK, url)

    def test_malformed_cookie_can_view_public_pages(self):
        self.set_access_cookie("not-a-real-token")

        for url in self.public_urls:
            response = self.client.get(url)
            self.assertEqual(response.status_code, status.HTTP_200_OK, url)

    def test_expired_cookie_is_treated_as_guest(self):
        IssueVote.objects.create(issue=self.issue, user=self.user)
        self.set_access_cookie(self.expired_token())

        response = self.client.get(
            reverse("issue-detail", args=[self.issue.id])
        )

        self.assertIsNone(response.data["user_vote"])

    def test_token_for_deleted_user_is_treated_as_guest(self):
        other_user = User.objects.create_user(
            username="deletedcookieuser",
            email="deletedcookieuser@example.com",
            password="TestPassword123!",
            full_name="Deleted User",
            role=Role.objects.get(role_name="Registered User"),
            email_verified_at=timezone.now(),
        )
        token = self.valid_token(other_user)
        other_user.delete()

        self.set_access_cookie(token)
        response = self.client.get(reverse("issue-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_expired_cookie_on_protected_endpoint_reports_invalid_token(self):
        self.set_access_cookie(self.expired_token())

        response = self.client.get(reverse("user-profile"))

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(
            response.data["detail"],
            "Invalid or expired access token.",
        )
        self.assertEqual(response.data["detail"].code, "token_not_valid")

    def test_missing_cookie_on_protected_endpoint_reports_not_logged_in(self):
        response = self.client.get(reverse("user-profile"))

        self.assertIn(
            response.status_code,
            [status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN],
        )
        self.assertNotEqual(
            response.data["detail"],
            "Invalid or expired access token.",
        )

    def test_valid_cookie_still_authenticates(self):
        self.set_access_cookie(self.valid_token())

        profile = self.client.get(reverse("user-profile"))
        detail = self.client.get(reverse("issue-detail", args=[self.issue.id]))

        self.assertEqual(profile.status_code, status.HTTP_200_OK)
        self.assertEqual(profile.data["username"], "cookieuser")
        self.assertIn("user_vote", detail.data)


class AdminReopenRequestListTests(APITestCase):

    def setUp(self):
        registered_role = Role.objects.get(role_name="Registered User")
        staff_role = Role.objects.get(role_name="Municipality Staff")
        admin_role = Role.objects.get(role_name="District Admin")
        superadmin_role = Role.objects.get(role_name="Superadmin")

        district = District.objects.create(district_name="Reopen District")
        municipality = Municipality.objects.create(
            district=district,
            municipality_name="Reopen Municipality",
        )
        self.ward = Ward.objects.create(
            municipality=municipality,
            ward_number=1,
        )

        other_district = District.objects.create(
            district_name="Other Reopen District"
        )
        other_municipality = Municipality.objects.create(
            district=other_district,
            municipality_name="Other Reopen Municipality",
        )
        self.other_ward = Ward.objects.create(
            municipality=other_municipality,
            ward_number=1,
        )

        self.category = Category.objects.create(
            category_name_en="Street Lights",
            category_name_ne="सडक बत्ती",
            description_en="Broken street lights",
            description_ne="बिग्रेका सडक बत्ती",
            is_active=True,
        )

        def create_user(username, role, **extra):
            return User.objects.create_user(
                username=username,
                email=f"{username}@example.com",
                password="TestPassword123!",
                full_name=username.title(),
                role=role,
                **extra,
            )

        self.reporter = create_user("reopenreporter", registered_role)
        self.staff = create_user(
            "reopenstaff",
            staff_role,
            municipality=municipality,
            district=district,
        )
        self.district_admin = create_user(
            "reopenadmin",
            admin_role,
            district=district,
        )
        self.superadmin = create_user("reopensuper", superadmin_role)

        self.pending = self.create_request("Pending request issue")
        self.rejected = self.create_request(
            "Rejected request issue",
            status="Rejected",
            reviewed_by=self.district_admin,
            review_remarks="The light was repaired.",
            reviewed_at=timezone.now(),
        )
        self.other_district_request = self.create_request(
            "Other district issue",
            ward=self.other_ward,
        )

        self.url = reverse("admin-reopen-request-list")

    def create_request(self, title, ward=None, **extra):
        issue = Issue.objects.create(
            user=self.reporter,
            category=self.category,
            ward=ward or self.ward,
            title=title,
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
            status="Resolved",
        )

        return IssueReopenRequest.objects.create(
            issue=issue,
            user=self.reporter,
            reason="The problem came back.",
            **extra,
        )

    def get_ids(self, response):
        return {item["id"] for item in response.data["results"]}

    def test_district_admin_sees_only_requests_in_their_district(self):
        self.client.force_authenticate(user=self.district_admin)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            self.get_ids(response),
            {self.pending.id, self.rejected.id},
        )

    def test_superadmin_sees_all_requests(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 3)

    def test_status_filter_returns_pending_requests(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.get(self.url, {"status": "Pending"})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            self.get_ids(response),
            {self.pending.id, self.other_district_request.id},
        )

    def test_invalid_status_filter_is_rejected(self):
        self.client.force_authenticate(user=self.superadmin)

        response = self.client.get(self.url, {"status": "Unknown"})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_response_includes_issue_requester_and_review_details(self):
        self.client.force_authenticate(user=self.district_admin)

        response = self.client.get(self.url, {"status": "Rejected"})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        item = response.data["results"][0]

        self.assertEqual(item["id"], self.rejected.id)
        self.assertEqual(
            item["issue"],
            {
                "id": self.rejected.issue.id,
                "title": "Rejected request issue",
                "status": "Resolved",
                "priority": "Medium",
            },
        )
        self.assertEqual(item["requested_by"]["id"], self.reporter.id)
        self.assertNotIn("email", item["requested_by"])
        self.assertEqual(item["reason"], "The problem came back.")
        self.assertEqual(item["reviewed_by"]["id"], self.district_admin.id)
        self.assertEqual(item["review_remarks"], "The light was repaired.")
        self.assertIsNotNone(item["reviewed_at"])

    def test_pending_request_has_no_reviewer(self):
        self.client.force_authenticate(user=self.district_admin)

        response = self.client.get(self.url, {"status": "Pending"})

        self.assertIsNone(response.data["results"][0]["reviewed_by"])

    def test_staff_and_registered_users_cannot_list_requests(self):
        for user in [self.staff, self.reporter]:
            self.client.force_authenticate(user=user)

            response = self.client.get(self.url)

            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_guests_cannot_list_requests(self):
        response = self.client.get(self.url)

        self.assertIn(
            response.status_code,
            [status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN],
        )


class IssuePriorityHistoryViewTests(APITestCase):

    def setUp(self):
        registered_role = Role.objects.get(role_name="Registered User")
        staff_role = Role.objects.get(role_name="Municipality Staff")
        admin_role = Role.objects.get(role_name="District Admin")
        superadmin_role = Role.objects.get(role_name="Superadmin")

        district = District.objects.create(district_name="Priority District")
        municipality = Municipality.objects.create(
            district=district,
            municipality_name="Priority Municipality",
        )
        ward = Ward.objects.create(municipality=municipality, ward_number=1)
        other_district = District.objects.create(
            district_name="Other Priority District"
        )

        category = Category.objects.create(
            category_name_en="Water Supply",
            category_name_ne="खानेपानी",
            description_en="Water supply problems",
            description_ne="खानेपानी समस्या",
            is_active=True,
        )

        def create_user(username, role, **extra):
            return User.objects.create_user(
                username=username,
                email=f"{username}@example.com",
                password="TestPassword123!",
                full_name=username.title(),
                role=role,
                **extra,
            )

        self.reporter = create_user("priorityreporter", registered_role)
        self.other_user = create_user("priorityother", registered_role)
        self.staff = create_user(
            "prioritystaff",
            staff_role,
            municipality=municipality,
            district=district,
        )
        self.district_admin = create_user(
            "priorityadmin",
            admin_role,
            district=district,
        )
        self.other_district_admin = create_user(
            "priorityotheradmin",
            admin_role,
            district=other_district,
        )
        self.superadmin = create_user("prioritysuper", superadmin_role)

        def create_issue(title):
            return Issue.objects.create(
                user=self.reporter,
                category=category,
                ward=ward,
                title=title,
                description="Test description",
                latitude=27.7172,
                longitude=85.3240,
                status="Assigned",
                assigned_to=self.staff,
            )

        self.issue = create_issue("No water for a week")
        self.other_issue = create_issue("Leaking pipe")

        IssuePriorityHistory.objects.create(
            issue=self.issue,
            previous_priority="Medium",
            new_priority="High",
            changed_by=self.district_admin,
            remarks="Affects many households.",
        )
        IssuePriorityHistory.objects.create(
            issue=self.issue,
            previous_priority="High",
            new_priority="Urgent",
            changed_by=self.superadmin,
            remarks="Health risk reported.",
        )
        IssuePriorityHistory.objects.create(
            issue=self.other_issue,
            previous_priority="Medium",
            new_priority="Low",
            changed_by=self.district_admin,
        )

        self.url = reverse("issue-priority-history", args=[self.issue.id])

    def test_guest_can_view_priority_timeline_oldest_first(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            [
                (entry["previous_priority"], entry["new_priority"])
                for entry in response.data
            ],
            [("Medium", "High"), ("High", "Urgent")],
        )
        self.assertIn("created_at", response.data[0])

    def test_public_timeline_hides_staff_and_remarks(self):
        for user in [None, self.reporter, self.other_user,
                     self.other_district_admin]:
            self.client.force_authenticate(user=user)
            response = self.client.get(self.url)

            self.assertEqual(response.status_code, status.HTTP_200_OK)

            for entry in response.data:
                self.assertNotIn("changed_by", entry)
                self.assertNotIn("remarks", entry)

    def test_responsible_staff_and_admins_see_full_details(self):
        for user in [self.staff, self.district_admin, self.superadmin]:
            self.client.force_authenticate(user=user)
            response = self.client.get(self.url)

            self.assertEqual(response.status_code, status.HTTP_200_OK)

            latest = response.data[-1]

            self.assertEqual(latest["remarks"], "Health risk reported.")
            self.assertEqual(
                latest["changed_by"],
                {
                    "id": self.superadmin.id,
                    "full_name": self.superadmin.full_name,
                    "role": "Superadmin",
                },
            )

    def test_priority_change_appears_in_timeline(self):
        self.client.force_authenticate(user=self.district_admin)
        self.client.patch(
            reverse("issue-priority-update", args=[self.issue.id]),
            {"priority": "Low", "remarks": "Water restored."},
            format="json",
        )

        self.client.force_authenticate(user=None)
        response = self.client.get(self.url)

        self.assertEqual(len(response.data), 3)
        self.assertEqual(response.data[-1]["new_priority"], "Low")

    def test_timeline_only_includes_this_issues_changes(self):
        response = self.client.get(
            reverse("issue-priority-history", args=[self.other_issue.id])
        )

        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["new_priority"], "Low")

    def test_issue_without_changes_has_empty_timeline(self):
        IssuePriorityHistory.objects.filter(issue=self.other_issue).delete()

        response = self.client.get(
            reverse("issue-priority-history", args=[self.other_issue.id])
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, [])

    def test_hidden_issue_timeline_is_not_public(self):
        Issue.objects.filter(pk=self.issue.pk).update(is_hidden=True)

        for user in [None, self.other_user, self.other_district_admin]:
            self.client.force_authenticate(user=user)
            response = self.client.get(self.url)

            self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

        for user in [self.reporter, self.district_admin]:
            self.client.force_authenticate(user=user)
            response = self.client.get(self.url)

            self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_missing_issue_returns_404(self):
        response = self.client.get(
            reverse("issue-priority-history", args=[999999])
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


class HiddenIssuePhotoTests(APITestCase):

    def setUp(self):
        registered_role = Role.objects.get(role_name="Registered User")
        admin_role = Role.objects.get(role_name="District Admin")
        superadmin_role = Role.objects.get(role_name="Superadmin")

        district = District.objects.create(district_name="Photo District")
        municipality = Municipality.objects.create(
            district=district,
            municipality_name="Photo Municipality",
        )
        ward = Ward.objects.create(municipality=municipality, ward_number=1)
        other_district = District.objects.create(
            district_name="Other Photo District"
        )

        category = Category.objects.create(
            category_name_en="Garbage",
            category_name_ne="फोहोर",
            description_en="Garbage problems",
            description_ne="फोहोर समस्या",
            is_active=True,
        )

        def create_user(username, role, **extra):
            return User.objects.create_user(
                username=username,
                email=f"{username}@example.com",
                password="TestPassword123!",
                full_name=username.title(),
                role=role,
                **extra,
            )

        self.reporter = create_user("photoreporter", registered_role)
        self.other_user = create_user("photoother", registered_role)
        self.district_admin = create_user(
            "photoadmin",
            admin_role,
            district=district,
        )
        self.other_district_admin = create_user(
            "photootheradmin",
            admin_role,
            district=other_district,
        )
        self.superadmin = create_user("photosuper", superadmin_role)

        self.issue = Issue.objects.create(
            user=self.reporter,
            category=category,
            ward=ward,
            title="Garbage pile",
            description="Garbage has not been collected.",
            latitude=27.7172,
            longitude=85.3240,
            is_hidden=True,
        )
        self.image = IssueImage.objects.create(
            issue=self.issue,
            uploaded_by=self.reporter,
            image_data=self.make_image().read(),
            file_name="photo.png",
            content_type="image/png",
            image_type="Reporter",
        )

        self.list_url = reverse(
            "issue-image-list-create",
            kwargs={"pk": self.issue.id},
        )
        self.detail_url = reverse(
            "issue-image-detail",
            kwargs={"pk": self.image.id},
        )

    def make_image(self):
        buffer = BytesIO()
        Image.new("RGB", (20, 20), color="blue").save(buffer, format="PNG")

        return SimpleUploadedFile(
            "photo.png",
            buffer.getvalue(),
            content_type="image/png",
        )

    def test_hidden_issue_photos_are_not_public(self):
        for user in [None, self.other_user, self.other_district_admin]:
            self.client.force_authenticate(user=user)

            list_response = self.client.get(self.list_url)
            detail_response = self.client.get(self.detail_url)

            self.assertEqual(
                list_response.status_code,
                status.HTTP_404_NOT_FOUND,
            )
            self.assertEqual(
                detail_response.status_code,
                status.HTTP_404_NOT_FOUND,
            )

    def test_reporter_and_responsible_admins_can_view_hidden_photos(self):
        for user in [self.reporter, self.district_admin, self.superadmin]:
            self.client.force_authenticate(user=user)

            list_response = self.client.get(self.list_url)
            detail_response = self.client.get(self.detail_url)

            self.assertEqual(list_response.status_code, status.HTTP_200_OK)
            self.assertEqual(
                [image["id"] for image in list_response.data["results"]],
                [self.image.id],
            )
            self.assertEqual(detail_response.status_code, status.HTTP_200_OK)
            self.assertEqual(detail_response["Content-Type"], "image/png")

    def test_photos_of_visible_issues_stay_public(self):
        Issue.objects.filter(pk=self.issue.pk).update(is_hidden=False)

        list_response = self.client.get(self.list_url)
        detail_response = self.client.get(self.detail_url)

        self.assertEqual(list_response.status_code, status.HTTP_200_OK)
        self.assertEqual(detail_response.status_code, status.HTTP_200_OK)

    def test_reporter_cannot_upload_photos_to_hidden_issue(self):
        self.client.force_authenticate(user=self.reporter)

        response = self.client.post(
            self.list_url,
            {"image": self.make_image(), "image_type": "Reporter"},
            format="multipart",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(IssueImage.objects.filter(issue=self.issue).count(), 1)

    def test_admin_cannot_upload_progress_photos_to_hidden_issue(self):
        self.client.force_authenticate(user=self.district_admin)

        response = self.client.post(
            self.list_url,
            {"image": self.make_image(), "image_type": "Progress"},
            format="multipart",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_photo_list_for_missing_issue_returns_404(self):
        response = self.client.get(
            reverse("issue-image-list-create", kwargs={"pk": 999999})
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


class MostAffectedAreasTests(APITestCase):

    def setUp(self):
        registered_role = Role.objects.get(role_name="Registered User")
        admin_role = Role.objects.get(role_name="District Admin")
        superadmin_role = Role.objects.get(role_name="Superadmin")

        self.district = District.objects.create(district_name="Area District")
        self.alpha = Municipality.objects.create(
            district=self.district,
            municipality_name="Alpha Municipality",
        )
        self.beta = Municipality.objects.create(
            district=self.district,
            municipality_name="Beta Municipality",
        )
        self.alpha_ward_1 = Ward.objects.create(
            municipality=self.alpha,
            ward_number=1,
        )
        self.alpha_ward_2 = Ward.objects.create(
            municipality=self.alpha,
            ward_number=2,
        )
        self.beta_ward_1 = Ward.objects.create(
            municipality=self.beta,
            ward_number=1,
        )

        other_district = District.objects.create(
            district_name="Other Area District"
        )
        self.other_municipality = Municipality.objects.create(
            district=other_district,
            municipality_name="Other Municipality",
        )
        self.other_ward = Ward.objects.create(
            municipality=self.other_municipality,
            ward_number=1,
        )

        self.category = Category.objects.create(
            category_name_en="Drainage",
            category_name_ne="ढल",
            description_en="Drainage problems",
            description_ne="ढल समस्या",
            is_active=True,
        )

        self.reporter = User.objects.create_user(
            username="areareporter",
            email="areareporter@example.com",
            password="TestPassword123!",
            full_name="Area Reporter",
            role=registered_role,
        )
        self.district_admin = User.objects.create_user(
            username="areaadmin",
            email="areaadmin@example.com",
            password="TestPassword123!",
            full_name="Area Admin",
            role=admin_role,
            district=self.district,
        )
        self.superadmin = User.objects.create_user(
            username="areasuper",
            email="areasuper@example.com",
            password="TestPassword123!",
            full_name="Area Super",
            role=superadmin_role,
        )

        # Alpha ward 2: 3 issues (1 open). Beta ward 1: 2 issues (2 open).
        # Alpha ward 1: 2 issues (0 open). Other district: 4 issues.
        self.create_issues(self.alpha_ward_2, ["Submitted", "Resolved", "Closed"])
        self.create_issues(self.beta_ward_1, ["Assigned", "In Progress"])
        self.create_issues(self.alpha_ward_1, ["Resolved", "Closed"])
        self.create_issues(self.other_ward, ["Submitted"] * 4)

        self.url = reverse("issue-dashboard")

    def create_issues(self, ward, statuses):
        for index, issue_status in enumerate(statuses):
            Issue.objects.create(
                user=self.reporter,
                category=self.category,
                ward=ward,
                title=f"Issue {index}",
                description="Test description",
                latitude=27.7172,
                longitude=85.3240,
                status=issue_status,
            )

    def get_areas(self, user, params=None):
        self.client.force_authenticate(user=user)
        response = self.client.get(self.url, params or {})

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        return response.data["most_affected_areas"]

    def test_wards_are_ranked_by_total_then_open_issues(self):
        areas = self.get_areas(self.district_admin)

        self.assertEqual(
            [
                (ward["municipality_name"], ward["ward_number"],
                 ward["total_issues"], ward["open_issues"])
                for ward in areas["wards"]
            ],
            [
                ("Alpha Municipality", 2, 3, 1),
                ("Beta Municipality", 1, 2, 2),
                ("Alpha Municipality", 1, 2, 0),
            ],
        )

    def test_ward_entries_include_ids_and_district(self):
        ward = self.get_areas(self.district_admin)["wards"][0]

        self.assertEqual(ward["ward_id"], self.alpha_ward_2.id)
        self.assertEqual(ward["district_name"], "Area District")

    def test_municipalities_are_ranked_by_total_issues(self):
        areas = self.get_areas(self.district_admin)

        self.assertEqual(
            [
                (item["municipality_id"], item["total_issues"],
                 item["open_issues"])
                for item in areas["municipalities"]
            ],
            [(self.alpha.id, 5, 1), (self.beta.id, 2, 2)],
        )

    def test_superadmin_ranking_covers_every_district(self):
        areas = self.get_areas(self.superadmin)

        self.assertEqual(areas["wards"][0]["ward_id"], self.other_ward.id)
        self.assertEqual(
            [
                (item["municipality_id"], item["total_issues"])
                for item in areas["municipalities"]
            ],
            [
                (self.alpha.id, 5),
                (self.other_municipality.id, 4),
                (self.beta.id, 2),
            ],
        )

    def test_ranking_is_limited_to_five_areas(self):
        for number in range(3, 7):
            ward = Ward.objects.create(
                municipality=self.alpha,
                ward_number=number,
            )
            self.create_issues(ward, ["Submitted"])

        areas = self.get_areas(self.district_admin)

        self.assertEqual(len(areas["wards"]), 5)

    def test_ranking_follows_the_date_filter(self):
        Issue.objects.filter(ward=self.alpha_ward_2).update(
            created_at=timezone.now() - timedelta(days=400)
        )

        areas = self.get_areas(
            self.district_admin,
            {
                "period": "custom",
                "start_date": (timezone.localdate() - timedelta(days=30)).isoformat(),
                "end_date": timezone.localdate().isoformat(),
            },
        )

        self.assertNotIn(
            self.alpha_ward_2.id,
            [ward["ward_id"] for ward in areas["wards"]],
        )
        self.assertEqual(areas["wards"][0]["ward_id"], self.beta_ward_1.id)

    def test_existing_ward_counts_are_unchanged(self):
        self.client.force_authenticate(user=self.district_admin)
        response = self.client.get(self.url)

        self.assertEqual(
            [
                (row["ward__municipality__municipality_name"],
                 row["ward__ward_number"])
                for row in response.data["ward_counts"]
            ],
            [
                ("Alpha Municipality", 1),
                ("Alpha Municipality", 2),
                ("Beta Municipality", 1),
            ],
        )


def utc(*args):
    return datetime(*args, tzinfo=dt_timezone.utc)


class NepalTimeDateFilterTests(APITestCase):
    """
    Nepal Time is UTC+05:45, so 18:15 UTC is midnight in Kathmandu.
    """

    def setUp(self):
        registered_role = Role.objects.get(role_name="Registered User")
        superadmin_role = Role.objects.get(role_name="Superadmin")

        district = District.objects.create(district_name="Time District")
        municipality = Municipality.objects.create(
            district=district,
            municipality_name="Time Municipality",
        )
        self.ward = Ward.objects.create(
            municipality=municipality,
            ward_number=1,
        )
        self.category = Category.objects.create(
            category_name_en="Noise",
            category_name_ne="ध्वनि",
            description_en="Noise problems",
            description_ne="ध्वनि समस्या",
            is_active=True,
        )
        self.reporter = User.objects.create_user(
            username="timereporter",
            email="timereporter@example.com",
            password="TestPassword123!",
            full_name="Time Reporter",
            role=registered_role,
        )
        self.superadmin = User.objects.create_user(
            username="timesuper",
            email="timesuper@example.com",
            password="TestPassword123!",
            full_name="Time Super",
            role=superadmin_role,
        )

    def create_issue_at(self, created_at):
        issue = Issue.objects.create(
            user=self.reporter,
            category=self.category,
            ward=self.ward,
            title="Timed issue",
            description="Test description",
            latitude=27.7172,
            longitude=85.3240,
        )
        Issue.objects.filter(pk=issue.pk).update(created_at=created_at)

        return issue

    def dashboard_total(self, params, now):
        self.client.force_authenticate(user=self.superadmin)

        with mock.patch("django.utils.timezone.now", return_value=now):
            response = self.client.get(reverse("issue-dashboard"), params)

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        return response.data["total_issues"]

    def test_month_starts_at_midnight_nepal_time(self):
        # 31 Dec 19:00 UTC is already 1 Jan 00:45 in Kathmandu.
        now = utc(2026, 12, 31, 20, 0)
        self.create_issue_at(utc(2026, 12, 31, 18, 30))  # 1 Jan 00:15 NPT
        self.create_issue_at(utc(2026, 12, 31, 18, 0))   # 31 Dec 23:45 NPT

        self.assertEqual(self.dashboard_total({"period": "month"}, now), 1)

    def test_week_starts_on_monday_in_nepal_time(self):
        # Sunday 27 Dec 19:00 UTC is Monday 28 Dec 00:45 in Kathmandu.
        now = utc(2026, 12, 27, 19, 0)
        self.create_issue_at(utc(2026, 12, 27, 18, 30))  # Mon 00:15 NPT
        self.create_issue_at(utc(2026, 12, 27, 18, 0))   # Sun 23:45 NPT

        self.assertEqual(self.dashboard_total({"period": "week"}, now), 1)

    def test_custom_range_uses_nepal_calendar_days(self):
        now = utc(2027, 1, 5, 6, 0)
        self.create_issue_at(utc(2026, 12, 31, 18, 14))  # 31 Dec 23:59 NPT
        self.create_issue_at(utc(2026, 12, 31, 18, 15))  # 1 Jan 00:00 NPT
        self.create_issue_at(utc(2027, 1, 1, 18, 14))    # 1 Jan 23:59 NPT
        self.create_issue_at(utc(2027, 1, 1, 18, 15))    # 2 Jan 00:00 NPT

        def total_for(day):
            return self.dashboard_total(
                {"period": "custom", "start_date": day, "end_date": day},
                now,
            )

        # In UTC these days would hold 2, 2 and 0 issues.
        self.assertEqual(total_for("2026-12-31"), 1)
        self.assertEqual(total_for("2027-01-01"), 2)
        self.assertEqual(total_for("2027-01-02"), 1)

    def test_map_date_filters_use_nepal_calendar_days(self):
        early = self.create_issue_at(utc(2026, 12, 31, 18, 14))
        inside = self.create_issue_at(utc(2026, 12, 31, 18, 15))
        late = self.create_issue_at(utc(2027, 1, 1, 18, 15))

        response = self.client.get(
            reverse("issue-map"),
            {"date_from": "2027-01-01", "date_to": "2027-01-01"},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            {issue["id"] for issue in response.data["results"]},
            {inside.id},
        )
        self.assertNotIn(early.id, [i["id"] for i in response.data["results"]])
        self.assertNotIn(late.id, [i["id"] for i in response.data["results"]])

    def test_heatmap_date_filters_use_nepal_calendar_days(self):
        self.create_issue_at(utc(2026, 12, 31, 18, 14))
        self.create_issue_at(utc(2026, 12, 31, 18, 15))

        response = self.client.get(
            reverse("issue-heatmap"),
            {"date_from": "2027-01-01"},
        )

        self.assertEqual(response.data["total_issues"], 1)


class IssueDetailUserStateTests(APITestCase):
    """
    The detail endpoint tells the requesting user whether they follow,
    flagged or reported the issue, and nothing about other users.
    """

    def setUp(self):
        registered_role = Role.objects.get(role_name="Registered User")

        district = District.objects.create(district_name="State District")
        municipality = Municipality.objects.create(
            district=district,
            municipality_name="State Municipality",
        )
        ward = Ward.objects.create(municipality=municipality, ward_number=1)
        category = Category.objects.create(
            category_name_en="Streetlights",
            category_name_ne="सडक बत्ती",
            description_en="Broken lights",
            description_ne="बिग्रेका बत्ती",
            is_active=True,
        )

        def create_user(username):
            return User.objects.create_user(
                username=username,
                email=f"{username}@example.com",
                password="TestPassword123!",
                full_name=username.title(),
                role=registered_role,
            )

        self.reporter = create_user("statereporter")
        self.follower = create_user("statefollower")
        self.other = create_user("stateother")

        self.issue = Issue.objects.create(
            user=self.reporter,
            category=category,
            ward=ward,
            title="Dark street",
            description="No light at night",
            latitude=27.7172,
            longitude=85.3240,
        )
        self.detail_url = reverse("issue-detail", args=[self.issue.id])

    def get_detail(self, user):
        self.client.force_authenticate(user=user)
        return self.client.get(self.detail_url).data

    def test_guest_gets_false_for_everything(self):
        data = self.get_detail(None)

        self.assertFalse(data["is_subscribed"])
        self.assertFalse(data["has_flagged"])
        self.assertFalse(data["is_reporter"])

    def test_reporter_is_told_it_is_their_report(self):
        self.assertTrue(self.get_detail(self.reporter)["is_reporter"])
        self.assertFalse(self.get_detail(self.follower)["is_reporter"])

    def test_follower_is_told_they_follow_and_others_are_not(self):
        IssueSubscription.objects.create(issue=self.issue, user=self.follower)

        self.assertTrue(self.get_detail(self.follower)["is_subscribed"])
        self.assertFalse(self.get_detail(self.other)["is_subscribed"])
        self.assertFalse(self.get_detail(None)["is_subscribed"])

    def test_flagger_is_told_they_flagged_and_others_are_not(self):
        IssueFlag.objects.create(
            issue=self.issue,
            user=self.follower,
            reason="Duplicate",
        )

        self.assertTrue(self.get_detail(self.follower)["has_flagged"])
        self.assertFalse(self.get_detail(self.other)["has_flagged"])

    def test_following_then_unfollowing_updates_the_detail(self):
        self.client.force_authenticate(user=self.follower)
        self.client.post(reverse("issue-subscribe", args=[self.issue.id]))
        self.assertTrue(self.client.get(self.detail_url).data["is_subscribed"])

        self.client.delete(reverse("issue-unsubscribe", args=[self.issue.id]))
        self.assertFalse(self.client.get(self.detail_url).data["is_subscribed"])

    def test_visible_issue_is_not_marked_hidden(self):
        self.assertFalse(self.get_detail(None)["is_hidden"])

    def test_reporter_is_told_their_issue_is_hidden(self):
        self.issue.is_hidden = True
        self.issue.save(update_fields=["is_hidden"])

        self.assertTrue(self.get_detail(self.reporter)["is_hidden"])

        # Everyone else still cannot see the issue at all.
        self.client.force_authenticate(user=self.other)
        self.assertEqual(
            self.client.get(self.detail_url).status_code,
            status.HTTP_404_NOT_FOUND,
        )

    def resolve_issue(self, days_ago=0):
        self.issue.status = "Resolved"
        self.issue.save(update_fields=["status"])
        history = IssueStatusHistory.objects.create(
            issue=self.issue,
            previous_status="In Progress",
            new_status="Resolved",
            changed_by=self.other,
        )
        resolved_at = timezone.now() - timedelta(days=days_ago)
        IssueStatusHistory.objects.filter(pk=history.pk).update(
            created_at=resolved_at
        )
        return resolved_at

    def test_open_issue_has_no_reopen_deadline(self):
        data = self.get_detail(self.reporter)

        self.assertIsNone(data["reopen_deadline"])
        self.assertFalse(data["has_pending_reopen_request"])
        self.assertFalse(data["has_given_feedback"])

    def test_reporter_is_told_the_reopen_deadline_and_others_are_not(self):
        resolved_at = self.resolve_issue(days_ago=2)

        deadline = datetime.fromisoformat(
            self.get_detail(self.reporter)["reopen_deadline"].replace(
                "Z", "+00:00"
            )
        )
        self.assertAlmostEqual(
            deadline,
            resolved_at + timedelta(days=7),
            delta=timedelta(seconds=1),
        )
        self.assertIsNone(self.get_detail(self.other)["reopen_deadline"])
        self.assertIsNone(self.get_detail(None)["reopen_deadline"])

    def test_closed_issue_has_no_reopen_deadline(self):
        self.resolve_issue(days_ago=10)
        self.issue.status = "Closed"
        self.issue.save(update_fields=["status"])

        self.assertIsNone(self.get_detail(self.reporter)["reopen_deadline"])

    def test_reporter_is_told_their_reopen_request_is_pending(self):
        self.resolve_issue()
        self.client.force_authenticate(user=self.reporter)
        response = self.client.post(
            reverse("issue-reopen-request", args=[self.issue.id]),
            {"reason": "Still broken."},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        self.assertTrue(
            self.get_detail(self.reporter)["has_pending_reopen_request"]
        )
        self.assertFalse(
            self.get_detail(self.other)["has_pending_reopen_request"]
        )

        IssueReopenRequest.objects.update(status="Rejected")
        self.assertFalse(
            self.get_detail(self.reporter)["has_pending_reopen_request"]
        )

    def test_reporter_is_told_they_gave_feedback(self):
        self.resolve_issue()
        self.client.force_authenticate(user=self.reporter)
        response = self.client.post(
            reverse("issue-feedback", args=[self.issue.id]),
            {"rating": 4, "comment": "Fixed well."},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        self.assertTrue(self.get_detail(self.reporter)["has_given_feedback"])
        self.assertFalse(self.get_detail(self.other)["has_given_feedback"])


class AssignableStaffTests(APITestCase):
    """
    Administrators can list the active Municipality Staff of an issue's
    municipality, to choose whom to assign it to, and no one else.
    """

    def setUp(self):
        roles = {
            name: Role.objects.get(role_name=name)
            for name in [
                "Registered User",
                "Municipality Staff",
                "District Admin",
                "Superadmin",
            ]
        }
        self.district = District.objects.create(district_name="Staff District")
        other_district = District.objects.create(district_name="Other District")
        self.municipality = Municipality.objects.create(
            district=self.district,
            municipality_name="Staff Municipality",
        )
        neighbour = Municipality.objects.create(
            district=self.district,
            municipality_name="Neighbour Municipality",
        )
        ward = Ward.objects.create(municipality=self.municipality, ward_number=1)
        category = Category.objects.create(
            category_name_en="Drains",
            category_name_ne="ढल",
            description_en="Blocked drains",
            description_ne="थुनिएका ढल",
            is_active=True,
        )

        def create_user(username, role, **extra):
            return User.objects.create_user(
                username=username,
                email=f"{username}@example.com",
                password="TestPassword123!",
                full_name=username.title(),
                role=roles[role],
                **extra,
            )

        self.resident = create_user("assignresident", "Registered User")
        self.busy = create_user(
            "busystaff", "Municipality Staff", municipality=self.municipality
        )
        self.free = create_user(
            "freestaff", "Municipality Staff", municipality=self.municipality
        )
        create_user(
            "inactivestaff",
            "Municipality Staff",
            municipality=self.municipality,
            is_active=False,
        )
        create_user(
            "neighbourstaff", "Municipality Staff", municipality=neighbour
        )
        self.admin = create_user(
            "districtadmin", "District Admin", district=self.district
        )
        self.other_admin = create_user(
            "otheradmin", "District Admin", district=other_district
        )
        self.superadmin = create_user("assignsuper", "Superadmin")

        def create_issue(title, **extra):
            return Issue.objects.create(
                user=self.resident,
                category=category,
                ward=ward,
                title=title,
                description="Needs fixing",
                latitude=27.7172,
                longitude=85.3240,
                **extra,
            )

        self.issue = create_issue("Unassigned drain")
        create_issue("Busy one", assigned_to=self.busy, status="In Progress")
        create_issue("Busy two", assigned_to=self.busy, status="Assigned")
        # Finished work does not count towards the workload.
        create_issue("Done", assigned_to=self.free, status="Closed")
        self.url = reverse("issue-assignable-staff", args=[self.issue.id])

    def test_lists_active_staff_of_the_municipality_least_busy_first(self):
        self.client.force_authenticate(user=self.admin)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            [(member["username"], member["open_issue_count"]) for member in response.data],
            [("freestaff", 0), ("busystaff", 2)],
        )
        self.assertEqual(
            set(response.data[0]),
            {"id", "full_name", "username", "open_issue_count"},
        )

    def test_superadmin_can_list_staff(self):
        self.client.force_authenticate(user=self.superadmin)

        self.assertEqual(len(self.client.get(self.url).data), 2)

    def test_admin_of_another_district_is_refused(self):
        self.client.force_authenticate(user=self.other_admin)

        self.assertEqual(
            self.client.get(self.url).status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_staff_residents_and_guests_are_refused(self):
        for user in [self.busy, self.resident]:
            self.client.force_authenticate(user=user)
            self.assertEqual(
                self.client.get(self.url).status_code,
                status.HTTP_403_FORBIDDEN,
            )

        self.client.force_authenticate(user=None)
        self.assertIn(
            self.client.get(self.url).status_code,
            [status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN],
        )

    def test_missing_issue_is_not_found(self):
        self.client.force_authenticate(user=self.admin)
        response = self.client.get(
            reverse("issue-assignable-staff", args=[999999])
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_reopen_requests_can_be_filtered_by_issue(self):
        other = Issue.objects.get(title="Done")
        for issue in [self.issue, other]:
            IssueReopenRequest.objects.create(
                issue=issue, user=self.resident, reason="Still broken."
            )
        self.client.force_authenticate(user=self.admin)
        url = reverse("admin-reopen-request-list")

        response = self.client.get(url, {"issue": self.issue.id})
        self.assertEqual(
            [item["issue"]["id"] for item in response.data["results"]],
            [self.issue.id],
        )
        self.assertEqual(
            self.client.get(url, {"issue": "abc"}).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

