
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/auth/', include('apps.accounts.urls')),
    path('api/issues/', include('apps.issues.urls')),
    path('api/categories/', include('apps.categories.urls')),
    path('api/geography/', include('apps.geography.urls')),
]
