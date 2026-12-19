from rest_framework import generics
from rest_framework.permissions import AllowAny
from .models import District, Municipality, Ward
from .serializers import (
    DistrictSerializer,
    MunicipalitySerializer,
    WardSerializer,
)


class DistrictListView(generics.ListAPIView):
    queryset = District.objects.all().order_by('district_name')
    serializer_class = DistrictSerializer
    permission_classes = [AllowAny]


class MunicipalityListView(generics.ListAPIView):
    serializer_class = MunicipalitySerializer
    permission_classes = [AllowAny]

    def get_queryset(self):
        queryset = Municipality.objects.select_related(
            'district'
        ).order_by('municipality_name')

        district_id = self.request.query_params.get('district_id')

        if district_id:
            queryset = queryset.filter(district_id=district_id)

        return queryset


class WardListView(generics.ListAPIView):
    serializer_class = WardSerializer
    permission_classes = [AllowAny]

    def get_queryset(self):
        queryset = Ward.objects.select_related(
            'municipality',
            'municipality__district'
        ).order_by('ward_number')

        municipality_id = self.request.query_params.get(
            'municipality_id'
        )

        if municipality_id:
            queryset = queryset.filter(
                municipality_id=municipality_id
            )

        return queryset
