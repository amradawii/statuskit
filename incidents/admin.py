from django.contrib import admin

from incidents.models import (
    Incident,
    IncidentUpdate,
    MaintenanceWindow,
    MonitorPausePeriod,
)


@admin.register(Incident)
class IncidentAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "organization",
        "monitor",
        "status",
        "started_at",
        "resolved_at",
    )
    list_filter = ("status",)
    search_fields = ("title", "cause", "organization__name")


@admin.register(IncidentUpdate)
class IncidentUpdateAdmin(admin.ModelAdmin):
    list_display = ("incident", "status", "author", "created_at")
    list_filter = ("status",)


@admin.register(MaintenanceWindow)
class MaintenanceWindowAdmin(admin.ModelAdmin):
    list_display = ("title", "organization", "starts_at", "ends_at")
    search_fields = ("title", "organization__name")


@admin.register(MonitorPausePeriod)
class MonitorPausePeriodAdmin(admin.ModelAdmin):
    list_display = ("monitor", "started_at", "ended_at")
