from django.conf import settings
from django.core import signing
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from statuspages.models import StatusComponent, Subscriber

CONFIRM_TOKEN_SALT = "statuskit.subscriber.confirm"
UNSUBSCRIBE_TOKEN_SALT = "statuskit.subscriber.unsubscribe"
CONFIRM_TOKEN_MAX_AGE = 48 * 3600  # 48 hours


def make_confirm_token(subscriber: Subscriber) -> str:
    payload = {
        "sid": subscriber.id,
        "pid": subscriber.status_page_id,
        "email": subscriber.email,
    }
    return signing.dumps(payload, salt=CONFIRM_TOKEN_SALT)


def make_unsubscribe_token(subscriber: Subscriber) -> str:
    payload = {
        "sid": subscriber.id,
        "pid": subscriber.status_page_id,
        "email": subscriber.email,
    }
    return signing.dumps(payload, salt=UNSUBSCRIBE_TOKEN_SALT)


def verify_confirm_token(token: str, status_page) -> Subscriber:
    data = signing.loads(
        token,
        salt=CONFIRM_TOKEN_SALT,
        max_age=CONFIRM_TOKEN_MAX_AGE,
    )
    if data.get("pid") != status_page.id:
        raise signing.BadSignature("Token does not match status page.")
    subscriber = Subscriber.objects.filter(
        pk=data.get("sid"),
        status_page=status_page,
        email=data.get("email"),
    ).first()
    if subscriber is None:
        raise signing.BadSignature("Subscriber not found.")
    return subscriber


def verify_unsubscribe_token(token: str, status_page) -> Subscriber:
    data = signing.loads(token, salt=UNSUBSCRIBE_TOKEN_SALT)
    if data.get("pid") != status_page.id:
        raise signing.BadSignature("Token does not match status page.")
    subscriber = Subscriber.objects.filter(
        pk=data.get("sid"),
        status_page=status_page,
        email=data.get("email"),
    ).first()
    if subscriber is None:
        raise signing.BadSignature("Subscriber not found.")
    return subscriber


def _build_url(path: str, request=None) -> str:
    if request is not None:
        return request.build_absolute_uri(path)
    base = getattr(settings, "STATUSKIT_SITE_URL", "http://127.0.0.1:8000").rstrip("/")
    return f"{base}{path}"


def send_confirmation_email(subscriber: Subscriber, request=None) -> None:
    page = subscriber.status_page
    confirm_path = reverse(
        "public_status_confirm",
        kwargs={"slug": page.slug, "token": make_confirm_token(subscriber)},
    )
    unsub_path = reverse(
        "public_status_unsubscribe",
        kwargs={"slug": page.slug, "token": make_unsubscribe_token(subscriber)},
    )
    confirm_url = _build_url(confirm_path, request=request)
    unsubscribe_url = _build_url(unsub_path, request=request)

    context = {
        "status_page": page,
        "subscriber": subscriber,
        "confirm_url": confirm_url,
        "unsubscribe_url": unsubscribe_url,
    }
    subject = f"Confirm your subscription to {page.title}"
    text_body = render_to_string("statuspages/emails/confirm.txt", context)
    html_body = render_to_string("statuspages/emails/confirm.html", context)

    message = EmailMultiAlternatives(
        subject=subject,
        body=text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[subscriber.email],
        headers={"List-Unsubscribe": f"<{unsubscribe_url}>"},
    )
    message.attach_alternative(html_body, "text/html")
    message.send(fail_silently=False)


def subscribe_email(status_page, email: str, request=None) -> Subscriber:
    normalized = email.strip().lower()
    subscriber, created = Subscriber.objects.get_or_create(
        status_page=status_page,
        email=normalized,
    )
    if created or not subscriber.is_active:
        subscriber.is_confirmed = False
        subscriber.unsubscribed_at = None
        subscriber.save(update_fields=["is_confirmed", "unsubscribed_at"])
        send_confirmation_email(subscriber, request=request)
    return subscriber


def confirm_subscriber(subscriber: Subscriber, now=None) -> Subscriber:
    subscriber.is_confirmed = True
    subscriber.confirmed_at = now or timezone.now()
    subscriber.unsubscribed_at = None
    subscriber.save(update_fields=["is_confirmed", "confirmed_at", "unsubscribed_at"])
    return subscriber


def unsubscribe_subscriber(subscriber: Subscriber, now=None) -> Subscriber:
    subscriber.is_confirmed = False
    subscriber.unsubscribed_at = now or timezone.now()
    subscriber.save(update_fields=["is_confirmed", "unsubscribed_at"])
    return subscriber


def notify_subscribers_for_incident(incident, update=None) -> int:
    """Send incident or update notifications to confirmed active subscribers."""
    if incident.monitor_id is None:
        return 0

    component = (
        StatusComponent.objects.select_related("status_page")
        .filter(
            monitor_id=incident.monitor_id,
            status_page__organization_id=incident.organization_id,
            status_page__is_published=True,
        )
        .first()
    )
    if component is None:
        # Private monitor: never notify public status page subscribers.
        return 0

    page = component.status_page
    subscribers = list(
        Subscriber.objects.filter(
            status_page=page,
            is_confirmed=True,
            unsubscribed_at__isnull=True,
        )
    )
    if not subscribers:
        return 0

    status_label = (
        update.get_status_display()
        if update is not None
        else incident.get_status_display()
    )
    message_text = (
        update.message
        if update is not None
        else (incident.cause or "We are investigating this issue.")
    )
    subject = f"[{page.title}] {status_label}: {incident.title}"
    page_url = _build_url(reverse("public_status_page", kwargs={"slug": page.slug}))

    sent = 0
    for subscriber in subscribers:
        unsub_path = reverse(
            "public_status_unsubscribe",
            kwargs={"slug": page.slug, "token": make_unsubscribe_token(subscriber)},
        )
        unsubscribe_url = _build_url(unsub_path)
        context = {
            "status_page": page,
            "incident": incident,
            "update": update,
            "status_label": status_label,
            "message_text": message_text,
            "page_url": page_url,
            "unsubscribe_url": unsubscribe_url,
        }
        text_body = render_to_string("statuspages/emails/incident_update.txt", context)
        html_body = render_to_string("statuspages/emails/incident_update.html", context)
        email_msg = EmailMultiAlternatives(
            subject=subject,
            body=text_body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[subscriber.email],
            headers={"List-Unsubscribe": f"<{unsubscribe_url}>"},
        )
        email_msg.attach_alternative(html_body, "text/html")
        email_msg.send(fail_silently=False)
        sent += 1
    return sent
