import threading
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.conf import settings
from django.db import connections, transaction
from django.utils import timezone

from checks.models import CheckResult
from checks.tasks import (
    CONFIRMATION_RECHECK_DELAY_SECONDS,
    claim_due_monitors,
    dispatch_due_monitors,
    run_check_for_monitor,
)
from monitors.models import Monitor
from tests.factories import MonitorFactory
from tests.local_servers import run_local_http_server


def test_celery_beat_schedules_dispatcher_every_10_seconds():
    entry = settings.CELERY_BEAT_SCHEDULE["dispatch-due-monitors"]
    assert entry["task"] == "checks.tasks.dispatch_due_monitors"
    assert entry["schedule"] == 10.0


@pytest.mark.django_db(transaction=True)
def test_dispatch_due_monitors_selects_only_due_active_monitors():
    now = timezone.now()
    due_up = MonitorFactory(
        name="Due Up",
        state=Monitor.STATE_UP,
        interval_seconds=Monitor.INTERVAL_1M,
        next_check_at=now - timedelta(seconds=5),
    )
    due_down = MonitorFactory(
        name="Due Down",
        state=Monitor.STATE_DOWN,
        interval_seconds=Monitor.INTERVAL_5M,
        next_check_at=now - timedelta(seconds=1),
    )
    future = MonitorFactory(
        name="Future",
        state=Monitor.STATE_UP,
        next_check_at=now + timedelta(seconds=30),
    )
    paused = MonitorFactory(
        name="Paused",
        state=Monitor.STATE_PAUSED,
        next_check_at=now - timedelta(minutes=5),
    )

    queued = []
    with patch(
        "checks.tasks.run_check.delay", side_effect=lambda mid, **kw: queued.append(mid)
    ):
        dispatched = dispatch_due_monitors()

    assert set(dispatched) == {due_up.id, due_down.id}
    assert set(queued) == {due_up.id, due_down.id}
    assert future.id not in dispatched
    assert paused.id not in dispatched

    due_up.refresh_from_db()
    due_down.refresh_from_db()
    assert due_up.next_check_at >= now + timedelta(seconds=55)
    assert due_down.next_check_at >= now + timedelta(seconds=295)

    # A second immediate tick dispatches nothing because next_check_at was advanced.
    queued.clear()
    with patch(
        "checks.tasks.run_check.delay", side_effect=lambda mid, **kw: queued.append(mid)
    ):
        second_pass = dispatch_due_monitors()
    assert second_pass == []
    assert queued == []


@pytest.mark.django_db(transaction=True)
def test_dispatch_uses_skip_locked_to_prevent_double_dispatch_across_workers():
    now = timezone.now()
    m1 = MonitorFactory(
        name="Monitor One",
        next_check_at=now - timedelta(seconds=20),
    )
    m2 = MonitorFactory(
        name="Monitor Two",
        next_check_at=now - timedelta(seconds=10),
    )

    worker1_locked = threading.Event()
    release_worker1 = threading.Event()
    results = {}
    errors = []

    def worker_one():
        try:
            with transaction.atomic():
                ids = claim_due_monitors(batch_size=1)
                results["worker1"] = ids
                worker1_locked.set()
                release_worker1.wait(timeout=5)
        except Exception as exc:  # pragma: no cover
            errors.append(exc)
        finally:
            connections.close_all()

    def worker_two():
        try:
            with transaction.atomic():
                results["worker2"] = claim_due_monitors(batch_size=1)
        except Exception as exc:  # pragma: no cover
            errors.append(exc)
        finally:
            connections.close_all()

    t1 = threading.Thread(target=worker_one)
    t1.start()
    assert worker1_locked.wait(timeout=5)

    # While worker 1 holds a FOR UPDATE lock on m1, worker 2 skips m1 and claims m2.
    t2 = threading.Thread(target=worker_two)
    t2.start()
    t2.join(timeout=5)
    assert not t2.is_alive()

    release_worker1.set()
    t1.join(timeout=5)
    assert not t1.is_alive()
    assert errors == []

    assert results["worker1"] == [m1.id]
    assert results["worker2"] == [m2.id]
    assert set(results["worker1"]).isdisjoint(set(results["worker2"]))


@pytest.mark.django_db(transaction=True)
def test_dispatch_does_not_enqueue_if_transaction_rolls_back():
    MonitorFactory(next_check_at=timezone.now() - timedelta(seconds=5))
    queued = []

    with patch(
        "checks.tasks.run_check.delay", side_effect=lambda mid, **kw: queued.append(mid)
    ):
        with pytest.raises(RuntimeError):
            with transaction.atomic():
                dispatch_due_monitors()
                raise RuntimeError("Simulated database failure")

    assert queued == []


@pytest.mark.django_db(transaction=True)
def test_first_failure_queues_confirmation_recheck_after_20s():
    with run_local_http_server() as (base_url, _, _):
        monitor = MonitorFactory(
            monitor_type=Monitor.TYPE_HTTP,
            target=f"{base_url}/error",
            expected_status_code=200,
            interval_seconds=Monitor.INTERVAL_1M,
            state=Monitor.STATE_UP,
        )

        with patch("checks.tasks.run_check.apply_async") as mock_apply_async:
            result_id = run_check_for_monitor(monitor.id)

        assert result_id is not None
        result = CheckResult.objects.get(pk=result_id)
        assert result.ok is False
        assert result.status_code == 500

        monitor.refresh_from_db()
        assert monitor.consecutive_failures == 1
        assert monitor.state == Monitor.STATE_UP
        assert monitor.last_cause == "The server returned HTTP 500 (expected 200)."

        mock_apply_async.assert_called_once_with(
            args=(monitor.id,),
            kwargs={"is_confirmation": True},
            countdown=CONFIRMATION_RECHECK_DELAY_SECONDS,
        )

        # Confirmation re-check itself does not schedule another confirmation loop.
        with patch("checks.tasks.run_check.apply_async") as mock_second:
            run_check_for_monitor(monitor.id, is_confirmation=True)
        mock_second.assert_not_called()
        monitor.refresh_from_db()
        assert monitor.consecutive_failures == 2


@pytest.mark.django_db(transaction=True)
def test_passing_check_resets_consecutive_failures_without_recheck():
    with run_local_http_server() as (base_url, _, _):
        monitor = MonitorFactory(
            monitor_type=Monitor.TYPE_HTTP,
            target=f"{base_url}/ok",
            expected_status_code=200,
            consecutive_failures=1,
            last_cause="Previous transient error",
        )

        with patch("checks.tasks.run_check.apply_async") as mock_apply_async:
            result_id = run_check_for_monitor(monitor.id, is_confirmation=True)

        assert result_id is not None
        mock_apply_async.assert_not_called()
        monitor.refresh_from_db()
        assert monitor.consecutive_failures == 0
        assert monitor.last_cause == ""
        assert monitor.last_checked_at is not None
