from rest_framework import serializers
from .models import District, Municipality, Ward

class DistrictSerializer(serializers.ModelSerializer):
    class Meta:
        model = District
        fields = [
            'id',
            'district_name',
        ]


class MunicipalitySerializer(serializers.ModelSerializer):
    district_name = serializers.CharField(
        source='district.district_name',
        read_only=True
    )

    class Meta:
        model = Municipality
        fields = [
            'id',
            'district',
            'district_name',
            'municipality_name',
        ]


class WardSerializer(serializers.ModelSerializer):
    municipality_name = serializers.CharField(
        source='municipality.municipality_name',
        read_only=True
    )

    district_name = serializers.CharField(
        source='municipality.district.district_name',
        read_only=True
    )

    class Meta:
        model = Ward
        fields = [
            'id',
            'municipality',
            'municipality_name',
            'district_name',
            'ward_number',
        ]
