from collections import OrderedDict, defaultdict
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from incidents.models import Incident, MaintenanceWindow
from incidents.services import is_monitor_in_maintenance
from metrics.models import DailyRollup
from monitors.models import Monitor

BAR_COLORS = {
    "operational": "#16a34a",
    "degraded": "#ca8a04",
    "down": "#dc2626",
    "maintenance": "#2563eb",
    "no_data": "#e7e5e4",
}


def get_or_create_org_status_page(organization):
    from statuspages.models import StatusPage

    page = StatusPage.objects.for_org(organization).first()
    if page is not None:
        return page

    base_slug = organization.slug
    candidate = base_slug
    counter = 2
    while StatusPage.objects.filter(slug=candidate).exists():
        suffix = f"-{counter}"
        candidate = f"{base_slug[: 120 - len(suffix)]}{suffix}"
        counter += 1

    return StatusPage.objects.create(
        organization=organization,
        title=organization.name,
        slug=candidate,
        description=(
            f"Live service status and incident updates for {organization.name}."
        ),
        is_published=True,
    )


def compute_overall_banner(monitors, *, now=None):
    active = [m for m in monitors if m.state != Monitor.STATE_PAUSED]
    if not active:
        return {
            "status": "operational",
            "label": "All systems operational",
            "color": "green",
            "icon": "check-circle",
        }

    down_count = sum(1 for m in active if m.state == Monitor.STATE_DOWN)
    maint_count = sum(1 for m in active if is_monitor_in_maintenance(m, now=now))

    if down_count == len(active):
        return {
            "status": "major_outage",
            "label": "Major outage",
            "color": "red",
            "icon": "x-circle",
        }
    if down_count > 0:
        return {
            "status": "partial_outage",
            "label": "Partial outage",
            "color": "yellow",
            "icon": "alert-triangle",
        }
    if maint_count > 0:
        return {
            "status": "maintenance",
            "label": "Scheduled maintenance in progress",
            "color": "blue",
            "icon": "wrench",
        }
    return {
        "status": "operational",
        "label": "All systems operational",
        "color": "green",
        "icon": "check-circle",
    }


def classify_rollup_bar(rollup):
    if rollup is None:
        return "no_data"
    if rollup.monitored_seconds == 0:
        if rollup.maintenance_seconds > 0:
            return "maintenance"
        return "no_data"
    pct = rollup.uptime_pct
    if pct is None:
        return "no_data"
    if pct >= 99.9:
        return "operational"
    if pct >= 95.0:
        return "degraded"
    return "down"


def build_90_day_bars_from_rollups(rollups_by_date, today, days=90):
    """Build 90 daily uptime bar entries strictly from DailyRollup records."""
    start_date = today - timedelta(days=days - 1)
    bars = []
    up_total = 0
    down_total = 0

    for offset in range(days):
        day = start_date + timedelta(days=offset)
        rollup = rollups_by_date.get(day)
        status = classify_rollup_bar(rollup)
        color = BAR_COLORS[status]
        day_label = day.strftime("%b %d, %Y")

        if rollup is not None:
            up_total += rollup.up_seconds
            down_total += rollup.down_seconds

        if status == "no_data":
            tooltip = f"{day_label} — No data"
            pct = None
            incidents = 0
        elif status == "maintenance":
            tooltip = f"{day_label} — Scheduled maintenance"
            pct = None
            incidents = rollup.incident_count
        else:
            pct = rollup.uptime_pct
            incidents = rollup.incident_count
            pct_str = "100%" if pct >= 99.999 else f"{pct:.2f}%"
            inc_word = "incident" if incidents == 1 else "incidents"
            tooltip = f"{day_label} — {pct_str} uptime · {incidents} {inc_word}"

        bars.append(
            {
                "index": offset,
                "x": offset * 10,
                "date": day,
                "status": status,
                "color": color,
                "uptime_pct": pct,
                "incident_count": incidents,
                "tooltip": tooltip,
            }
        )

    total = up_total + down_total
    overall_pct = round((up_total / total) * 100.0, 2) if total > 0 else None
    return bars, overall_pct


def build_public_status_context(status_page, now=None):
    current = now or timezone.now()
    today = current.date()
    start_date = today - timedelta(days=89)

    components = list(
        status_page.components.select_related("monitor").order_by(
            "group_name", "position", "id"
        )
    )
    public_monitors = [c.monitor for c in components]
    monitor_ids = [m.id for m in public_monitors]

    rollups_by_monitor = defaultdict(dict)
    if monitor_ids:
        for rollup in DailyRollup.objects.filter(
            monitor_id__in=monitor_ids,
            date__gte=start_date,
            date__lte=today,
        ):
            rollups_by_monitor[rollup.monitor_id][rollup.date] = rollup

    grouped = OrderedDict()
    for component in components:
        bars, uptime_90d = build_90_day_bars_from_rollups(
            rollups_by_monitor[component.monitor_id], today
        )
        monitor = component.monitor
        in_maint = is_monitor_in_maintenance(monitor, now=current)
        if monitor.state == Monitor.STATE_DOWN:
            state_label = "Down"
            state_color = "text-red-600"
            state_icon = "x-circle"
        elif in_maint:
            state_label = "Maintenance"
            state_color = "text-blue-600"
            state_icon = "wrench"
        elif monitor.state == Monitor.STATE_PAUSED:
            state_label = "Paused"
            state_color = "text-stone-500"
            state_icon = "pause-circle"
        else:
            state_label = "Operational"
            state_color = "text-green-600"
            state_icon = "check-circle"

        group_key = component.group_name.strip()
        grouped.setdefault(group_key, []).append(
            {
                "component": component,
                "monitor": monitor,
                "label": component.label,
                "state_label": state_label,
                "state_color": state_color,
                "state_icon": state_icon,
                "bars": bars,
                "uptime_90d": uptime_90d,
            }
        )

    groups = [{"name": name, "items": items} for name, items in grouped.items()]

    # Only surface incidents for public monitors (private monitors stay hidden).
    if monitor_ids:
        public_incidents = (
            Incident.objects.for_org(status_page.organization)
            .filter(monitor_id__in=monitor_ids)
            .select_related("monitor")
            .prefetch_related("updates")
        )
        active_incidents = list(public_incidents.filter(resolved_at__isnull=True))
        cutoff_14d = current - timedelta(days=14)
        past_incidents = list(
            public_incidents.filter(
                resolved_at__isnull=False,
                started_at__gte=cutoff_14d,
            )[:30]
        )
        maintenance_qs = (
            MaintenanceWindow.objects.for_org(status_page.organization)
            .filter(ends_at__gt=current)
            .filter(Q(monitors__id__in=monitor_ids) | Q(monitors__isnull=True))
            .distinct()
            .order_by("starts_at")
        )
    else:
        active_incidents = []
        past_incidents = []
        maintenance_qs = (
            MaintenanceWindow.objects.for_org(status_page.organization)
            .filter(ends_at__gt=current, monitors__isnull=True)
            .order_by("starts_at")
        )

    scheduled_maintenance = []
    for window in maintenance_qs:
        scheduled_maintenance.append(
            {
                "window": window,
                "is_active": window.is_active(now=current),
            }
        )

    banner = compute_overall_banner(public_monitors, now=current)

    return {
        "status_page": status_page,
        "banner": banner,
        "groups": groups,
        "active_incidents": active_incidents,
        "past_incidents": past_incidents,
        "scheduled_maintenance": scheduled_maintenance,
        "generated_at": current,
    }
