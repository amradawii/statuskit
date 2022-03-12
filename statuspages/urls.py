from django.urls import path

from statuspages import views

app_name = "statuspages"

urlpatterns = [
    path("", views.status_page_manage, name="manage"),
    path("components/add/", views.status_component_add, name="component_add"),
    path(
        "components/<int:pk>/remove/",
        views.status_component_remove,
        name="component_remove",
    ),
    path("subscribers/", views.subscriber_list, name="subscribers"),
    path(
        "subscribers/<int:pk>/remove/",
        views.subscriber_remove,
        name="subscriber_remove",
    ),
]
