from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone

import pytest
from freezegun import freeze_time

from checks.models import CheckResult
from incidents.models import Incident, MonitorPausePeriod
from metrics.models import DailyRollup
from metrics.services import (
    compute_rolling_uptime_pct,
    compute_uptime_window,
    purge_old_check_results,
    rollup_monitor_day,
    utc_day_bounds,
)
from metrics.tasks import enforce_check_retention, rollup_daily_metrics
from monitors.models import Monitor
from tests.factories import MonitorFactory


def _create_monitor_at(created_at, **kwargs):
    monitor = MonitorFactory(**kwargs)
    Monitor.objects.filter(pk=monitor.pk).update(created_at=created_at)
    monitor.refresh_from_db()
    return monitor


@pytest.mark.django_db
@freeze_time("2022-02-12 12:00:00")
def test_partial_day_time_based_uptime_excludes_unelapsed_hours():
    created = datetime(2022, 2, 1, 0, 0, 0, tzinfo=dt_timezone.utc)
    monitor = _create_monitor_at(created)

    # 30-minute incident out of 12 elapsed hours (43,200 s) -> 41,400 / 43,200 = 95.833%
    Incident.objects.create(
        organization=monitor.organization,
        monitor=monitor,
        title="Mid-morning outage",
        started_at=datetime(2022, 2, 12, 9, 0, 0, tzinfo=dt_timezone.utc),
        resolved_at=datetime(2022, 2, 12, 9, 30, 0, tzinfo=dt_timezone.utc),
        status=Incident.STATUS_RESOLVED,
    )

    rollup = rollup_monitor_day(monitor, date(2022, 2, 12))
    assert rollup.up_seconds == 41400
    assert rollup.down_seconds == 1800
    assert rollup.maintenance_seconds == 0
    assert rollup.incident_count == 1
    assert rollup.uptime_pct == 95.833


@pytest.mark.django_db
@freeze_time("2022-02-12 20:00:00")
def test_monitor_created_mid_day_uses_creation_time_as_denominator_start():
    # Created at 14:00 UTC, now is 20:00 UTC -> 6 hours (21,600 s) monitored.
    created = datetime(2022, 2, 12, 14, 0, 0, tzinfo=dt_timezone.utc)
    monitor = _create_monitor_at(created)

    # 1 hour downtime -> 5/6 = 83.333%
    Incident.objects.create(
        organization=monitor.organization,
        monitor=monitor,
        title="Afternoon blip",
        started_at=datetime(2022, 2, 12, 16, 0, 0, tzinfo=dt_timezone.utc),
        resolved_at=datetime(2022, 2, 12, 17, 0, 0, tzinfo=dt_timezone.utc),
        status=Incident.STATUS_RESOLVED,
    )

    rollup = rollup_monitor_day(monitor, date(2022, 2, 12))
    assert rollup.up_seconds == 18000
    assert rollup.down_seconds == 3600
    assert rollup.uptime_pct == 83.333

    # Day before monitor existed -> no data (None, not 0% or 100%).
    prior = rollup_monitor_day(monitor, date(2022, 2, 11))
    assert prior.monitored_seconds == 0
    assert prior.uptime_pct is None


@pytest.mark.django_db
@freeze_time("2022-02-12 18:00:00")
def test_scheduled_maintenance_and_paused_time_excluded_from_uptime():
    created = datetime(2022, 2, 1, 0, 0, 0, tzinfo=dt_timezone.utc)
    monitor = _create_monitor_at(created)

    # Outage from 02:00 to 04:00 completely inside a 01:00–05:00 maintenance window.
    Incident.objects.create(
        organization=monitor.organization,
        monitor=monitor,
        title="Outage during maintenance",
        started_at=datetime(2022, 2, 11, 2, 0, 0, tzinfo=dt_timezone.utc),
        resolved_at=datetime(2022, 2, 11, 4, 0, 0, tzinfo=dt_timezone.utc),
        status=Incident.STATUS_RESOLVED,
    )
    # Paused from 10:00 to 12:00 (2 hours = 7,200 s).
    MonitorPausePeriod.objects.create(
        monitor=monitor,
        started_at=datetime(2022, 2, 11, 10, 0, 0, tzinfo=dt_timezone.utc),
        ended_at=datetime(2022, 2, 11, 12, 0, 0, tzinfo=dt_timezone.utc),
    )

    maint = [
        (
            datetime(2022, 2, 11, 1, 0, 0, tzinfo=dt_timezone.utc),
            datetime(2022, 2, 11, 5, 0, 0, tzinfo=dt_timezone.utc),
        )
    ]
    rollup = rollup_monitor_day(monitor, date(2022, 2, 11), maintenance_intervals=maint)
    assert rollup.maintenance_seconds == 14400
    assert rollup.paused_seconds == 7200
    assert rollup.down_seconds == 0
    assert rollup.up_seconds == 86400 - 14400 - 7200
    assert rollup.uptime_pct == 100.0

    # Full-day maintenance -> no active monitored time -> None ("no data").
    day_start, day_end = utc_day_bounds(date(2022, 2, 10))
    full_maint = compute_uptime_window(
        monitor, day_start, day_end, maintenance_intervals=[(day_start, day_end)]
    )
    assert full_maint.monitored_seconds == 0
    assert full_maint.uptime_pct is None


@pytest.mark.django_db
@freeze_time("2022-02-12 18:00:00")
def test_incident_spanning_midnight_splits_cleanly_and_computes_avg_p95():
    created = datetime(2022, 2, 1, 0, 0, 0, tzinfo=dt_timezone.utc)
    monitor = _create_monitor_at(created)

    # 30 min before midnight on Feb 10 + 30 min after midnight on Feb 11.
    Incident.objects.create(
        organization=monitor.organization,
        monitor=monitor,
        title="Midnight outage",
        started_at=datetime(2022, 2, 10, 23, 30, 0, tzinfo=dt_timezone.utc),
        resolved_at=datetime(2022, 2, 11, 0, 30, 0, tzinfo=dt_timezone.utc),
        status=Incident.STATUS_RESOLVED,
    )

    # Create 20 checks on Feb 11 with response times 10..200 ms (p95 = 190 ms).
    base_time = datetime(2022, 2, 11, 6, 0, 0, tzinfo=dt_timezone.utc)
    for i in range(1, 21):
        CheckResult.objects.create(
            monitor=monitor,
            checked_at=base_time + timedelta(minutes=i),
            ok=True,
            status_code=200,
            response_ms=i * 10,
        )

    r10 = rollup_monitor_day(monitor, date(2022, 2, 10))
    r11 = rollup_monitor_day(monitor, date(2022, 2, 11))
    assert r10.down_seconds == 1800
    assert r11.down_seconds == 1800
    assert r11.avg_ms == 105
    assert r11.p95_ms == 190


@pytest.mark.django_db
@freeze_time("2022-02-12 18:00:00")
def test_nightly_rollup_task_and_30_day_retention_preserves_rollups():
    created = datetime(2021, 10, 1, 0, 0, 0, tzinfo=dt_timezone.utc)
    monitor = _create_monitor_at(created)

    # Old raw check (45 days old -> purged) and recent raw check (5 days old -> kept).
    old_check = CheckResult.objects.create(
        monitor=monitor,
        checked_at=datetime(2021, 12, 28, 12, 0, 0, tzinfo=dt_timezone.utc),
        ok=True,
        response_ms=120,
    )
    recent_check = CheckResult.objects.create(
        monitor=monitor,
        checked_at=datetime(2022, 2, 7, 12, 0, 0, tzinfo=dt_timezone.utc),
        ok=True,
        response_ms=80,
    )
    # Old DailyRollup (100 days old -> kept forever!).
    old_rollup = DailyRollup.objects.create(
        monitor=monitor,
        date=date(2021, 11, 4),
        up_seconds=86400,
        down_seconds=0,
    )

    summary = rollup_daily_metrics()
    assert summary["yesterday"] == 1
    assert summary["today"] == 1
    assert DailyRollup.objects.filter(monitor=monitor, date=date(2022, 2, 11)).exists()
    assert DailyRollup.objects.filter(monitor=monitor, date=date(2022, 2, 12)).exists()

    deleted = enforce_check_retention()
    assert deleted == 1
    assert not CheckResult.objects.filter(pk=old_check.pk).exists()
    assert CheckResult.objects.filter(pk=recent_check.pk).exists()
    assert DailyRollup.objects.filter(pk=old_rollup.pk).exists()
    assert purge_old_check_results() == 0

    pct_90 = compute_rolling_uptime_pct(monitor, 90)
    assert pct_90 == 100.0
