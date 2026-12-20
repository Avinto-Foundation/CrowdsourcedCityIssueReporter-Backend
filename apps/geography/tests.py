
from django.urls import reverse

from rest_framework import status
from rest_framework.test import APITestCase

from .models import District, Municipality, Ward


class GeographyAPITests(APITestCase):

    def setUp(self):
        self.district = District.objects.create(
            district_name="Kathmandu",
            district_name_ne="काठमाडौं"
        )

        self.second_district = District.objects.create(
            district_name="Lalitpur",
            district_name_ne="ललितपुर"
        )

        self.municipality = Municipality.objects.create(
            district=self.district,
            municipality_name="Kathmandu Metropolitan City",
            municipality_name_ne="काठमाडौं महानगरपालिका"
        )

        self.second_municipality = Municipality.objects.create(
            district=self.second_district,
            municipality_name="Lalitpur Metropolitan City",
            municipality_name_ne="ललितपुर महानगरपालिका"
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

        district_data = response.data['results'][0]

        self.assertEqual(
            district_data['district_name'],
            "Kathmandu"
        )
        self.assertEqual(
            district_data['district_name_ne'],
            "काठमाडौं"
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

        municipality_data = response.data['results'][0]

        self.assertEqual(
            municipality_data['municipality_name'],
            "Kathmandu Metropolitan City"
        )
        self.assertEqual(
            municipality_data['municipality_name_ne'],
            "काठमाडौं महानगरपालिका"
        )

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
        self.assertEqual(
            municipalities[0]['district_name_ne'],
            "काठमाडौं"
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
        self.assertEqual(
            wards[0]['municipality_name_ne'],
            "काठमाडौं महानगरपालिका"
        )
        self.assertEqual(
            wards[0]['district_name_ne'],
            "काठमाडौं"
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
        self.assertEqual(
            ward_data['municipality_name_ne'],
            "काठमाडौं महानगरपालिका"
        )
        self.assertEqual(
            ward_data['district_name_ne'],
            "काठमाडौं"
        )

    def test_municipality_filter_rejects_non_numeric_district_id(self):
        self.client.raise_request_exception = False

        response = self.client.get(
            reverse('municipality-list'),
            {'district_id': 'abc'}
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

    def test_municipality_filter_rejects_negative_district_id(self):
        response = self.client.get(
            reverse('municipality-list'),
            {'district_id': '-1'}
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

    def test_ward_filter_rejects_non_numeric_municipality_id(self):
        self.client.raise_request_exception = False

        response = self.client.get(
            reverse('ward-list'),
            {'municipality_id': 'abc'}
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

    def test_ward_filter_rejects_negative_municipality_id(self):
        response = self.client.get(
            reverse('ward-list'),
            {'municipality_id': '-1'}
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )
