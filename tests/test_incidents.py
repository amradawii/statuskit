from datetime import datetime
from datetime import timezone as dt_timezone
from unittest.mock import patch

import pytest
from django.http import Http404
from freezegun import freeze_time

from accounts.models import get_org_object_or_404
from checks.runners import CheckOutcome
from checks.tasks import run_check_for_monitor
from incidents.models import Incident, MonitorPausePeriod, format_duration
from incidents.services import (
    enter_maintenance,
    exit_maintenance,
    pause_monitor,
    resume_monitor,
)
from monitors.models import Monitor
from tests.factories import MonitorFactory, OrganizationFactory


def _fail_outcome(cause="The server returned HTTP 500 (expected 200)."):
    return CheckOutcome(ok=False, status_code=500, response_ms=42, cause=cause)


def _ok_outcome():
    return CheckOutcome(ok=True, status_code=200, response_ms=25, cause="")


@pytest.mark.django_db(transaction=True)
def test_single_failure_does_not_open_incident_and_blip_recovers_cleanly():
    monitor = MonitorFactory(state=Monitor.STATE_UP)

    with patch("checks.tasks.run_check.apply_async") as mock_apply:
        run_check_for_monitor(monitor.id, check_fn=lambda m: _fail_outcome())

    monitor.refresh_from_db()
    assert monitor.state == Monitor.STATE_UP
    assert monitor.consecutive_failures == 1
    assert Incident.objects.count() == 0
    assert mock_apply.call_count == 1

    # Confirmation check succeeds: blip cleared with no incident ever opened.
    run_check_for_monitor(
        monitor.id, is_confirmation=True, check_fn=lambda m: _ok_outcome()
    )
    monitor.refresh_from_db()
    assert monitor.state == Monitor.STATE_UP
    assert monitor.consecutive_failures == 0
    assert Incident.objects.count() == 0


@pytest.mark.django_db(transaction=True)
def test_two_consecutive_failures_open_incident_and_recovery_resolves_with_duration():
    monitor = MonitorFactory(name="Checkout API", state=Monitor.STATE_UP)

    t0 = datetime(2022, 2, 5, 16, 0, 0, tzinfo=dt_timezone.utc)
    t1 = datetime(2022, 2, 5, 16, 0, 20, tzinfo=dt_timezone.utc)
    t2 = datetime(2022, 2, 5, 16, 1, 20, tzinfo=dt_timezone.utc)
    t3 = datetime(2022, 2, 5, 16, 7, 20, tzinfo=dt_timezone.utc)

    with patch("checks.tasks.run_check.apply_async"):
        run_check_for_monitor(monitor.id, check_fn=lambda m: _fail_outcome(), now=t0)
        run_check_for_monitor(
            monitor.id,
            is_confirmation=True,
            check_fn=lambda m: _fail_outcome("The server did not answer within 10 s."),
            now=t1,
        )

    monitor.refresh_from_db()
    assert monitor.state == Monitor.STATE_DOWN
    assert monitor.consecutive_failures == 2
    assert Incident.objects.count() == 1

    incident = Incident.objects.get()
    assert incident.organization == monitor.organization
    assert incident.monitor == monitor
    assert incident.title == "Checkout API is down"
    assert incident.cause == "The server did not answer within 10 s."
    assert incident.status == Incident.STATUS_INVESTIGATING
    assert incident.started_at == t1
    assert incident.resolved_at is None
    assert incident.is_open is True

    # Continued failures while down do not open duplicate incidents.
    run_check_for_monitor(monitor.id, check_fn=lambda m: _fail_outcome(), now=t2)
    assert Incident.objects.count() == 1

    # Passing check recovers the monitor and resolves the incident with duration.
    run_check_for_monitor(monitor.id, check_fn=lambda m: _ok_outcome(), now=t3)
    monitor.refresh_from_db()
    incident.refresh_from_db()

    assert monitor.state == Monitor.STATE_UP
    assert monitor.consecutive_failures == 0
    assert incident.is_open is False
    assert incident.status == Incident.STATUS_RESOLVED
    assert incident.resolved_at == t3
    assert incident.duration_seconds() == 420
    assert incident.duration_display == "7 m"


@pytest.mark.django_db(transaction=True)
def test_maintenance_state_suppresses_incidents_and_state_changes():
    monitor = MonitorFactory(state=Monitor.STATE_UP)
    enter_maintenance(monitor)
    assert monitor.state == Monitor.STATE_MAINTENANCE

    with patch("checks.tasks.run_check.apply_async") as mock_apply:
        run_check_for_monitor(monitor.id, check_fn=lambda m: _fail_outcome())
        run_check_for_monitor(
            monitor.id, is_confirmation=True, check_fn=lambda m: _fail_outcome()
        )

    monitor.refresh_from_db()
    assert monitor.state == Monitor.STATE_MAINTENANCE
    assert Incident.objects.count() == 0
    mock_apply.assert_not_called()

    exit_maintenance(monitor)
    assert monitor.state == Monitor.STATE_UP


@pytest.mark.django_db(transaction=True)
def test_pause_and_resume_record_pause_period():
    monitor = MonitorFactory(state=Monitor.STATE_UP)
    t_pause = datetime(2022, 2, 5, 10, 0, 0, tzinfo=dt_timezone.utc)
    t_resume = datetime(2022, 2, 5, 12, 30, 0, tzinfo=dt_timezone.utc)

    pause_monitor(monitor, now=t_pause)
    assert monitor.state == Monitor.STATE_PAUSED
    period = MonitorPausePeriod.objects.get(monitor=monitor)
    assert period.started_at == t_pause
    assert period.ended_at is None

    resume_monitor(monitor, now=t_resume)
    assert monitor.state == Monitor.STATE_UP
    period.refresh_from_db()
    assert period.ended_at == t_resume


@pytest.mark.django_db
def test_incident_org_isolation():
    org_a = OrganizationFactory()
    org_b = OrganizationFactory()
    mon_a = MonitorFactory(organization=org_a)
    incident = Incident.objects.create(
        organization=org_a, monitor=mon_a, title="Org A outage"
    )

    assert get_org_object_or_404(Incident, org_a, pk=incident.pk) == incident
    with pytest.raises(Http404):
        get_org_object_or_404(Incident, org_b, pk=incident.pk)


@freeze_time("2022-02-05 17:00:00")
def test_format_duration_variants():
    assert format_duration(45) == "45 s"
    assert format_duration(120) == "2 m"
    assert format_duration(125) == "2 m 5 s"
    assert format_duration(3660) == "1 h 1 m"
    assert format_duration(90000) == "1 d 1 h"
