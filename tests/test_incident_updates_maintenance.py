from datetime import date, datetime
from datetime import timezone as dt_timezone
from unittest.mock import patch

import pytest
from django.core import mail
from django.urls import reverse
from freezegun import freeze_time

from checks.runners import CheckOutcome
from checks.tasks import run_check_for_monitor
from incidents.models import Incident, MaintenanceWindow
from incidents.services import post_incident_update
from metrics.services import rollup_monitor_day
from monitors.models import Monitor
from statuspages.models import StatusComponent, StatusPage
from tests.factories import MembershipFactory, MonitorFactory, UserFactory


@pytest.mark.django_db
@freeze_time("2022-03-12 16:00:00")
def test_incident_update_timeline_order_on_dashboard_and_status_page(client):
    membership = MembershipFactory()
    org = membership.organization
    monitor = MonitorFactory(
        organization=org, name="Checkout", state=Monitor.STATE_DOWN
    )
    page = StatusPage.objects.create(
        organization=org, title="Acme Status", slug="acme-timeline", is_published=True
    )
    StatusComponent.objects.create(status_page=page, monitor=monitor)

    incident = Incident.objects.create(
        organization=org,
        monitor=monitor,
        title="Checkout is down",
        cause="The server returned HTTP 500 (expected 200).",
        started_at=datetime(2022, 3, 12, 15, 0, 0, tzinfo=dt_timezone.utc),
    )

    post_incident_update(
        incident,
        status=Incident.STATUS_INVESTIGATING,
        message="Investigating elevated error rates on checkout.",
        author=membership.user,
        created_at=datetime(2022, 3, 12, 15, 5, 0, tzinfo=dt_timezone.utc),
    )
    post_incident_update(
        incident,
        status=Incident.STATUS_IDENTIFIED,
        message="Identified a failing upstream payment gateway.",
        author=membership.user,
        created_at=datetime(2022, 3, 12, 15, 20, 0, tzinfo=dt_timezone.utc),
    )
    post_incident_update(
        incident,
        status=Incident.STATUS_MONITORING,
        message="Failover completed; monitoring recovery.",
        author=membership.user,
        created_at=datetime(2022, 3, 12, 15, 40, 0, tzinfo=dt_timezone.utc),
    )

    client.force_login(membership.user)

    # Post the final Resolved update via dashboard form.
    post_resp = client.post(
        reverse("incidents:detail", args=[incident.pk]),
        {
            "status": Incident.STATUS_RESOLVED,
            "message": "Checkout is fully operational again.",
        },
    )
    assert post_resp.status_code == 302

    incident.refresh_from_db()
    assert incident.status == Incident.STATUS_RESOLVED
    assert incident.resolved_at is not None

    # Timeline is newest-first: Resolved -> Monitoring -> Identified -> Investigating.
    statuses = list(incident.updates.values_list("status", flat=True))
    assert statuses == [
        Incident.STATUS_RESOLVED,
        Incident.STATUS_MONITORING,
        Incident.STATUS_IDENTIFIED,
        Incident.STATUS_INVESTIGATING,
    ]

    dash_body = client.get(
        reverse("incidents:detail", args=[incident.pk])
    ).content.decode()
    assert dash_body.index("Checkout is fully operational again.") < dash_body.index(
        "Investigating elevated error rates on checkout."
    )

    pub_body = client.get(
        reverse("public_status_page", args=["acme-timeline"])
    ).content.decode()
    assert "Checkout is fully operational again." in pub_body
    assert pub_body.index("Checkout is fully operational again.") < pub_body.index(
        "Investigating elevated error rates on checkout."
    )


@pytest.mark.django_db(transaction=True)
def test_maintenance_window_suppresses_alerts_and_excludes_uptime():
    membership = MembershipFactory(user=UserFactory(email="team@example.com"))
    org = membership.organization
    monitor = MonitorFactory(
        organization=org, name="Primary API", state=Monitor.STATE_UP
    )
    Monitor.objects.filter(pk=monitor.pk).update(
        created_at=datetime(2022, 3, 1, 0, 0, 0, tzinfo=dt_timezone.utc)
    )
    monitor.refresh_from_db()

    window = MaintenanceWindow.objects.create(
        organization=org,
        title="Postgres 14 minor upgrade",
        description="Expected 2-hour maintenance window.",
        starts_at=datetime(2022, 3, 12, 2, 0, 0, tzinfo=dt_timezone.utc),
        ends_at=datetime(2022, 3, 12, 4, 0, 0, tzinfo=dt_timezone.utc),
    )
    window.monitors.add(monitor)

    fail = CheckOutcome(
        ok=False,
        status_code=503,
        response_ms=25,
        cause="The server returned HTTP 503 (expected 200).",
    )
    ssl_soon = CheckOutcome(
        ok=True,
        status_code=200,
        response_ms=15,
        ssl_expires_at=datetime(2022, 3, 15, 0, 0, 0, tzinfo=dt_timezone.utc),
    )

    # During maintenance window: failures do not open incidents or email the team.
    t_during = datetime(2022, 3, 12, 3, 0, 0, tzinfo=dt_timezone.utc)
    with patch("checks.tasks.run_check.apply_async") as mock_apply:
        run_check_for_monitor(monitor.id, check_fn=lambda m: fail, now=t_during)
        run_check_for_monitor(
            monitor.id, is_confirmation=True, check_fn=lambda m: fail, now=t_during
        )
        run_check_for_monitor(monitor.id, check_fn=lambda m: ssl_soon, now=t_during)

    assert Incident.objects.count() == 0
    assert len(mail.outbox) == 0
    mock_apply.assert_not_called()

    # Commit 9 rollup engine automatically queries MaintenanceWindow!
    with freeze_time("2022-03-13 01:00:00"):
        rollup = rollup_monitor_day(monitor, date(2022, 3, 12))
    assert rollup.maintenance_seconds == 7200
    assert rollup.down_seconds == 0
    assert rollup.up_seconds == 86400 - 7200
    assert rollup.uptime_pct == 100.0


@pytest.mark.django_db
@freeze_time("2022-03-12 03:00:00")
def test_status_page_shows_active_maintenance_and_org_isolation(client):
    m1 = MembershipFactory()
    m2 = MembershipFactory()
    mon = MonitorFactory(
        organization=m1.organization, name="API", state=Monitor.STATE_UP
    )
    page = StatusPage.objects.create(
        organization=m1.organization,
        title="M1 Status",
        slug="m1-maint",
        is_published=True,
    )
    StatusComponent.objects.create(status_page=page, monitor=mon)

    window = MaintenanceWindow.objects.create(
        organization=m1.organization,
        title="Router replacement",
        starts_at=datetime(2022, 3, 12, 2, 0, 0, tzinfo=dt_timezone.utc),
        ends_at=datetime(2022, 3, 12, 4, 0, 0, tzinfo=dt_timezone.utc),
    )

    pub_body = client.get(
        reverse("public_status_page", args=["m1-maint"])
    ).content.decode()
    assert "Scheduled maintenance in progress" in pub_body
    assert "Router replacement" in pub_body
    assert "In progress" in pub_body

    # Org 2 cannot delete Org 1's maintenance window.
    client.force_login(m2.user)
    assert (
        client.post(
            reverse("incidents:maintenance_delete", args=[window.pk])
        ).status_code
        == 404
    )
    assert MaintenanceWindow.objects.filter(pk=window.pk).exists()
