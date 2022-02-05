from django.contrib import admin

from incidents.models import Incident, MonitorPausePeriod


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


@admin.register(MonitorPausePeriod)
class MonitorPausePeriodAdmin(admin.ModelAdmin):
    list_display = ("monitor", "started_at", "ended_at")
