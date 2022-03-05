from django.core.exceptions import ValidationError
from django.db import models

from accounts.models import OrganizationScopedModel


class StatusPage(OrganizationScopedModel):
    title = models.CharField(max_length=120)
    slug = models.SlugField(max_length=120, unique=True)
    description = models.TextField(blank=True, default="")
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
