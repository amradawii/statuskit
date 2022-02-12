from django.contrib import admin

from metrics.models import DailyRollup


@admin.register(DailyRollup)
class DailyRollupAdmin(admin.ModelAdmin):
    list_display = (
        "monitor",
        "date",
        "up_seconds",
        "down_seconds",
        "maintenance_seconds",
        "avg_ms",
        "p95_ms",
    )
    list_filter = ("date",)
    search_fields = ("monitor__name",)
