
from django.urls import reverse

from rest_framework import status
from rest_framework.test import APITestCase

from .models import District, Municipality, Ward


class GeographyAPITests(APITestCase):

    def setUp(self):
        self.district = District.objects.create(
            district_name="Kathmandu"
        )

        self.second_district = District.objects.create(
            district_name="Lalitpur"
        )

        self.municipality = Municipality.objects.create(
            district=self.district,
            municipality_name="Kathmandu Metropolitan City"
        )

        self.second_municipality = Municipality.objects.create(
            district=self.second_district,
            municipality_name="Lalitpur Metropolitan City"
        )

        self.ward = Ward.objects.create(
            municipality=self.municipality,
            ward_number=1
        )

        self.second_ward = Ward.objects.create(
            municipality=self.municipality,
            ward_number=2
        )

        self.third_ward = Ward.objects.create(
            municipality=self.second_municipality,
            ward_number=1
        )

    def test_guest_can_view_district_list(self):
        response = self.client.get(
            reverse('district-list')
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )
        self.assertEqual(response.data['count'], 2)
        self.assertEqual(len(response.data['results']), 2)

        self.assertEqual(
            response.data['results'][0]['district_name'],
            "Kathmandu"
        )

    def test_guest_can_view_municipality_list(self):
        response = self.client.get(
            reverse('municipality-list')
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )
        self.assertEqual(response.data['count'], 2)
        self.assertEqual(len(response.data['results']), 2)

    def test_municipalities_can_be_filtered_by_district(self):
        response = self.client.get(
            reverse('municipality-list'),
            {'district_id': self.district.id}
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )
        self.assertEqual(response.data['count'], 1)

        municipalities = response.data['results']

        self.assertEqual(len(municipalities), 1)
        self.assertEqual(
            municipalities[0]['municipality_name'],
            "Kathmandu Metropolitan City"
        )
        self.assertEqual(
            municipalities[0]['district_name'],
            "Kathmandu"
        )

    def test_guest_can_view_ward_list(self):
        response = self.client.get(
            reverse('ward-list')
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )
        self.assertEqual(response.data['count'], 3)
        self.assertEqual(len(response.data['results']), 3)

    def test_wards_can_be_filtered_by_municipality(self):
        response = self.client.get(
            reverse('ward-list'),
            {'municipality_id': self.municipality.id}
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )
        self.assertEqual(response.data['count'], 2)

        wards = response.data['results']

        self.assertEqual(len(wards), 2)
        self.assertEqual(
            wards[0]['municipality_name'],
            "Kathmandu Metropolitan City"
        )
        self.assertEqual(
            wards[0]['district_name'],
            "Kathmandu"
        )

    def test_ward_response_contains_location_information(self):
        response = self.client.get(
            reverse('ward-list'),
            {'municipality_id': self.municipality.id}
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )

        ward_data = response.data['results'][0]

        self.assertEqual(ward_data['ward_number'], 1)
        self.assertEqual(
            ward_data['municipality'],
            self.municipality.id
        )
        self.assertEqual(
            ward_data['municipality_name'],
            "Kathmandu Metropolitan City"
        )
        self.assertEqual(
            ward_data['district_name'],
            "Kathmandu"
        )
