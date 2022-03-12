from celery import shared_task

from incidents.models import Incident, IncidentUpdate
from statuspages.subscribers import notify_subscribers_for_incident


@shared_task(name="statuspages.tasks.notify_subscribers_task")
def notify_subscribers_task(incident_id, update_id=None):
    incident = (
        Incident.objects.select_related("organization", "monitor")
        .filter(pk=incident_id)
        .first()
    )
    if incident is None:
        return 0
    update = None
    if update_id is not None:
        update = IncidentUpdate.objects.filter(
            pk=update_id, incident_id=incident_id
        ).first()
    return notify_subscribers_for_incident(incident, update=update)
