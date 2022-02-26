from datetime import datetime, timedelta
from datetime import timezone as dt_timezone

import pytest
from django.urls import reverse
from freezegun import freeze_time

from checks.models import CheckResult
from incidents.models import Incident
from monitors.models import Monitor
from tests.factories import MembershipFactory, MonitorFactory


@pytest.mark.django_db
@freeze_time("2022-02-26 16:00:00")
def test_dashboard_overview_counts_sparklines_and_org_isolation(client):
    membership = MembershipFactory()
    org = membership.organization
    other_membership = MembershipFactory()

    now = datetime(2022, 2, 26, 16, 0, 0, tzinfo=dt_timezone.utc)
    created_earlier = now - timedelta(days=10)

    m_up1 = MonitorFactory(
        organization=org,
        name="Storefront",
        state=Monitor.STATE_UP,
        last_checked_at=now - timedelta(seconds=32),
        last_response_ms=145,
        ssl_expires_at=now + timedelta(days=5),
    )
    m_up2 = MonitorFactory(
        organization=org,
        name="Checkout API",
        state=Monitor.STATE_UP,
        last_checked_at=now - timedelta(seconds=15),
        last_response_ms=88,
    )
    m_down = MonitorFactory(
        organization=org,
        name="Search Service",
        state=Monitor.STATE_DOWN,
        last_checked_at=now - timedelta(seconds=20),
        last_cause="The server returned HTTP 503 (expected 200).",
    )
    m_paused = MonitorFactory(
        organization=org,
        name="Staging App",
        state=Monitor.STATE_PAUSED,
    )
    Monitor.objects.filter(pk__in=[m_up1.pk, m_up2.pk, m_down.pk, m_paused.pk]).update(
        created_at=created_earlier
    )

    # Foreign org monitor must not affect counts or appear.
    MonitorFactory(
        organization=other_membership.organization,
        name="Foreign Secret Monitor",
        state=Monitor.STATE_DOWN,
    )

    for idx, ms in enumerate([110, 130, 120, 145]):
        CheckResult.objects.create(
            monitor=m_up1,
            checked_at=now - timedelta(hours=4 - idx),
            ok=True,
            status_code=200,
            response_ms=ms,
        )

    Incident.objects.create(
        organization=org,
        monitor=m_down,
        title="Search Service is down",
        cause="The server returned HTTP 503 (expected 200).",
        started_at=now - timedelta(minutes=10),
    )

    client.force_login(membership.user)
    response = client.get(reverse("monitors:list"))
    assert response.status_code == 200
    body = response.content.decode()

    assert "2 up" in body
    assert "1 down" in body
    assert "1 paused" in body
    assert "1 expiring" in body
    assert "Storefront" in body
    assert "32 s ago" in body
    assert "145 ms" in body
    assert "<polyline" in body
    assert "Foreign Secret Monitor" not in body
    assert response.context["open_incidents_count"] == 1
    assert response.context["expiring_ssl_count"] == 1

    # htmx partial refreshes cleanly.
    partial_resp = client.get(reverse("monitors:overview_partial"))
    assert partial_resp.status_code == 200
    assert "Storefront" in partial_resp.content.decode()


@pytest.mark.django_db
def test_incidents_and_settings_views_render_and_scope_by_org(client):
    membership = MembershipFactory()
    other = MembershipFactory()
    org = membership.organization
    mon = MonitorFactory(organization=org, name="Payments API")
    other_mon = MonitorFactory(organization=other.organization, name="Other API")

    Incident.objects.create(
        organization=org,
        monitor=mon,
        title="Payments API is down",
        cause="The server did not answer within 10 s.",
    )
    Incident.objects.create(
        organization=other.organization,
        monitor=other_mon,
        title="Other org incident",
    )

    client.force_login(membership.user)

    inc_resp = client.get(reverse("incidents:list"))
    assert inc_resp.status_code == 200
    inc_body = inc_resp.content.decode()
    assert "Payments API is down" in inc_body
    assert "Other org incident" not in inc_body

    settings_resp = client.post(
        reverse("accounts:settings"),
        {"name": "Renamed Org", "alert_email": "ops@renamed.example"},
    )
    assert settings_resp.status_code == 302
    org.refresh_from_db()
    assert org.name == "Renamed Org"
    assert org.alert_email == "ops@renamed.example"
