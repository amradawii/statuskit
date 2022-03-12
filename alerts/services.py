from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import IntegrityError, transaction
from django.template.loader import render_to_string
from django.utils import timezone

from alerts.models import AlertLog
from checks.runners import ssl_days_remaining
from incidents.models import Incident
from incidents.services import EVENT_DOWN, EVENT_RECOVERED, is_monitor_in_maintenance
from monitors.models import Monitor

SSL_WARNING_THRESHOLDS = (14, 7, 1)


def get_organization_alert_recipients(organization):
    emails = set()
    memberships = organization.memberships.select_related("user").filter(
        user__is_active=True
    )
    for membership in memberships:
        if membership.user.email:
            emails.add(membership.user.email.strip().lower())
    if organization.alert_email:
        emails.add(organization.alert_email.strip().lower())
    return sorted(emails)


def get_ssl_warning_threshold(expires_at, now=None):
    days_left = ssl_days_remaining(expires_at, now=now)
    if days_left is None or days_left < 0:
        return None
    for threshold in sorted(SSL_WARNING_THRESHOLDS):
        if days_left <= threshold:
            return threshold
    return None


def _deliver_email(*, subject, recipients, text_template, html_template, context):
    text_body = render_to_string(text_template, context)
    html_body = render_to_string(html_template, context)
    message = EmailMultiAlternatives(
        subject=subject,
        body=text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=recipients,
    )
    message.attach_alternative(html_body, "text/html")
    message.send(fail_silently=False)


def _claim_alert_slot(
    *,
    organization,
    monitor,
    incident,
    alert_type,
    dedupe_key,
    recipients,
    subject,
    sent_at=None,
):
    try:
        with transaction.atomic():
            AlertLog.objects.create(
                organization=organization,
                monitor=monitor,
                incident=incident,
                alert_type=alert_type,
                dedupe_key=dedupe_key,
                recipients=", ".join(recipients),
                subject=subject[:255],
                sent_at=sent_at or timezone.now(),
            )
            return True
    except IntegrityError:
        return False


def send_incident_alert(incident: Incident, event: str) -> bool:
    if event not in (EVENT_DOWN, EVENT_RECOVERED):
        return False
    monitor = incident.monitor
    if monitor is None:
        return False

    recipients = get_organization_alert_recipients(incident.organization)
    if not recipients:
        return False

    dedupe_key = f"incident:{incident.id}:{event}"
    if event == EVENT_DOWN:
        subject = f"[StatusKit] {monitor.name} is down"
        alert_type = AlertLog.TYPE_DOWN
        text_tpl = "alerts/emails/down.txt"
        html_tpl = "alerts/emails/down.html"
    else:
        subject = f"[StatusKit] {monitor.name} has recovered"
        alert_type = AlertLog.TYPE_RECOVERED
        text_tpl = "alerts/emails/recovered.txt"
        html_tpl = "alerts/emails/recovered.html"

    claimed = _claim_alert_slot(
        organization=incident.organization,
        monitor=monitor,
        incident=incident,
        alert_type=alert_type,
        dedupe_key=dedupe_key,
        recipients=recipients,
        subject=subject,
    )
    if not claimed:
        return False

    _deliver_email(
        subject=subject,
        recipients=recipients,
        text_template=text_tpl,
        html_template=html_tpl,
        context={
            "organization": incident.organization,
            "monitor": monitor,
            "incident": incident,
        },
    )
    return True


def send_ssl_expiry_warning(monitor: Monitor, threshold: int, now=None) -> bool:
    if threshold not in SSL_WARNING_THRESHOLDS:
        return False
    if monitor.ssl_expires_at is None:
        return False
    current = now or timezone.now()
    if monitor.state == Monitor.STATE_PAUSED or is_monitor_in_maintenance(
        monitor, now=current
    ):
        return False

    recipients = get_organization_alert_recipients(monitor.organization)
    if not recipients:
        return False

    days_left = ssl_days_remaining(monitor.ssl_expires_at, now=current)
    if days_left is None or days_left < 0:
        return False

    expiry_stamp = monitor.ssl_expires_at.strftime("%Y-%m-%d")
    dedupe_key = f"ssl:{monitor.id}:{expiry_stamp}:{threshold}"
    day_word = "day" if days_left == 1 else "days"
    subject = (
        f"[StatusKit] SSL certificate for {monitor.name} expires in "
        f"{days_left} {day_word}"
    )

    claimed = _claim_alert_slot(
        organization=monitor.organization,
        monitor=monitor,
        incident=None,
        alert_type=AlertLog.TYPE_SSL_EXPIRY,
        dedupe_key=dedupe_key,
        recipients=recipients,
        subject=subject,
        sent_at=current,
    )
    if not claimed:
        return False

    _deliver_email(
        subject=subject,
        recipients=recipients,
        text_template="alerts/emails/ssl_expiring.txt",
        html_template="alerts/emails/ssl_expiring.html",
        context={
            "organization": monitor.organization,
            "monitor": monitor,
            "days_left": days_left,
            "threshold": threshold,
        },
    )
    return True
