from django.contrib import admin

from checks.models import CheckResult


@admin.register(CheckResult)
class CheckResultAdmin(admin.ModelAdmin):
    list_display = (
        "monitor",
        "checked_at",
        "ok",
        "status_code",
        "response_ms",
        "region",
        "cause",
    )
    list_filter = ("ok", "region")
    search_fields = ("monitor__name", "cause")
