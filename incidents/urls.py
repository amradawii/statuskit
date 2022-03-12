from django.urls import path

from incidents import views

app_name = "incidents"

urlpatterns = [
    path("", views.incident_list, name="list"),
    path("<int:pk>/", views.incident_detail, name="detail"),
    path("maintenance/new/", views.maintenance_create, name="maintenance_create"),
    path(
        "maintenance/<int:pk>/delete/",
        views.maintenance_delete,
        name="maintenance_delete",
    ),
]
