from collections import defaultdict
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone

from django.contrib import messages
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import org_login_required
from accounts.models import get_org_object_or_404
from checks.models import CheckResult
from checks.runners import ssl_days_remaining
from incidents.models import Incident
from incidents.services import pause_monitor, resume_monitor
from metrics.charts import build_response_chart_data, build_sparkline_data
from metrics.models import DailyRollup
from metrics.services import compute_rolling_uptime_pct
from monitors.forms import MonitorForm
from monitors.models import Monitor

MONITOR_TYPE_ICONS = {
    Monitor.TYPE_HTTP: "globe",
    Monitor.TYPE_KEYWORD: "file-search",
    Monitor.TYPE_SSL: "shield",
    Monitor.TYPE_TCP: "plug",
}


def build_monitors_overview_context(organization, now=None):
    current = now or timezone.now()
    monitors = list(Monitor.objects.for_org(organization))
    monitor_ids = [m.id for m in monitors]

    since_24h = current - timedelta(hours=24)
    sparkline_points = defaultdict(list)
    if monitor_ids:
        recent_results = (
            CheckResult.objects.filter(
                monitor_id__in=monitor_ids,
                checked_at__gte=since_24h,
                response_ms__isnull=False,
            )
            .order_by("checked_at", "id")
            .values_list("monitor_id", "response_ms")
        )
        for mid, response_ms in recent_results:
            sparkline_points[mid].append(response_ms)

    up_count = 0
    down_count = 0
    paused_count = 0
    maintenance_count = 0
    expiring_ssl_count = 0
    uptime_values = []
    rows = []

    for monitor in monitors:
        if monitor.state == Monitor.STATE_UP:
            up_count += 1
        elif monitor.state == Monitor.STATE_DOWN:
            down_count += 1
        elif monitor.state == Monitor.STATE_PAUSED:
            paused_count += 1
        elif monitor.state == Monitor.STATE_MAINTENANCE:
            maintenance_count += 1

        uptime_30d = compute_rolling_uptime_pct(monitor, 30, now=current)
        if uptime_30d is not None:
            uptime_values.append(uptime_30d)

        ssl_days = ssl_days_remaining(monitor.ssl_expires_at, now=current)
        ssl_warning = (
            ssl_days is not None
            and 0 <= ssl_days <= 14
            and monitor.state == Monitor.STATE_UP
        )
        if ssl_warning:
            expiring_ssl_count += 1

        if monitor.state == Monitor.STATE_DOWN:
            status_icon = "x-circle"
            status_color = "text-red-600"
        elif monitor.state == Monitor.STATE_MAINTENANCE:
            status_icon = "wrench"
            status_color = "text-blue-600"
        elif monitor.state == Monitor.STATE_PAUSED:
            status_icon = "pause-circle"
            status_color = "text-stone-400"
        elif ssl_warning:
            status_icon = "alert-triangle"
            status_color = "text-yellow-600"
        else:
            status_icon = "check-circle"
            status_color = "text-green-600"

        rows.append(
            {
                "monitor": monitor,
                "type_icon": MONITOR_TYPE_ICONS.get(monitor.monitor_type, "globe"),
                "status_icon": status_icon,
                "status_color": status_color,
                "uptime_30d": uptime_30d,
                "ssl_days": ssl_days,
                "ssl_warning": ssl_warning,
                "sparkline": build_sparkline_data(sparkline_points[monitor.id]),
            }
        )

    overall_uptime_30d = (
        round(sum(uptime_values) / len(uptime_values), 2) if uptime_values else None
    )
    open_incidents_count = (
        Incident.objects.for_org(organization).filter(resolved_at__isnull=True).count()
    )

    return {
        "monitor_rows": rows,
        "total_count": len(monitors),
        "up_count": up_count,
        "down_count": down_count,
        "paused_count": paused_count,
        "maintenance_count": maintenance_count,
        "expiring_ssl_count": expiring_ssl_count,
        "overall_uptime_30d": overall_uptime_30d,
        "open_incidents_count": open_incidents_count,
        "refreshed_at": current,
    }


@org_login_required
def monitor_list(request):
    context = build_monitors_overview_context(request.organization)
    context["nav_section"] = "monitors"
    return render(request, "monitors/overview.html", context)


@org_login_required
def monitor_overview_partial(request):
    context = build_monitors_overview_context(request.organization)
    return render(request, "monitors/_overview_content.html", context)


CHART_RANGE_CHOICES = [
    ("24h", "24 h"),
    ("7d", "7 d"),
    ("30d", "30 d"),
]

CHART_RANGES = {
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
}


def _build_monitor_chart_context(monitor, range_key, now=None):
    current = now or timezone.now()
    if range_key not in CHART_RANGES:
        range_key = "24h"
    since = current - CHART_RANGES[range_key]
    samples = list(
        CheckResult.objects.filter(
            monitor=monitor,
            checked_at__gte=since,
            response_ms__isnull=False,
        )
        .order_by("checked_at", "id")
        .values_list("checked_at", "response_ms")
    )
    if not samples and range_key in ("7d", "30d"):
        # Fall back to daily rollup averages if raw checks are absent.
        rollups = DailyRollup.objects.filter(
            monitor=monitor,
            date__gte=since.date(),
            avg_ms__isnull=False,
        ).order_by("date")
        samples = [
            (
                datetime(r.date.year, r.date.month, r.date.day, tzinfo=dt_timezone.utc),
                r.avg_ms,
            )
            for r in rollups
        ]
    return {
        "monitor": monitor,
        "range_key": range_key,
        "range_choices": CHART_RANGE_CHOICES,
        "chart": build_response_chart_data(samples, range_key=range_key),
    }


@org_login_required
def monitor_detail(request, pk):
    monitor = get_org_object_or_404(Monitor, request.organization, pk=pk)
    now = timezone.now()
    range_key = request.GET.get("range", "24h")
    if range_key not in CHART_RANGES:
        range_key = "24h"

    chart_ctx = _build_monitor_chart_context(monitor, range_key, now=now)
    ssl_days = ssl_days_remaining(monitor.ssl_expires_at, now=now)
    ssl_warning = (
        ssl_days is not None
        and 0 <= ssl_days <= 14
        and monitor.state == Monitor.STATE_UP
    )
    show_ssl_card = (
        monitor.monitor_type == Monitor.TYPE_SSL
        or monitor.ssl_expires_at is not None
        or monitor.target.lower().startswith("https://")
    )

    uptime_periods = [
        {
            "label": "Last 24 hours",
            "value": compute_rolling_uptime_pct(monitor, 1, now=now),
        },
        {
            "label": "Last 7 days",
            "value": compute_rolling_uptime_pct(monitor, 7, now=now),
        },
        {
            "label": "Last 30 days",
            "value": compute_rolling_uptime_pct(monitor, 30, now=now),
        },
        {
            "label": "Last 90 days",
            "value": compute_rolling_uptime_pct(monitor, 90, now=now),
        },
    ]

    recent_checks = list(monitor.check_results.all()[:25])
    monitor_incidents = list(monitor.incidents.all()[:15])

    context = {
        "monitor": monitor,
        "type_icon": MONITOR_TYPE_ICONS.get(monitor.monitor_type, "globe"),
        "uptime_periods": uptime_periods,
        "recent_checks": recent_checks,
        "monitor_incidents": monitor_incidents,
        "ssl_days": ssl_days,
        "ssl_warning": ssl_warning,
        "show_ssl_card": show_ssl_card,
        "range_key": chart_ctx["range_key"],
        "range_choices": chart_ctx["range_choices"],
        "chart": chart_ctx["chart"],
        "nav_section": "monitors",
    }
    return render(request, "monitors/detail.html", context)


@org_login_required
def monitor_chart_partial(request, pk):
    monitor = get_org_object_or_404(Monitor, request.organization, pk=pk)
    range_key = request.GET.get("range", "24h")
    context = _build_monitor_chart_context(monitor, range_key)
    return render(request, "monitors/_response_chart.html", context)


@org_login_required
def monitor_create(request):
    if request.method == "POST":
        form = MonitorForm(request.POST)
        if form.is_valid():
            monitor = form.save(commit=False)
            monitor.organization = request.organization
            monitor.save()
            messages.success(request, f'Monitor "{monitor.name}" was created.')
            return redirect("monitors:list")
    else:
        form = MonitorForm()
    return render(
        request,
        "monitors/form.html",
        {"form": form, "is_edit": False, "nav_section": "monitors"},
    )


@org_login_required
def monitor_edit(request, pk):
    monitor = get_org_object_or_404(Monitor, request.organization, pk=pk)
    if request.method == "POST":
        form = MonitorForm(request.POST, instance=monitor)
        if form.is_valid():
            form.save()
            messages.success(request, f'Monitor "{monitor.name}" was updated.')
            return redirect("monitors:list")
    else:
        form = MonitorForm(instance=monitor)
    return render(
        request,
        "monitors/form.html",
        {
            "form": form,
            "monitor": monitor,
            "is_edit": True,
            "nav_section": "monitors",
        },
    )


@org_login_required
@require_POST
def monitor_toggle_pause(request, pk):
    monitor = get_org_object_or_404(Monitor, request.organization, pk=pk)
    if monitor.is_paused:
        resume_monitor(monitor)
        messages.success(request, f'Monitor "{monitor.name}" was resumed.')
    else:
        pause_monitor(monitor)
        messages.success(request, f'Monitor "{monitor.name}" was paused.')
    return redirect("monitors:list")


@org_login_required
@require_POST
def monitor_delete(request, pk):
    monitor = get_org_object_or_404(Monitor, request.organization, pk=pk)
    name = monitor.name
    monitor.delete()
    messages.success(request, f'Monitor "{name}" was deleted.')
    return redirect("monitors:list")
