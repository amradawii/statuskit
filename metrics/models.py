from django.db import models


class DailyRollup(models.Model):
    monitor = models.ForeignKey(
        "monitors.Monitor",
        on_delete=models.CASCADE,
        related_name="daily_rollups",
    )
    date = models.DateField()
    up_seconds = models.PositiveIntegerField(default=0)
    down_seconds = models.PositiveIntegerField(default=0)
    maintenance_seconds = models.PositiveIntegerField(default=0)
    paused_seconds = models.PositiveIntegerField(default=0)
    incident_count = models.PositiveIntegerField(default=0)
    avg_ms = models.PositiveIntegerField(null=True, blank=True)
    p95_ms = models.PositiveIntegerField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["date"]
        constraints = [
            models.UniqueConstraint(
                fields=["monitor", "date"],
                name="unique_daily_rollup_per_monitor_date",
            )
        ]
        indexes = [
            models.Index(fields=["monitor", "date"]),
        ]

    def __str__(self):
        return f"{self.monitor.name} ({self.date:%Y-%m-%d})"

    @property
    def monitored_seconds(self):
        return self.up_seconds + self.down_seconds

    @property
    def uptime_pct(self):
        total = self.monitored_seconds
        if total == 0:
            return None
        return round((self.up_seconds / total) * 100.0, 3)
