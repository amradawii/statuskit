from django.shortcuts import render

from accounts.decorators import org_login_required
from incidents.models import Incident


@org_login_required
def incident_list(request):
    org_incidents = Incident.objects.for_org(request.organization).select_related(
        "monitor"
    )
    open_incidents = list(org_incidents.filter(resolved_at__isnull=True))
    resolved_incidents = list(org_incidents.filter(resolved_at__isnull=False)[:50])
    return render(
        request,
        "incidents/list.html",
        {
            "open_incidents": open_incidents,
            "resolved_incidents": resolved_incidents,
            "nav_section": "incidents",
        },
    )
