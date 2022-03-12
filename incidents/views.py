from django.contrib import messages
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import org_login_required
from accounts.models import get_org_object_or_404
from incidents.forms import IncidentUpdateForm, MaintenanceWindowForm
from incidents.models import Incident, MaintenanceWindow
from incidents.services import post_incident_update


@org_login_required
def incident_list(request):
    now = timezone.now()
    org_incidents = (
        Incident.objects.for_org(request.organization)
        .select_related("monitor")
        .prefetch_related("updates")
    )
    open_incidents = list(org_incidents.filter(resolved_at__isnull=True))
    resolved_incidents = list(org_incidents.filter(resolved_at__isnull=False)[:50])
    maintenance_windows = list(
        MaintenanceWindow.objects.for_org(request.organization)
        .filter(ends_at__gte=now)
        .prefetch_related("monitors")
        .order_by("starts_at")
    )
    return render(
        request,
        "incidents/list.html",
        {
            "open_incidents": open_incidents,
            "resolved_incidents": resolved_incidents,
            "maintenance_windows": maintenance_windows,
            "now": now,
            "nav_section": "incidents",
        },
    )


@org_login_required
def incident_detail(request, pk):
    incident = get_org_object_or_404(
        Incident.objects.select_related("monitor").prefetch_related("updates__author"),
        request.organization,
        pk=pk,
    )
    if request.method == "POST":
        form = IncidentUpdateForm(request.POST, incident=incident)
        if form.is_valid():
            post_incident_update(
                incident,
                status=form.cleaned_data["status"],
                message=form.cleaned_data["message"],
                author=request.user,
            )
            messages.success(request, "Incident update posted.")
            return redirect("incidents:detail", pk=incident.pk)
    else:
        form = IncidentUpdateForm(incident=incident)

    return render(
        request,
        "incidents/detail.html",
        {
            "incident": incident,
            "updates": list(incident.updates.all()),
            "form": form,
            "nav_section": "incidents",
        },
    )


@org_login_required
def maintenance_create(request):
    if request.method == "POST":
        form = MaintenanceWindowForm(request.POST, organization=request.organization)
        if form.is_valid():
            window = form.save(commit=False)
            window.organization = request.organization
            window.save()
            form.save_m2m()
            messages.success(
                request, f'Scheduled maintenance "{window.title}" was created.'
            )
            return redirect("incidents:list")
    else:
        form = MaintenanceWindowForm(organization=request.organization)

    return render(
        request,
        "incidents/maintenance_form.html",
        {"form": form, "nav_section": "incidents"},
    )


@org_login_required
@require_POST
def maintenance_delete(request, pk):
    window = get_org_object_or_404(MaintenanceWindow, request.organization, pk=pk)
    title = window.title
    window.delete()
    messages.success(request, f'Scheduled maintenance "{title}" was removed.')
    return redirect("incidents:list")
