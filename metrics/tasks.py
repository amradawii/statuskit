from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from metrics.services import (
    RAW_CHECK_RETENTION_DAYS,
    purge_old_check_results,
    rollup_all_monitors_for_date,
)


@shared_task(name="metrics.tasks.rollup_daily_metrics")
def rollup_daily_metrics():
    now = timezone.now()
    yesterday = now.date() - timedelta(days=1)
    updated_yesterday = rollup_all_monitors_for_date(yesterday, now=now)
    updated_today = rollup_all_monitors_for_date(now.date(), now=now)
    return {"yesterday": updated_yesterday, "today": updated_today}


@shared_task(name="metrics.tasks.enforce_check_retention")
def enforce_check_retention(retention_days=RAW_CHECK_RETENTION_DAYS):
    return purge_old_check_results(retention_days=retention_days)
