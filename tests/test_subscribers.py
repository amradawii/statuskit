import re

import pytest
from django.core import mail
from django.urls import reverse

from incidents.models import Incident
from incidents.services import post_incident_update
from statuspages.models import StatusComponent, StatusPage, Subscriber
from statuspages.subscribers import (
    make_confirm_token,
    make_unsubscribe_token,
    notify_subscribers_for_incident,
)
from tests.factories import MembershipFactory, MonitorFactory, OrganizationFactory


@pytest.mark.django_db(transaction=True)
def test_double_opt_in_unconfirmed_get_nothing_and_confirmed_get_updates(client):
    org = OrganizationFactory(name="Northwind", slug="northwind")
    page = StatusPage.objects.create(
        organization=org,
        title="Northwind Status",
        slug="northwind-sub",
        is_published=True,
    )
    public_mon = MonitorFactory(organization=org, name="Storefront")
    private_mon = MonitorFactory(organization=org, name="Private DB")
    StatusComponent.objects.create(status_page=page, monitor=public_mon)

    # 1. Subscribe sends double opt-in confirmation email.
    resp = client.post(
        reverse("public_status_subscribe", args=[page.slug]),
        {"email": "Customer@Example.com"},
    )
    assert resp.status_code == 302
    sub = Subscriber.objects.get(status_page=page, email="customer@example.com")
    assert sub.is_confirmed is False
    assert len(mail.outbox) == 1
    confirm_email = mail.outbox[0]
    assert confirm_email.to == ["customer@example.com"]
    assert "/confirm/" in confirm_email.body
    assert "/unsubscribe/" in confirm_email.body

    # 2. Unconfirmed subscriber gets NOTHING on incident or update.
    mail.outbox.clear()
    incident = Incident.objects.create(
        organization=org,
        monitor=public_mon,
        title="Storefront is down",
        cause="The server returned HTTP 500 (expected 200).",
    )
    assert notify_subscribers_for_incident(incident) == 0
    post_incident_update(
        incident,
        status=Incident.STATUS_IDENTIFIED,
        message="Database pool saturated.",
    )
    assert len(mail.outbox) == 0

    # 3. Click confirmation link -> confirmed!
    match = re.search(r"/s/[^/\s]+/confirm/[^\s]+/", confirm_email.body)
    assert match is not None
    confirm_resp = client.get(match.group(0))
    assert confirm_resp.status_code == 200
    sub.refresh_from_db()
    assert sub.is_confirmed is True
    assert sub.is_active is True

    # 4. Public incident updates email confirmed subscribers with unsubscribe links.
    mail.outbox.clear()
    post_incident_update(
        incident,
        status=Incident.STATUS_MONITORING,
        message="Connections restored; watching error rates.",
    )
    assert len(mail.outbox) == 1
    update_email = mail.outbox[0]
    assert update_email.to == ["customer@example.com"]
    assert "Monitoring" in update_email.subject
    assert "/unsubscribe/" in update_email.body
    assert "List-Unsubscribe" in update_email.extra_headers

    # 5. Private monitor incidents NEVER notify subscribers.
    mail.outbox.clear()
    private_incident = Incident.objects.create(
        organization=org,
        monitor=private_mon,
        title="Private DB is down",
    )
    assert notify_subscribers_for_incident(private_incident) == 0
    assert len(mail.outbox) == 0

    # 6. Unsubscribe link stops all future notifications.
    unsub_match = re.search(r"/s/[^/\s]+/unsubscribe/[^\s]+/", update_email.body)
    assert unsub_match is not None
    unsub_resp = client.get(unsub_match.group(0))
    assert unsub_resp.status_code == 200
    sub.refresh_from_db()
    assert sub.is_active is False

    mail.outbox.clear()
    post_incident_update(
        incident,
        status=Incident.STATUS_RESOLVED,
        message="Fully recovered.",
    )
    assert len(mail.outbox) == 0


@pytest.mark.django_db
def test_subscriber_tokens_are_tamper_proof_and_page_scoped(client):
    org1 = OrganizationFactory()
    org2 = OrganizationFactory()
    page1 = StatusPage.objects.create(
        organization=org1, title="Org1", slug="org1-tok", is_published=True
    )
    page2 = StatusPage.objects.create(
        organization=org2, title="Org2", slug="org2-tok", is_published=True
    )
    sub = Subscriber.objects.create(status_page=page1, email="alice@example.com")

    confirm_token = make_confirm_token(sub)
    unsub_token = make_unsubscribe_token(sub)

    # Tampered signature rejected.
    tampered = confirm_token[:-1] + ("A" if confirm_token[-1] != "A" else "B")
    assert (
        client.get(
            reverse("public_status_confirm", args=[page1.slug, tampered])
        ).status_code
        == 400
    )

    # Wrong salt (unsubscribe token passed to confirm endpoint) rejected.
    assert (
        client.get(
            reverse("public_status_confirm", args=[page1.slug, unsub_token])
        ).status_code
        == 400
    )

    # Valid token used on a different status page rejected.
    assert (
        client.get(
            reverse("public_status_confirm", args=[page2.slug, confirm_token])
        ).status_code
        == 400
    )

    sub.refresh_from_db()
    assert sub.is_confirmed is False


@pytest.mark.django_db
def test_dashboard_subscribers_view_and_org_isolation(client):
    m1 = MembershipFactory()
    m2 = MembershipFactory()
    p1 = StatusPage.objects.create(
        organization=m1.organization, title="P1", slug="p1-subs"
    )
    p2 = StatusPage.objects.create(
        organization=m2.organization, title="P2", slug="p2-subs"
    )
    s1 = Subscriber.objects.create(
        status_page=p1, email="fan@org1.example", is_confirmed=True
    )
    s2 = Subscriber.objects.create(
        status_page=p2, email="fan@org2.example", is_confirmed=True
    )

    client.force_login(m1.user)
    resp = client.get(reverse("statuspages:subscribers"))
    assert resp.status_code == 200
    body = resp.content.decode()
    assert "fan@org1.example" in body
    assert "fan@org2.example" not in body

    assert (
        client.post(reverse("statuspages:subscriber_remove", args=[s2.pk])).status_code
        == 404
    )
    assert Subscriber.objects.filter(pk=s2.pk).exists()

    assert (
        client.post(reverse("statuspages:subscriber_remove", args=[s1.pk])).status_code
        == 302
    )
    assert not Subscriber.objects.filter(pk=s1.pk).exists()
