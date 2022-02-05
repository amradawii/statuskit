from dataclasses import dataclass
from typing import Optional

from django.db import transaction
from django.utils import timezone

from incidents.models import Incident, MonitorPausePeriod
from monitors.models import Monitor

EVENT_DOWN = "down"
EVENT_RECOVERED = "recovered"


@dataclass
class StateTransitionResult:
    previous_state: str
    new_state: str
    incident: Optional[Incident] = None
    queue_confirmation: bool = False
    event: Optional[str] = None


def pause_monitor(monitor: Monitor, now=None) -> Monitor:
    timestamp = now or timezone.now()
    with transaction.atomic():
        locked = Monitor.objects.select_for_update().get(pk=monitor.pk)
        if locked.state == Monitor.STATE_PAUSED:
            return locked
        locked.state = Monitor.STATE_PAUSED
        locked.next_check_at = None
        locked.consecutive_failures = 0
        locked.save(
            update_fields=[
                "state",
                "next_check_at",
                "consecutive_failures",
                "updated_at",
            ]
        )
        MonitorPausePeriod.objects.create(monitor=locked, started_at=timestamp)
    monitor.refresh_from_db()
    return monitor


def resume_monitor(monitor: Monitor, now=None) -> Monitor:
    timestamp = now or timezone.now()
    with transaction.atomic():
        locked = Monitor.objects.select_for_update().get(pk=monitor.pk)
        if locked.state != Monitor.STATE_PAUSED:
            return locked
        open_incident = (
            Incident.objects.filter(monitor=locked, resolved_at__isnull=True)
            .order_by("-started_at")
            .first()
        )
        locked.state = (
            Monitor.STATE_DOWN if open_incident is not None else Monitor.STATE_UP
        )
        locked.next_check_at = timestamp
        locked.consecutive_failures = 0
        locked.save(
            update_fields=[
                "state",
                "next_check_at",
                "consecutive_failures",
                "updated_at",
            ]
        )
        MonitorPausePeriod.objects.filter(monitor=locked, ended_at__isnull=True).update(
            ended_at=timestamp
        )
    monitor.refresh_from_db()
    return monitor


def enter_maintenance(monitor: Monitor) -> Monitor:
    with transaction.atomic():
        locked = Monitor.objects.select_for_update().get(pk=monitor.pk)
        if locked.state != Monitor.STATE_PAUSED:
            locked.state = Monitor.STATE_MAINTENANCE
            locked.consecutive_failures = 0
            locked.save(update_fields=["state", "consecutive_failures", "updated_at"])
    monitor.refresh_from_db()
    return monitor


def exit_maintenance(monitor: Monitor, now=None) -> Monitor:
    timestamp = now or timezone.now()
    with transaction.atomic():
        locked = Monitor.objects.select_for_update().get(pk=monitor.pk)
        if locked.state == Monitor.STATE_MAINTENANCE:
            open_incident = Incident.objects.filter(
                monitor=locked, resolved_at__isnull=True
            ).exists()
            locked.state = Monitor.STATE_DOWN if open_incident else Monitor.STATE_UP
            locked.next_check_at = timestamp
            locked.consecutive_failures = 0
            locked.save(
                update_fields=[
                    "state",
                    "next_check_at",
                    "consecutive_failures",
                    "updated_at",
                ]
            )
    monitor.refresh_from_db()
    return monitor


def apply_check_outcome(
    monitor: Monitor,
    outcome,
    *,
    checked_at,
    is_confirmation: bool = False,
) -> StateTransitionResult:
    """Apply Monitor state machine transitions inside an active select_for_update tx."""
    previous_state = monitor.state

    if previous_state == Monitor.STATE_PAUSED:
        return StateTransitionResult(
            previous_state=previous_state,
            new_state=previous_state,
        )

    if previous_state == Monitor.STATE_MAINTENANCE:
        monitor.consecutive_failures = 0
        return StateTransitionResult(
            previous_state=previous_state,
            new_state=previous_state,
        )

    if outcome.ok:
        monitor.consecutive_failures = 0
        if previous_state == Monitor.STATE_DOWN:
            monitor.state = Monitor.STATE_UP
            open_incidents = list(
                Incident.objects.filter(
                    monitor=monitor, resolved_at__isnull=True
                ).order_by("-started_at")
            )
            resolved_incident = None
            for inc in open_incidents:
                inc.status = Incident.STATUS_RESOLVED
                inc.resolved_at = checked_at
                inc.save(update_fields=["status", "resolved_at", "updated_at"])
                if resolved_incident is None:
                    resolved_incident = inc
            return StateTransitionResult(
                previous_state=previous_state,
                new_state=Monitor.STATE_UP,
                incident=resolved_incident,
                event=EVENT_RECOVERED,
            )
        return StateTransitionResult(
            previous_state=previous_state,
            new_state=previous_state,
        )

    # Check failed.
    monitor.consecutive_failures += 1

    if previous_state == Monitor.STATE_DOWN:
        return StateTransitionResult(
            previous_state=previous_state,
            new_state=Monitor.STATE_DOWN,
        )

    if monitor.consecutive_failures == 1 and not is_confirmation:
        return StateTransitionResult(
            previous_state=previous_state,
            new_state=Monitor.STATE_UP,
            queue_confirmation=True,
        )

    if monitor.consecutive_failures >= 2:
        monitor.state = Monitor.STATE_DOWN
        existing_open = (
            Incident.objects.filter(monitor=monitor, resolved_at__isnull=True)
            .order_by("-started_at")
            .first()
        )
        if existing_open is not None:
            return StateTransitionResult(
                previous_state=previous_state,
                new_state=Monitor.STATE_DOWN,
                incident=existing_open,
            )
        incident = Incident.objects.create(
            organization=monitor.organization,
            monitor=monitor,
            title=f"{monitor.name} is down",
            cause=outcome.cause[:255],
            status=Incident.STATUS_INVESTIGATING,
            started_at=checked_at,
        )
        return StateTransitionResult(
            previous_state=previous_state,
            new_state=Monitor.STATE_DOWN,
            incident=incident,
            event=EVENT_DOWN,
        )

    return StateTransitionResult(
        previous_state=previous_state,
        new_state=Monitor.STATE_UP,
    )
