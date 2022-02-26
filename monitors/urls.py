from django.urls import path

from monitors import views

app_name = "monitors"

urlpatterns = [
    path("", views.monitor_list, name="list"),
    path("partial/", views.monitor_overview_partial, name="overview_partial"),
    path("new/", views.monitor_create, name="create"),
    path("<int:pk>/", views.monitor_detail, name="detail"),
    path("<int:pk>/chart/", views.monitor_chart_partial, name="chart_partial"),
    path("<int:pk>/edit/", views.monitor_edit, name="edit"),
    path("<int:pk>/pause/", views.monitor_toggle_pause, name="toggle_pause"),
    path("<int:pk>/delete/", views.monitor_delete, name="delete"),
]
