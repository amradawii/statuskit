from django.contrib import admin

from statuspages.models import StatusComponent, StatusPage


@admin.register(StatusPage)
class StatusPageAdmin(admin.ModelAdmin):
    list_display = ("title", "organization", "slug", "is_published", "updated_at")
    search_fields = ("title", "slug", "organization__name")


@admin.register(StatusComponent)
class StatusComponentAdmin(admin.ModelAdmin):
    list_display = ("label", "status_page", "monitor", "group_name", "position")
    list_filter = ("group_name",)
