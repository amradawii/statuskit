from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from accounts.decorators import org_login_required
from accounts.models import get_org_object_or_404
from incidents.services import pause_monitor, resume_monitor
from monitors.forms import MonitorForm
from monitors.models import Monitor


@org_login_required
def monitor_list(request):
    monitors = Monitor.objects.for_org(request.organization)
    return render(request, "monitors/list.html", {"monitors": monitors})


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
        {"form": form, "is_edit": False},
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
        {"form": form, "monitor": monitor, "is_edit": True},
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
