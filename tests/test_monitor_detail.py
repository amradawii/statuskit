from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone

import pytest
from django.urls import reverse
from freezegun import freeze_time

from checks.models import CheckResult
from incidents.models import Incident
from metrics.models import DailyRollup
from monitors.models import Monitor
from tests.factories import MembershipFactory, MonitorFactory


@pytest.mark.django_db
@freeze_time("2022-02-26 19:00:00")
def test_monitor_detail_renders_banner_svg_chart_uptime_checks_and_ssl(client):
    membership = MembershipFactory()
    now = datetime(2022, 2, 26, 19, 0, 0, tzinfo=dt_timezone.utc)
    monitor = MonitorFactory(
        organization=membership.organization,
        name="Storefront HTTPS",
        monitor_type=Monitor.TYPE_HTTP,
        target="https://store.example.com/",
        state=Monitor.STATE_DOWN,
        last_checked_at=now - timedelta(seconds=40),
        last_response_ms=310,
        last_cause="The server returned HTTP 502 (expected 200).",
        ssl_expires_at=now + timedelta(days=6),
        ssl_issuer="Let's Encrypt (R3)",
        ssl_subject="store.example.com",
    )
    Monitor.objects.filter(pk=monitor.pk).update(created_at=now - timedelta(days=40))

    for i, ms in enumerate([120, 145, 190, 310]):
        CheckResult.objects.create(
            monitor=monitor,
            checked_at=now - timedelta(hours=3 - i),
            ok=(i < 3),
            status_code=200 if i < 3 else 502,
            response_ms=ms,
            cause="" if i < 3 else "The server returned HTTP 502 (expected 200).",
        )

    DailyRollup.objects.create(
        monitor=monitor,
        date=date(2022, 2, 10),
        up_seconds=86400,
        down_seconds=0,
        avg_ms=135,
        p95_ms=210,
    )

    Incident.objects.create(
        organization=membership.organization,
        monitor=monitor,
        title="Storefront HTTPS is down",
        cause="The server returned HTTP 502 (expected 200).",
        started_at=now - timedelta(minutes=15),
    )

    client.force_login(membership.user)
    resp = client.get(reverse("monitors:detail", args=[monitor.pk]))
    assert resp.status_code == 200
    body = resp.content.decode()

    assert "Monitor is down" in body
    assert "The server returned HTTP 502 (expected 200)." in body
    assert "Last 24 hours" in body
    assert "Last 90 days" in body
    assert "<polyline" in body
    assert "Let&#x27;s Encrypt (R3)" in body or "Let's Encrypt (R3)" in body
    assert "6 days" in body
    assert "Recent checks" in body
    assert "502" in body

    # Switch chart range via partial endpoint (7d & 30d).
    for rng in ("24h", "7d", "30d"):
        chart_resp = client.get(
            f"{reverse('monitors:chart_partial', args=[monitor.pk])}?range={rng}"
        )
        assert chart_resp.status_code == 200
        assert "<polyline" in chart_resp.content.decode()


@pytest.mark.django_db
def test_monitor_detail_enforces_org_isolation(client):
    m1 = MembershipFactory()
    m2 = MembershipFactory()
    foreign_monitor = MonitorFactory(organization=m2.organization)

    client.force_login(m1.user)
    assert (
        client.get(reverse("monitors:detail", args=[foreign_monitor.pk])).status_code
        == 404
    )
    assert (
        client.get(
            reverse("monitors:chart_partial", args=[foreign_monitor.pk])
        ).status_code
        == 404
    )
