from django.contrib import admin

from monitors.models import Monitor


@admin.register(Monitor)
class MonitorAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "organization",
        "monitor_type",
        "target",
        "interval_seconds",
        "state",
        "next_check_at",
    )
    list_filter = ("monitor_type", "state", "interval_seconds")
    search_fields = ("name", "target", "organization__name")
