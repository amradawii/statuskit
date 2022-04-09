import os
import uuid

from django.core.exceptions import ValidationError
from django.db import models

from accounts.models import OrganizationScopedModel
from statuspages.branding import DEFAULT_ACCENT_COLOR


def logo_upload_path(instance, filename):
    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp"):
        ext = ".png"
    return f"statuspage_logos/{uuid.uuid4().hex}{ext}"


class StatusPage(OrganizationScopedModel):
    title = models.CharField(max_length=120)
    slug = models.SlugField(max_length=120, unique=True)
    description = models.TextField(blank=True, default="")
    logo = models.ImageField(upload_to=logo_upload_path, blank=True, default="")
    accent_color = models.CharField(max_length=7, default=DEFAULT_ACCENT_COLOR)
    is_published = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["title", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization"],
                name="unique_status_page_per_organization",
            )
        ]

    def __str__(self):
        return f"{self.title} (/s/{self.slug}/)"

    @property
    def logo_filename(self):
        if not self.logo:
            return ""
        return os.path.basename(self.logo.name)


class StatusComponent(models.Model):
    status_page = models.ForeignKey(
        StatusPage,
        on_delete=models.CASCADE,
        related_name="components",
    )
    monitor = models.ForeignKey(
        "monitors.Monitor",
        on_delete=models.CASCADE,
        related_name="status_components",
    )
    display_name = models.CharField(max_length=120, blank=True, default="")
    group_name = models.CharField(max_length=80, blank=True, default="")
    position = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["group_name", "position", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["status_page", "monitor"],
                name="unique_monitor_per_status_page",
            )
        ]

    def __str__(self):
        return self.label

    @property
    def label(self):
        return self.display_name.strip() or self.monitor.name

    def clean(self):
        super().clean()
        if (
            self.status_page_id
            and self.monitor_id
            and self.monitor.organization_id != self.status_page.organization_id
        ):
            raise ValidationError(
                "You can only add monitors from your own organization."
            )


class Subscriber(models.Model):
    status_page = models.ForeignKey(
        StatusPage,
        on_delete=models.CASCADE,
        related_name="subscribers",
    )
    email = models.EmailField()
    is_confirmed = models.BooleanField(default=False)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    unsubscribed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["status_page", "email"],
                name="unique_subscriber_per_status_page",
            )
        ]

    def __str__(self):
        return f"{self.email} ({self.status_page.slug})"

    @property
    def is_active(self):
        return self.is_confirmed and self.unsubscribed_at is None
