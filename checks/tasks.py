from datetime import timedelta

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from alerts.services import get_ssl_warning_threshold
from alerts.tasks import send_incident_alert_task, send_ssl_expiry_warning_task
from checks.runners import execute_check, record_check_result
from incidents.services import (
    EVENT_DOWN,
    EVENT_RECOVERED,
    apply_check_outcome,
    is_monitor_in_maintenance,
)
from monitors.models import Monitor
from statuspages.tasks import notify_subscribers_task

CONFIRMATION_RECHECK_DELAY_SECONDS = 20
DISPATCH_BATCH_SIZE = 100


def _enqueue_check(monitor_id, *, is_confirmation=False, countdown=None):
    if countdown is not None:
        run_check.apply_async(
            args=(monitor_id,),
            kwargs={"is_confirmation": is_confirmation},
            countdown=countdown,
        )
    else:
        run_check.delay(monitor_id, is_confirmation=is_confirmation)


def claim_due_monitors(now=None, batch_size=DISPATCH_BATCH_SIZE):
    """Select due monitors with SKIP LOCKED and advance next_check_at atomically."""
    current = now or timezone.now()
    due_monitors = list(
        Monitor.objects.select_for_update(skip_locked=True)
        .exclude(state=Monitor.STATE_PAUSED)
        .filter(next_check_at__isnull=False, next_check_at__lte=current)
        .order_by("next_check_at", "id")[:batch_size]
    )
    if not due_monitors:
        return []

    for monitor in due_monitors:
        monitor.next_check_at = current + timedelta(seconds=monitor.interval_seconds)
        monitor.updated_at = current

    Monitor.objects.bulk_update(due_monitors, ["next_check_at", "updated_at"])
    return [monitor.id for monitor in due_monitors]


@shared_task(name="checks.tasks.dispatch_due_monitors")
def dispatch_due_monitors(batch_size=DISPATCH_BATCH_SIZE):
    """Pick due monitors from Postgres with SKIP LOCKED and queue checks on commit."""
    with transaction.atomic():
        dispatched_ids = claim_due_monitors(batch_size=batch_size)
        if dispatched_ids:
            transaction.on_commit(
                lambda ids=dispatched_ids: [_enqueue_check(mid) for mid in ids]
            )
    return dispatched_ids


def run_check_for_monitor(
    monitor_id,
    *,
    is_confirmation=False,
    check_fn=execute_check,
    now=None,
):
    monitor = Monitor.objects.filter(pk=monitor_id).first()
    if monitor is None or monitor.state == Monitor.STATE_PAUSED:
        return None

    outcome = check_fn(monitor)
    checked_at = now or timezone.now()

    with transaction.atomic():
        locked_monitor = (
            Monitor.objects.select_for_update().filter(pk=monitor_id).first()
        )
        if locked_monitor is None or locked_monitor.state == Monitor.STATE_PAUSED:
            return None

        result = record_check_result(locked_monitor, outcome, checked_at=checked_at)

        locked_monitor.last_checked_at = checked_at
        locked_monitor.last_response_ms = outcome.response_ms
        locked_monitor.last_cause = "" if outcome.ok else outcome.cause[:255]

        if outcome.ssl_expires_at is not None:
            locked_monitor.ssl_expires_at = outcome.ssl_expires_at
            locked_monitor.ssl_issuer = outcome.ssl_issuer[:255]
            locked_monitor.ssl_subject = outcome.ssl_subject[:255]

        transition = apply_check_outcome(
            locked_monitor,
            outcome,
            checked_at=checked_at,
            is_confirmation=is_confirmation,
        )

        if transition.queue_confirmation:
            min_next = checked_at + timedelta(
                seconds=max(
                    locked_monitor.interval_seconds,
                    CONFIRMATION_RECHECK_DELAY_SECONDS * 2,
                )
            )
            if (
                locked_monitor.next_check_at is None
                or locked_monitor.next_check_at < min_next
            ):
                locked_monitor.next_check_at = min_next

        locked_monitor.save(
            update_fields=[
                "state",
                "last_checked_at",
                "last_response_ms",
                "last_cause",
                "ssl_expires_at",
                "ssl_issuer",
                "ssl_subject",
                "consecutive_failures",
                "next_check_at",
                "updated_at",
            ]
        )

        if transition.queue_confirmation:
            transaction.on_commit(
                lambda mid=locked_monitor.id: _enqueue_check(
                    mid,
                    is_confirmation=True,
                    countdown=CONFIRMATION_RECHECK_DELAY_SECONDS,
                )
            )

        if (
            transition.event in (EVENT_DOWN, EVENT_RECOVERED)
            and transition.incident is not None
        ):
            transaction.on_commit(
                lambda iid=transition.incident.id, ev=transition.event: (
                    send_incident_alert_task.delay(iid, ev)
                )
            )
            transaction.on_commit(
                lambda iid=transition.incident.id: notify_subscribers_task.delay(iid)
            )

        if (
            locked_monitor.ssl_expires_at is not None
            and locked_monitor.state != Monitor.STATE_PAUSED
            and not is_monitor_in_maintenance(locked_monitor, now=checked_at)
        ):
            threshold = get_ssl_warning_threshold(
                locked_monitor.ssl_expires_at, now=checked_at
            )
            if threshold is not None:
                transaction.on_commit(
                    lambda mid=locked_monitor.id, th=threshold: (
                        send_ssl_expiry_warning_task.delay(mid, th)
                    )
                )

    return result.id


@shared_task(name="checks.tasks.run_check")
def run_check(monitor_id, is_confirmation=False):
    return run_check_for_monitor(monitor_id, is_confirmation=is_confirmation)
