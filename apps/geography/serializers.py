
from rest_framework import serializers

from .models import District, Municipality, Ward


class DistrictSerializer(serializers.ModelSerializer):
    class Meta:
        model = District
        fields = [
            'id',
            'district_name',
            'district_name_ne',
        ]


class MunicipalitySerializer(serializers.ModelSerializer):
    district_name = serializers.CharField(
        source='district.district_name',
        read_only=True
    )

    district_name_ne = serializers.CharField(
        source='district.district_name_ne',
        read_only=True
    )

    class Meta:
        model = Municipality
        fields = [
            'id',
            'district',
            'district_name',
            'district_name_ne',
            'municipality_name',
            'municipality_name_ne',
        ]



class WardSerializer(serializers.ModelSerializer):
    municipality_name = serializers.CharField(
        source='municipality.municipality_name',
        read_only=True
    )

    municipality_name_ne = serializers.CharField(
        source='municipality.municipality_name_ne',
        read_only=True
    )

    district = serializers.IntegerField(
        source='municipality.district.id',
        read_only=True
    )

    district_name = serializers.CharField(
        source='municipality.district.district_name',
        read_only=True
    )

    district_name_ne = serializers.CharField(
        source='municipality.district.district_name_ne',
        read_only=True
    )

    class Meta:
        model = Ward
        fields = [
            'id',
            'ward_number',
            'municipality',
            'municipality_name',
            'municipality_name_ne',
            'district',
            'district_name',
            'district_name_ne',
        ]
