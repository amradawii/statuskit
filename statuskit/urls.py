from django.contrib import admin
from django.urls import include, path

from accounts.views import home_view
from statuskit.views import health_check

urlpatterns = [
    path("", home_view, name="home"),
    path("accounts/", include("accounts.urls")),
    path("monitors/", include("monitors.urls")),
    path("incidents/", include("incidents.urls")),
    path("health/", health_check, name="health"),
    path("admin/", admin.site.urls),
]
