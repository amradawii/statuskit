from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from accounts.models import OrganizationScopedModel


def format_duration(seconds):
    total = max(0, int(seconds))
    if total < 60:
        return f"{total} s"
    minutes, rem_secs = divmod(total, 60)
    if minutes < 60:
        return f"{minutes} m" if rem_secs == 0 else f"{minutes} m {rem_secs} s"
    hours, rem_mins = divmod(minutes, 60)
    if hours < 24:
        return f"{hours} h {rem_mins} m" if rem_mins else f"{hours} h"
    days, rem_hours = divmod(hours, 24)
    return f"{days} d {rem_hours} h" if rem_hours else f"{days} d"


class Incident(OrganizationScopedModel):
    STATUS_INVESTIGATING = "investigating"
    STATUS_IDENTIFIED = "identified"
    STATUS_MONITORING = "monitoring"
    STATUS_RESOLVED = "resolved"
    STATUS_CHOICES = [
        (STATUS_INVESTIGATING, "Investigating"),
        (STATUS_IDENTIFIED, "Identified"),
        (STATUS_MONITORING, "Monitoring"),
        (STATUS_RESOLVED, "Resolved"),
    ]

    monitor = models.ForeignKey(
        "monitors.Monitor",
        on_delete=models.CASCADE,
        related_name="incidents",
        null=True,
        blank=True,
    )
    title = models.CharField(max_length=200)
    cause = models.CharField(max_length=255, blank=True, default="")
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_INVESTIGATING,
    )
    started_at = models.DateTimeField(default=timezone.now)
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-started_at", "-id"]
        indexes = [
            models.Index(fields=["organization", "-started_at"]),
            models.Index(fields=["monitor", "resolved_at"]),
        ]

    def __str__(self):
        return f"{self.title} ({self.get_status_display()})"

    @property
    def is_open(self):
        return self.resolved_at is None

    def duration_seconds(self, now=None):
        end = self.resolved_at or now or timezone.now()
        return max(0, int((end - self.started_at).total_seconds()))

    @property
    def duration_display(self):
        return format_duration(self.duration_seconds())


class MonitorPausePeriod(models.Model):
    """Records when a monitor was paused so uptime math excludes paused time."""

    monitor = models.ForeignKey(
        "monitors.Monitor",
        on_delete=models.CASCADE,
        related_name="pause_periods",
    )
    started_at = models.DateTimeField(default=timezone.now)
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-started_at", "-id"]
        indexes = [
            models.Index(fields=["monitor", "started_at"]),
        ]

    def __str__(self):
        return f"{self.monitor.name} paused at {self.started_at:%Y-%m-%d %H:%M}"


class IncidentUpdate(models.Model):
    incident = models.ForeignKey(
        Incident,
        on_delete=models.CASCADE,
        related_name="updates",
    )
    status = models.CharField(
        max_length=20,
        choices=Incident.STATUS_CHOICES,
    )
    message = models.TextField()
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="incident_updates",
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.incident.title} — {self.get_status_display()}"


class MaintenanceWindow(OrganizationScopedModel):
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, default="")
    monitors = models.ManyToManyField(
        "monitors.Monitor",
        related_name="maintenance_windows",
        blank=True,
    )
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-starts_at", "-id"]
        indexes = [
            models.Index(fields=["organization", "starts_at", "ends_at"]),
        ]

    def __str__(self):
        return f"{self.title} ({self.starts_at:%Y-%m-%d %H:%M} UTC)"

    def clean(self):
        super().clean()
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValidationError({"ends_at": "End time must be after the start time."})

    def is_active(self, now=None):
        current = now or timezone.now()
        return self.starts_at <= current < self.ends_at

    def is_upcoming(self, now=None):
        current = now or timezone.now()
        return current < self.starts_at
