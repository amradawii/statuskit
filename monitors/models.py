from urllib.parse import urlparse

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from accounts.models import OrganizationScopedModel
from checks.safety import BlockedTargetError, validate_target_hostname


def parse_host_and_port(target, default_port=None):
    """Parse 'host:port', '[ipv6]:port', 'host', or 'https://host[:port]'."""
    raw = (target or "").strip()
    if not raw:
        raise ValueError("Target is empty.")

    if "://" in raw:
        parsed = urlparse(raw)
        host = parsed.hostname
        port = parsed.port if parsed.port is not None else default_port
        if not host:
            raise ValueError("Missing hostname.")
        return host, port

    if raw.startswith("["):
        if "]" not in raw:
            raise ValueError("Invalid IPv6 host format.")
        host_part, remainder = raw[1:].split("]", 1)
        host = host_part.strip()
        if not host:
            raise ValueError("Missing hostname.")
        if remainder == "":
            port = default_port
        elif remainder.startswith(":"):
            port_str = remainder[1:]
            if not port_str.isdigit():
                raise ValueError("Port must be a number.")
            port = int(port_str)
        else:
            raise ValueError("Invalid host and port format.")
        return host, port

    if ":" in raw:
        host, port_str = raw.rsplit(":", 1)
        host = host.strip()
        if not host or not port_str.isdigit():
            raise ValueError("Invalid host and port format.")
        return host, int(port_str)

    if "/" in raw or " " in raw:
        raise ValueError("Invalid hostname.")
    return raw, default_port


class Monitor(OrganizationScopedModel):
    TYPE_HTTP = "http"
    TYPE_KEYWORD = "keyword"
    TYPE_SSL = "ssl"
    TYPE_TCP = "tcp"
    TYPE_CHOICES = [
        (TYPE_HTTP, "HTTP / HTTPS"),
        (TYPE_KEYWORD, "Keyword"),
        (TYPE_SSL, "SSL Certificate"),
        (TYPE_TCP, "TCP Port"),
    ]

    INTERVAL_1M = 60
    INTERVAL_3M = 180
    INTERVAL_5M = 300
    INTERVAL_15M = 900
    INTERVAL_CHOICES = [
        (INTERVAL_1M, "Every 1 minute"),
        (INTERVAL_3M, "Every 3 minutes"),
        (INTERVAL_5M, "Every 5 minutes"),
        (INTERVAL_15M, "Every 15 minutes"),
    ]

    STATE_UP = "up"
    STATE_DOWN = "down"
    STATE_PAUSED = "paused"
    STATE_MAINTENANCE = "maintenance"
    STATE_CHOICES = [
        (STATE_UP, "Operational"),
        (STATE_DOWN, "Down"),
        (STATE_PAUSED, "Paused"),
        (STATE_MAINTENANCE, "Maintenance"),
    ]

    name = models.CharField(max_length=120)
    monitor_type = models.CharField(
        max_length=20,
        choices=TYPE_CHOICES,
        default=TYPE_HTTP,
    )
    target = models.CharField(max_length=500)
    interval_seconds = models.PositiveIntegerField(
        choices=INTERVAL_CHOICES,
        default=INTERVAL_1M,
    )
    timeout_seconds = models.PositiveSmallIntegerField(default=10)
    expected_status_code = models.PositiveSmallIntegerField(default=200)
    keyword = models.CharField(max_length=255, blank=True, default="")
    keyword_should_exist = models.BooleanField(default=True)
    follow_redirects = models.BooleanField(default=True)

    state = models.CharField(
        max_length=20,
        choices=STATE_CHOICES,
        default=STATE_UP,
    )
    next_check_at = models.DateTimeField(
        null=True,
        blank=True,
        default=timezone.now,
        db_index=True,
    )
    last_checked_at = models.DateTimeField(null=True, blank=True)
    last_response_ms = models.PositiveIntegerField(null=True, blank=True)
    last_cause = models.CharField(max_length=255, blank=True, default="")
    consecutive_failures = models.PositiveSmallIntegerField(default=0)

    ssl_expires_at = models.DateTimeField(null=True, blank=True)
    ssl_issuer = models.CharField(max_length=255, blank=True, default="")
    ssl_subject = models.CharField(max_length=255, blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "id"]
        indexes = [
            models.Index(fields=["organization", "name"]),
            models.Index(fields=["state", "next_check_at"]),
        ]

    def __str__(self):
        return f"{self.name} ({self.get_monitor_type_display()})"

    @property
    def is_paused(self):
        return self.state == self.STATE_PAUSED

    def pause(self):
        self.state = self.STATE_PAUSED
        self.next_check_at = None
        self.consecutive_failures = 0
        self.save(
            update_fields=[
                "state",
                "next_check_at",
                "consecutive_failures",
                "updated_at",
            ]
        )

    def resume(self, now=None):
        self.state = self.STATE_UP
        self.next_check_at = now or timezone.now()
        self.consecutive_failures = 0
        self.save(
            update_fields=[
                "state",
                "next_check_at",
                "consecutive_failures",
                "updated_at",
            ]
        )

    def parsed_host_port(self):
        if self.monitor_type == self.TYPE_SSL:
            return parse_host_and_port(self.target, default_port=443)
        if self.monitor_type == self.TYPE_TCP:
            return parse_host_and_port(self.target, default_port=None)
        parsed = urlparse(self.target)
        default_port = 443 if parsed.scheme == "https" else 80
        return parsed.hostname, parsed.port or default_port

    def clean(self):
        super().clean()
        errors = {}
        self.target = (self.target or "").strip()
        self.name = (self.name or "").strip()
        self.keyword = (self.keyword or "").strip()

        if self.timeout_seconds < 1 or self.timeout_seconds > 30:
            errors["timeout_seconds"] = "Timeout must be between 1 and 30 seconds."

        if self.expected_status_code < 100 or self.expected_status_code > 599:
            errors["expected_status_code"] = (
                "Expected HTTP status code must be between 100 and 599."
            )

        if self.monitor_type in (self.TYPE_HTTP, self.TYPE_KEYWORD):
            parsed = urlparse(self.target)
            if parsed.scheme not in ("http", "https") or not parsed.hostname:
                errors["target"] = "Enter a full http:// or https:// URL."
            if self.monitor_type == self.TYPE_KEYWORD and not self.keyword:
                errors["keyword"] = "Enter the keyword text to check for."
        elif self.monitor_type == self.TYPE_SSL:
            try:
                host, port = parse_host_and_port(self.target, default_port=443)
            except ValueError:
                errors["target"] = (
                    "Enter a domain name such as example.com or example.com:443."
                )
            else:
                if not host or port is None or port < 1 or port > 65535:
                    errors["target"] = (
                        "Enter a valid domain name and port between 1 and 65535."
                    )
        elif self.monitor_type == self.TYPE_TCP:
            try:
                host, port = parse_host_and_port(self.target, default_port=None)
            except ValueError:
                errors["target"] = "Enter a host and port such as example.com:5432."
            else:
                if not host or port is None or port < 1 or port > 65535:
                    errors["target"] = (
                        "Enter a host and port between 1 and 65535 "
                        "(for example, example.com:5432)."
                    )

        if "target" not in errors:
            try:
                host, _ = self.parsed_host_port()
                if host:
                    validate_target_hostname(host)
            except BlockedTargetError as exc:
                errors["target"] = str(exc)
            except ValueError:
                pass

        if errors:
            raise ValidationError(errors)
