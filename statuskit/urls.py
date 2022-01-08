from django.contrib import admin
from django.urls import path

from statuskit.views import health_check

urlpatterns = [
    path("health/", health_check, name="health"),
    path("admin/", admin.site.urls),
]
