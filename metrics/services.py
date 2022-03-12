import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from datetime import timezone as dt_timezone
from typing import Iterable, List, Optional, Tuple

from django.db.models import Q
from django.utils import timezone

from checks.models import CheckResult
from incidents.models import Incident, MaintenanceWindow, MonitorPausePeriod
from metrics.models import DailyRollup
from monitors.models import Monitor

RAW_CHECK_RETENTION_DAYS = 30

Interval = Tuple[datetime, datetime]


@dataclass
class WindowUptime:
    up_seconds: int
    down_seconds: int
    maintenance_seconds: int
    paused_seconds: int
    incident_count: int

    @property
    def monitored_seconds(self) -> int:
        return self.up_seconds + self.down_seconds

    @property
    def uptime_pct(self) -> Optional[float]:
        total = self.monitored_seconds
        if total == 0:
            return None
        return round((self.up_seconds / total) * 100.0, 3)


def clip_and_merge_intervals(
    intervals: Iterable[Interval],
    window_start: datetime,
    window_end: datetime,
) -> List[Interval]:
    clipped = []
    for start, end in intervals:
        s = max(start, window_start)
        e = min(end, window_end)
        if s < e:
            clipped.append((s, e))
    if not clipped:
        return []
    clipped.sort(key=lambda pair: pair[0])
    merged = [clipped[0]]
    for s, e in clipped[1:]:
        prev_s, prev_e = merged[-1]
        if s <= prev_e:
            merged[-1] = (prev_s, max(prev_e, e))
        else:
            merged.append((s, e))
    return merged


def subtract_intervals(
    base_intervals: Iterable[Interval],
    exclude_intervals: Iterable[Interval],
) -> List[Interval]:
    excludes = list(exclude_intervals)
    if not excludes:
        return list(base_intervals)
    remaining = list(base_intervals)
    for ex_start, ex_end in excludes:
        next_remaining = []
        for start, end in remaining:
            if ex_end <= start or ex_start >= end:
                next_remaining.append((start, end))
            else:
                if start < ex_start:
                    next_remaining.append((start, ex_start))
                if ex_end < end:
                    next_remaining.append((ex_end, end))
        remaining = next_remaining
    return remaining


def total_interval_seconds(intervals: Iterable[Interval]) -> int:
    total = sum((end - start).total_seconds() for start, end in intervals)
    return int(round(total))


def get_maintenance_intervals(
    monitor: Monitor, window_start: datetime, window_end: datetime
) -> List[Interval]:
    """Return scheduled maintenance intervals for a monitor in a window."""
    windows = (
        MaintenanceWindow.objects.filter(
            organization_id=monitor.organization_id,
            starts_at__lt=window_end,
            ends_at__gt=window_start,
        )
        .filter(Q(monitors=monitor) | Q(monitors__isnull=True))
        .distinct()
    )
    return [(w.starts_at, w.ends_at) for w in windows]


def _load_incident_intervals(
    monitor: Monitor, window_start: datetime, window_end: datetime, now: datetime
) -> Tuple[List[Interval], int]:
    incidents = Incident.objects.filter(
        monitor=monitor,
        started_at__lt=window_end,
    ).filter(Q(resolved_at__isnull=True) | Q(resolved_at__gt=window_start))
    intervals = []
    count = 0
    for inc in incidents:
        end = inc.resolved_at or now
        s = max(inc.started_at, window_start)
        e = min(end, window_end)
        if s < e:
            intervals.append((s, e))
            count += 1
    return intervals, count


def _load_pause_intervals(
    monitor: Monitor, window_start: datetime, window_end: datetime, now: datetime
) -> List[Interval]:
    periods = MonitorPausePeriod.objects.filter(
        monitor=monitor,
        started_at__lt=window_end,
    ).filter(Q(ended_at__isnull=True) | Q(ended_at__gt=window_start))
    return [(p.started_at, p.ended_at or now) for p in periods]


def compute_uptime_window(
    monitor: Monitor,
    window_start: datetime,
    window_end: datetime,
    *,
    now: Optional[datetime] = None,
    maintenance_intervals: Optional[Iterable[Interval]] = None,
    pause_intervals: Optional[Iterable[Interval]] = None,
) -> WindowUptime:
    current = now or timezone.now()
    effective_start = max(window_start, monitor.created_at)
    effective_end = min(window_end, current)

    if effective_start >= effective_end:
        return WindowUptime(
            up_seconds=0,
            down_seconds=0,
            maintenance_seconds=0,
            paused_seconds=0,
            incident_count=0,
        )

    observed = [(effective_start, effective_end)]

    raw_maint = (
        list(maintenance_intervals)
        if maintenance_intervals is not None
        else get_maintenance_intervals(monitor, effective_start, effective_end)
    )
    maint = clip_and_merge_intervals(raw_maint, effective_start, effective_end)
    maintenance_seconds = total_interval_seconds(maint)

    raw_pauses = (
        list(pause_intervals)
        if pause_intervals is not None
        else _load_pause_intervals(monitor, effective_start, effective_end, current)
    )
    pauses = clip_and_merge_intervals(raw_pauses, effective_start, effective_end)
    pauses_excl_maint = subtract_intervals(pauses, maint)
    paused_seconds = total_interval_seconds(pauses_excl_maint)

    excluded = clip_and_merge_intervals(
        maint + pauses_excl_maint, effective_start, effective_end
    )
    monitored = subtract_intervals(observed, excluded)
    monitored_total = total_interval_seconds(monitored)

    raw_incidents, incident_count = _load_incident_intervals(
        monitor, effective_start, effective_end, current
    )
    merged_incidents = clip_and_merge_intervals(
        raw_incidents, effective_start, effective_end
    )
    effective_down = subtract_intervals(merged_incidents, excluded)
    down_seconds = total_interval_seconds(effective_down)
    up_seconds = max(0, monitored_total - down_seconds)

    return WindowUptime(
        up_seconds=up_seconds,
        down_seconds=down_seconds,
        maintenance_seconds=maintenance_seconds,
        paused_seconds=paused_seconds,
        incident_count=incident_count,
    )


def compute_response_stats(
    monitor: Monitor, window_start: datetime, window_end: datetime
) -> Tuple[Optional[int], Optional[int]]:
    values = list(
        CheckResult.objects.filter(
            monitor=monitor,
            checked_at__gte=window_start,
            checked_at__lt=window_end,
            response_ms__isnull=False,
        ).values_list("response_ms", flat=True)
    )
    if not values:
        return None, None
    values.sort()
    avg_ms = int(round(sum(values) / len(values)))
    p95_index = min(len(values) - 1, math.ceil(0.95 * len(values)) - 1)
    p95_ms = int(values[p95_index])
    return avg_ms, p95_ms


def utc_day_bounds(target_date: date) -> Tuple[datetime, datetime]:
    day_start = datetime.combine(target_date, time.min, tzinfo=dt_timezone.utc)
    day_end = day_start + timedelta(days=1)
    return day_start, day_end


def rollup_monitor_day(
    monitor: Monitor,
    target_date: date,
    *,
    now: Optional[datetime] = None,
    maintenance_intervals: Optional[Iterable[Interval]] = None,
) -> DailyRollup:
    day_start, day_end = utc_day_bounds(target_date)
    uptime = compute_uptime_window(
        monitor,
        day_start,
        day_end,
        now=now,
        maintenance_intervals=maintenance_intervals,
    )
    avg_ms, p95_ms = compute_response_stats(monitor, day_start, day_end)

    rollup, _ = DailyRollup.objects.update_or_create(
        monitor=monitor,
        date=target_date,
        defaults={
            "up_seconds": uptime.up_seconds,
            "down_seconds": uptime.down_seconds,
            "maintenance_seconds": uptime.maintenance_seconds,
            "paused_seconds": uptime.paused_seconds,
            "incident_count": uptime.incident_count,
            "avg_ms": avg_ms,
            "p95_ms": p95_ms,
        },
    )
    return rollup


def rollup_all_monitors_for_date(
    target_date: date, *, now: Optional[datetime] = None
) -> int:
    count = 0
    for monitor in Monitor.objects.all().iterator():
        rollup_monitor_day(monitor, target_date, now=now)
        count += 1
    return count


def compute_rolling_uptime_pct(
    monitor: Monitor,
    days: int,
    *,
    now: Optional[datetime] = None,
    maintenance_intervals: Optional[Iterable[Interval]] = None,
) -> Optional[float]:
    current = now or timezone.now()
    window_start = current - timedelta(days=days)
    if days <= 30:
        uptime = compute_uptime_window(
            monitor,
            window_start,
            current,
            now=current,
            maintenance_intervals=maintenance_intervals,
        )
        return uptime.uptime_pct

    # Longer periods (e.g. 90 days) aggregate persisted DailyRollups.
    today = current.date()
    start_date = today - timedelta(days=days - 1)
    rollups = list(
        DailyRollup.objects.filter(
            monitor=monitor,
            date__gte=start_date,
            date__lte=today,
        )
    )
    up_total = sum(r.up_seconds for r in rollups)
    down_total = sum(r.down_seconds for r in rollups)
    total = up_total + down_total
    if total == 0:
        return None
    return round((up_total / total) * 100.0, 3)


def purge_old_check_results(
    *,
    now: Optional[datetime] = None,
    retention_days: int = RAW_CHECK_RETENTION_DAYS,
) -> int:
    current = now or timezone.now()
    cutoff = current - timedelta(days=retention_days)
    deleted_count, _ = CheckResult.objects.filter(checked_at__lt=cutoff).delete()
    return deleted_count
