import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from monitors.models import Monitor
from tests.factories import MembershipFactory, MonitorFactory, OrganizationFactory


@pytest.mark.django_db
def test_http_monitor_validation():
    org = OrganizationFactory()

    valid = Monitor(
        organization=org,
        name="Homepage",
        monitor_type=Monitor.TYPE_HTTP,
        target="https://store.example.com/",
        interval_seconds=Monitor.INTERVAL_1M,
        timeout_seconds=10,
        expected_status_code=200,
    )
    valid.full_clean()

    bad_scheme = Monitor(
        organization=org,
        name="FTP Target",
        monitor_type=Monitor.TYPE_HTTP,
        target="ftp://store.example.com",
    )
    with pytest.raises(ValidationError) as exc:
        bad_scheme.full_clean()
    assert "target" in exc.value.message_dict

    bad_status = Monitor(
        organization=org,
        name="Bad status",
        monitor_type=Monitor.TYPE_HTTP,
        target="https://store.example.com",
        expected_status_code=999,
    )
    with pytest.raises(ValidationError) as exc:
        bad_status.full_clean()
    assert "expected_status_code" in exc.value.message_dict


@pytest.mark.django_db
def test_keyword_monitor_requires_keyword():
    org = OrganizationFactory()

    missing_kw = Monitor(
        organization=org,
        name="Checkout keyword",
        monitor_type=Monitor.TYPE_KEYWORD,
        target="https://store.example.com/checkout",
        keyword="   ",
    )
    with pytest.raises(ValidationError) as exc:
        missing_kw.full_clean()
    assert "keyword" in exc.value.message_dict

    valid = Monitor(
        organization=org,
        name="Checkout keyword",
        monitor_type=Monitor.TYPE_KEYWORD,
        target="https://store.example.com/checkout",
        keyword="Add to cart",
        keyword_should_exist=True,
    )
    valid.full_clean()


@pytest.mark.django_db
def test_ssl_and_tcp_monitor_validation():
    org = OrganizationFactory()

    ssl_ok = Monitor(
        organization=org,
        name="TLS cert",
        monitor_type=Monitor.TYPE_SSL,
        target="api.example.com",
    )
    ssl_ok.full_clean()
    assert ssl_ok.parsed_host_port() == ("api.example.com", 443)

    ssl_custom_port = Monitor(
        organization=org,
        name="TLS custom port",
        monitor_type=Monitor.TYPE_SSL,
        target="api.example.com:8443",
    )
    ssl_custom_port.full_clean()
    assert ssl_custom_port.parsed_host_port() == ("api.example.com", 8443)

    ssl_bad_port = Monitor(
        organization=org,
        name="TLS bad port",
        monitor_type=Monitor.TYPE_SSL,
        target="api.example.com:70000",
    )
    with pytest.raises(ValidationError) as exc:
        ssl_bad_port.full_clean()
    assert "target" in exc.value.message_dict

    tcp_ok = Monitor(
        organization=org,
        name="Primary Postgres",
        monitor_type=Monitor.TYPE_TCP,
        target="db.example.com:5432",
    )
    tcp_ok.full_clean()
    assert tcp_ok.parsed_host_port() == ("db.example.com", 5432)

    tcp_no_port = Monitor(
        organization=org,
        name="Missing port",
        monitor_type=Monitor.TYPE_TCP,
        target="db.example.com",
    )
    with pytest.raises(ValidationError) as exc:
        tcp_no_port.full_clean()
    assert "target" in exc.value.message_dict


@pytest.mark.django_db
def test_monitor_crud_and_pause_resume_views(client):
    membership = MembershipFactory()
    client.force_login(membership.user)

    create_resp = client.post(
        reverse("monitors:create"),
        {
            "name": "Public API",
            "monitor_type": Monitor.TYPE_HTTP,
            "target": "https://api.example.com/health",
            "interval_seconds": Monitor.INTERVAL_5M,
            "timeout_seconds": 10,
            "expected_status_code": 200,
            "keyword": "",
            "keyword_should_exist": True,
            "follow_redirects": True,
        },
    )
    assert create_resp.status_code == 302
    monitor = Monitor.objects.get(name="Public API")
    assert monitor.organization == membership.organization
    assert monitor.interval_seconds == Monitor.INTERVAL_5M

    edit_resp = client.post(
        reverse("monitors:edit", args=[monitor.pk]),
        {
            "name": "Core API",
            "monitor_type": Monitor.TYPE_HTTP,
            "target": "https://api.example.com/v2/health",
            "interval_seconds": Monitor.INTERVAL_1M,
            "timeout_seconds": 8,
            "expected_status_code": 200,
            "keyword": "",
            "keyword_should_exist": True,
            "follow_redirects": True,
        },
    )
    assert edit_resp.status_code == 302
    monitor.refresh_from_db()
    assert monitor.name == "Core API"

    pause_resp = client.post(reverse("monitors:toggle_pause", args=[monitor.pk]))
    assert pause_resp.status_code == 302
    monitor.refresh_from_db()
    assert monitor.state == Monitor.STATE_PAUSED
    assert monitor.next_check_at is None

    resume_resp = client.post(reverse("monitors:toggle_pause", args=[monitor.pk]))
    assert resume_resp.status_code == 302
    monitor.refresh_from_db()
    assert monitor.state == Monitor.STATE_UP
    assert monitor.next_check_at is not None

    delete_resp = client.post(reverse("monitors:delete", args=[monitor.pk]))
    assert delete_resp.status_code == 302
    assert not Monitor.objects.filter(pk=monitor.pk).exists()


@pytest.mark.django_db
def test_monitor_views_enforce_strict_org_isolation(client):
    membership_a = MembershipFactory()
    membership_b = MembershipFactory()
    monitor_a = MonitorFactory(organization=membership_a.organization, name="Org A API")
    monitor_b = MonitorFactory(organization=membership_b.organization, name="Org B API")

    client.force_login(membership_a.user)

    list_resp = client.get(reverse("monitors:list"))
    body = list_resp.content.decode()
    assert "Org A API" in body
    assert "Org B API" not in body

    assert client.get(reverse("monitors:edit", args=[monitor_b.pk])).status_code == 404
    assert (
        client.post(reverse("monitors:toggle_pause", args=[monitor_b.pk])).status_code
        == 404
    )
    assert (
        client.post(reverse("monitors:delete", args=[monitor_b.pk])).status_code == 404
    )

    assert Monitor.objects.filter(pk=monitor_b.pk).exists()
    assert Monitor.objects.for_org(membership_a.organization).count() == 1
    assert Monitor.objects.for_org(membership_a.organization).first() == monitor_a
