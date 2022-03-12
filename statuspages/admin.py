from django.contrib import admin

from statuspages.models import StatusComponent, StatusPage, Subscriber


@admin.register(StatusPage)
class StatusPageAdmin(admin.ModelAdmin):
    list_display = ("title", "organization", "slug", "is_published", "updated_at")
    search_fields = ("title", "slug", "organization__name")


@admin.register(StatusComponent)
class StatusComponentAdmin(admin.ModelAdmin):
    list_display = ("label", "status_page", "monitor", "group_name", "position")
    list_filter = ("group_name",)


@admin.register(Subscriber)
class SubscriberAdmin(admin.ModelAdmin):
    list_display = ("email", "status_page", "is_confirmed", "unsubscribed_at")
    list_filter = ("is_confirmed",)
    search_fields = ("email", "status_page__slug")
