from datetime import datetime
from datetime import timezone as dt_timezone
from unittest.mock import patch

import pytest
from django.core import mail
from freezegun import freeze_time

from alerts.models import AlertLog
from alerts.services import (
    get_organization_alert_recipients,
    send_incident_alert,
    send_ssl_expiry_warning,
)
from checks.runners import CheckOutcome
from checks.tasks import run_check_for_monitor
from incidents.models import Incident
from incidents.services import EVENT_DOWN, EVENT_RECOVERED, enter_maintenance
from monitors.models import Monitor
from statuskit.settings import dev as dev_settings
from tests.factories import (
    MembershipFactory,
    MonitorFactory,
    OrganizationFactory,
    UserFactory,
)


def _fail(cause="The server returned HTTP 503 (expected 200)."):
    return CheckOutcome(ok=False, status_code=503, response_ms=30, cause=cause)


def _ok(ssl_expires_at=None, ssl_issuer="Let's Encrypt (R3)"):
    return CheckOutcome(
        ok=True,
        status_code=200,
        response_ms=20,
        cause="",
        ssl_expires_at=ssl_expires_at,
        ssl_issuer=ssl_issuer,
    )


@pytest.mark.django_db
def test_alert_recipients_include_all_active_members_and_org_alert_email():
    org = OrganizationFactory(alert_email="ops-team@example.com")
    m1 = MembershipFactory(
        organization=org, user=UserFactory(email="alice@example.com")
    )
    MembershipFactory(organization=org, user=UserFactory(email="bob@example.com"))
    inactive_user = UserFactory(email="gone@example.com", is_active=False)
    MembershipFactory(organization=org, user=inactive_user)

    recipients = get_organization_alert_recipients(org)
    assert recipients == [
        "alice@example.com",
        "bob@example.com",
        "ops-team@example.com",
    ]
    assert m1.user.email in recipients


@pytest.mark.django_db(transaction=True)
def test_one_alert_per_state_change_no_false_alarms_and_dedupe():
    org = OrganizationFactory(alert_email="alerts@example.com")
    MembershipFactory(organization=org, user=UserFactory(email="owner@example.com"))
    monitor = MonitorFactory(organization=org, name="Shop API", state=Monitor.STATE_UP)

    t0 = datetime(2022, 2, 5, 18, 0, 0, tzinfo=dt_timezone.utc)
    t1 = datetime(2022, 2, 5, 18, 0, 20, tzinfo=dt_timezone.utc)
    t2 = datetime(2022, 2, 5, 18, 1, 20, tzinfo=dt_timezone.utc)
    t3 = datetime(2022, 2, 5, 18, 6, 20, tzinfo=dt_timezone.utc)
    t4 = datetime(2022, 2, 5, 18, 7, 20, tzinfo=dt_timezone.utc)

    # First failure -> NO email sent.
    with patch("checks.tasks.run_check.apply_async"):
        run_check_for_monitor(monitor.id, check_fn=lambda m: _fail(), now=t0)
    assert len(mail.outbox) == 0

    # Second failure -> confirmed down -> exactly 1 down email (text + HTML).
    run_check_for_monitor(
        monitor.id, is_confirmation=True, check_fn=lambda m: _fail(), now=t1
    )
    assert len(mail.outbox) == 1
    down_email = mail.outbox[0]
    assert down_email.subject == "[StatusKit] Shop API is down"
    assert sorted(down_email.to) == ["alerts@example.com", "owner@example.com"]
    assert "HTTP 503" in down_email.body
    assert len(down_email.alternatives) == 1
    assert down_email.alternatives[0][1] == "text/html"
    assert "Shop API is down" in down_email.alternatives[0][0]

    # Third failure while already down -> still only 1 email.
    run_check_for_monitor(monitor.id, check_fn=lambda m: _fail(), now=t2)
    assert len(mail.outbox) == 1

    # Direct duplicate invocation is blocked by DB dedupe_key.
    incident = Incident.objects.get(monitor=monitor)
    assert send_incident_alert(incident, EVENT_DOWN) is False
    assert len(mail.outbox) == 1

    # Recovery -> exactly 1 recovery email with outage duration.
    run_check_for_monitor(monitor.id, check_fn=lambda m: _ok(), now=t3)
    assert len(mail.outbox) == 2
    rec_email = mail.outbox[1]
    assert rec_email.subject == "[StatusKit] Shop API has recovered"
    assert "6 m" in rec_email.body
    assert len(rec_email.alternatives) == 1

    # Another passing check & direct duplicate call -> no extra recovery email.
    run_check_for_monitor(monitor.id, check_fn=lambda m: _ok(), now=t4)
    assert send_incident_alert(incident, EVENT_RECOVERED) is False
    assert len(mail.outbox) == 2
    assert AlertLog.objects.count() == 2


@pytest.mark.django_db(transaction=True)
def test_ssl_expiry_warnings_sent_once_per_threshold_14_7_1():
    org = OrganizationFactory()
    MembershipFactory(organization=org, user=UserFactory(email="ops@example.com"))
    monitor = MonitorFactory(
        organization=org,
        name="Store TLS",
        monitor_type=Monitor.TYPE_SSL,
        target="store.example.com",
    )
    expiry = datetime(2022, 2, 20, 12, 0, 0, tzinfo=dt_timezone.utc)

    # 20 days out -> no warning.
    with freeze_time("2022-01-31 12:00:00"):
        run_check_for_monitor(
            monitor.id,
            check_fn=lambda m: _ok(ssl_expires_at=expiry),
            now=datetime(2022, 1, 31, 12, 0, 0, tzinfo=dt_timezone.utc),
        )
    assert len(mail.outbox) == 0

    # 14 days out -> 14-day warning sent once.
    with freeze_time("2022-02-06 12:00:00"):
        run_check_for_monitor(
            monitor.id,
            check_fn=lambda m: _ok(ssl_expires_at=expiry),
            now=datetime(2022, 2, 6, 12, 0, 0, tzinfo=dt_timezone.utc),
        )
        # Repeat check at 13 days -> still in 14-day bucket -> deduplicated!
        run_check_for_monitor(
            monitor.id,
            check_fn=lambda m: _ok(ssl_expires_at=expiry),
            now=datetime(2022, 2, 7, 12, 0, 0, tzinfo=dt_timezone.utc),
        )
    assert len(mail.outbox) == 1
    assert "expires in 14 days" in mail.outbox[0].subject

    # 7 days out -> 7-day warning sent once.
    with freeze_time("2022-02-13 12:00:00"):
        run_check_for_monitor(
            monitor.id,
            check_fn=lambda m: _ok(ssl_expires_at=expiry),
            now=datetime(2022, 2, 13, 12, 0, 0, tzinfo=dt_timezone.utc),
        )
        run_check_for_monitor(
            monitor.id,
            check_fn=lambda m: _ok(ssl_expires_at=expiry),
            now=datetime(2022, 2, 14, 12, 0, 0, tzinfo=dt_timezone.utc),
        )
    assert len(mail.outbox) == 2
    assert "expires in 7 days" in mail.outbox[1].subject

    # 1 day out -> 1-day warning sent once.
    with freeze_time("2022-02-19 12:00:00"):
        run_check_for_monitor(
            monitor.id,
            check_fn=lambda m: _ok(ssl_expires_at=expiry),
            now=datetime(2022, 2, 19, 12, 0, 0, tzinfo=dt_timezone.utc),
        )
        assert send_ssl_expiry_warning(monitor, 1) is False
    assert len(mail.outbox) == 3
    assert "expires in 1 day" in mail.outbox[2].subject


@pytest.mark.django_db(transaction=True)
def test_maintenance_suppresses_ssl_and_outage_alerts():
    org = OrganizationFactory()
    MembershipFactory(organization=org, user=UserFactory(email="ops@example.com"))
    monitor = MonitorFactory(organization=org, state=Monitor.STATE_UP)
    enter_maintenance(monitor)
    expiry = datetime(2022, 2, 8, 12, 0, 0, tzinfo=dt_timezone.utc)

    with freeze_time("2022-02-05 12:00:00"):
        run_check_for_monitor(monitor.id, check_fn=lambda m: _fail())
        run_check_for_monitor(
            monitor.id, is_confirmation=True, check_fn=lambda m: _fail()
        )
        run_check_for_monitor(monitor.id, check_fn=lambda m: _ok(ssl_expires_at=expiry))
    assert len(mail.outbox) == 0


def test_dev_settings_use_mailhog_smtp():
    default_mailer = dev_settings.MAILERS["default"]
    assert default_mailer["BACKEND"] == "django.core.mail.backends.smtp.EmailBackend"
    assert default_mailer["OPTIONS"]["host"] == "mailhog"
    assert default_mailer["OPTIONS"]["port"] == 1025
