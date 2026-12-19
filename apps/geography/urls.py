from django.urls import path

from .views import (
    DistrictListView,
    MunicipalityListView,
    WardListView,
)

urlpatterns = [
    path(
        'districts/',
        DistrictListView.as_view(),
        name='district-list'
    ),
    path(
        'municipalities/',
        MunicipalityListView.as_view(),
        name='municipality-list'
    ),
    path(
        'wards/',
        WardListView.as_view(),
        name='ward-list'
    ),
]
