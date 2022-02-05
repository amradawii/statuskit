from django.db import models
from django.utils import timezone

from accounts.models import OrganizationScopedModel


class AlertLog(OrganizationScopedModel):
    TYPE_DOWN = "down"
    TYPE_RECOVERED = "recovered"
    TYPE_SSL_EXPIRY = "ssl_expiry"
    TYPE_CHOICES = [
        (TYPE_DOWN, "Monitor down"),
        (TYPE_RECOVERED, "Monitor recovered"),
        (TYPE_SSL_EXPIRY, "SSL expiring soon"),
    ]

    monitor = models.ForeignKey(
        "monitors.Monitor",
        on_delete=models.CASCADE,
        related_name="alert_logs",
    )
    incident = models.ForeignKey(
        "incidents.Incident",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="alert_logs",
    )
    alert_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    dedupe_key = models.CharField(max_length=255, unique=True)
    recipients = models.TextField()
    subject = models.CharField(max_length=255)
    sent_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-sent_at", "-id"]
        indexes = [
            models.Index(fields=["organization", "-sent_at"]),
        ]

    def __str__(self):
        return f"{self.get_alert_type_display()}: {self.monitor.name}"
