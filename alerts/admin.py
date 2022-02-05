from django.contrib import admin

from alerts.models import AlertLog


@admin.register(AlertLog)
class AlertLogAdmin(admin.ModelAdmin):
    list_display = ("monitor", "organization", "alert_type", "subject", "sent_at")
    list_filter = ("alert_type",)
    search_fields = ("monitor__name", "subject", "recipients")
