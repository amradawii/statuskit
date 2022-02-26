def current_organization(request):
    org = getattr(request, "organization", None)
    open_incidents_count = 0
    if org is not None:
        from incidents.models import Incident

        open_incidents_count = (
            Incident.objects.for_org(org).filter(resolved_at__isnull=True).count()
        )
    return {
        "current_org": org,
        "current_membership": getattr(request, "membership", None),
        "sidebar_open_incidents": open_incidents_count,
    }
