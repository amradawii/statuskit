from celery import shared_task

from alerts.services import send_incident_alert, send_ssl_expiry_warning
from incidents.models import Incident
from monitors.models import Monitor


@shared_task(name="alerts.tasks.send_incident_alert_task")
def send_incident_alert_task(incident_id, event):
    incident = (
        Incident.objects.select_related("organization", "monitor")
        .filter(pk=incident_id)
        .first()
    )
    if incident is None:
        return False
    return send_incident_alert(incident, event)


@shared_task(name="alerts.tasks.send_ssl_expiry_warning_task")
def send_ssl_expiry_warning_task(monitor_id, threshold):
    monitor = (
        Monitor.objects.select_related("organization").filter(pk=monitor_id).first()
    )
    if monitor is None:
        return False
    return send_ssl_expiry_warning(monitor, threshold)
