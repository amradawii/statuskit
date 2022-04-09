from django.contrib import admin
from django.urls import include, path

from accounts.views import home_view
from statuskit.views import health_check
from statuspages.views import (
    public_status_confirm,
    public_status_page,
    public_status_subscribe,
    public_status_unsubscribe,
    serve_statuspage_logo,
)

urlpatterns = [
    path("", home_view, name="home"),
    path("accounts/", include("accounts.urls")),
    path("monitors/", include("monitors.urls")),
    path("incidents/", include("incidents.urls")),
    path("status-page/", include("statuspages.urls")),
    path("s/<slug:slug>/", public_status_page, name="public_status_page"),
    path(
        "s/<slug:slug>/subscribe/",
        public_status_subscribe,
        name="public_status_subscribe",
    ),
    path(
        "s/<slug:slug>/confirm/<str:token>/",
        public_status_confirm,
        name="public_status_confirm",
    ),
    path(
        "s/<slug:slug>/unsubscribe/<str:token>/",
        public_status_unsubscribe,
        name="public_status_unsubscribe",
    ),
    path(
        "media/statuspage_logos/<str:filename>",
        serve_statuspage_logo,
        name="statuspage_logo",
    ),
    path("health/", health_check, name="health"),
    path("admin/", admin.site.urls),
]
