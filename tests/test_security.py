import socket

import pytest
from django.core.exceptions import ValidationError
from django.test import override_settings
from django.urls import reverse

from checks.runners import execute_check
from checks.safety import is_ip_blocked
from monitors.models import Monitor
from statuspages.models import StatusPage
from tests.factories import MonitorFactory, OrganizationFactory
from tests.local_servers import run_local_http_server


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "127.255.255.254",
        "10.0.0.1",
        "172.16.0.1",
        "192.168.1.10",
        "169.254.169.254",
        "100.64.0.1",
        "0.0.0.0",
        "::1",
        "fc00::1",
        "fe80::1",
        "::ffff:127.0.0.1",
        "::ffff:169.254.169.254",
    ],
)
def test_private_and_reserved_ips_are_blocked(ip):
    assert is_ip_blocked(ip) is True


@pytest.mark.parametrize("ip", ["93.184.216.34", "1.1.1.1", "2606:2800:220:1::1"])
def test_public_ips_are_allowed(ip):
    assert is_ip_blocked(ip) is False


@pytest.mark.django_db
@override_settings(ALLOW_PRIVATE_TARGETS=False)
def test_monitor_validation_blocks_private_targets_when_disallowed():
    org = OrganizationFactory()
    for mtype, target in [
        (Monitor.TYPE_HTTP, "http://127.0.0.1:8000/"),
        (Monitor.TYPE_HTTP, "http://localhost/admin"),
        (Monitor.TYPE_HTTP, "http://169.254.169.254/latest/meta-data/"),
        (Monitor.TYPE_TCP, "10.0.0.5:5432"),
        (Monitor.TYPE_SSL, "service.internal:443"),
    ]:
        mon = Monitor(
            organization=org,
            name="Blocked target",
            monitor_type=mtype,
            target=target,
        )
        with pytest.raises(ValidationError) as exc:
            mon.full_clean()
        assert "target" in exc.value.message_dict


@pytest.mark.django_db
@override_settings(ALLOW_PRIVATE_TARGETS=True)
def test_monitor_validation_allows_private_targets_when_opted_in():
    org = OrganizationFactory()
    mon = Monitor(
        organization=org,
        name="Internal Intranet",
        monitor_type=Monitor.TYPE_HTTP,
        target="http://192.168.1.20:8080/health",
    )
    mon.full_clean()


@pytest.mark.django_db
@override_settings(ALLOW_PRIVATE_TARGETS=False)
def test_connect_time_ssrf_blocks_dns_rebinding_across_http_ssl_and_tcp():
    def rebinding_resolver(host, port, family=0, socktype=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]

    for mtype, target in [
        (Monitor.TYPE_HTTP, "http://rebind.example.com/"),
        (Monitor.TYPE_SSL, "rebind.example.com:443"),
        (Monitor.TYPE_TCP, "rebind.example.com:5432"),
    ]:
        mon = MonitorFactory(monitor_type=mtype, target=target, timeout_seconds=3)
        outcome = execute_check(mon, resolver=rebinding_resolver)
        assert outcome.ok is False
        assert (
            outcome.cause
            == "This target resolves to a private or restricted network address."
        )


@pytest.mark.django_db
@override_settings(ALLOW_PRIVATE_TARGETS=False)
def test_http_redirect_to_private_metadata_ip_is_blocked():
    with run_local_http_server() as (_, _, port):
        # Allow the initial public-looking hop to reach our local server, then
        # let the redirect to 169.254.169.254 hit the real validator!
        def hop_aware_resolver(host, req_port, family=0, socktype=0):
            if host == "public-hop.example":
                return [
                    (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))
                ]
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (host, req_port))]

        def hop_aware_validator(ip_str, host):
            if host == "public-hop.example":
                return
            from checks.safety import validate_ip_address

            validate_ip_address(ip_str, host)

        mon = MonitorFactory(
            monitor_type=Monitor.TYPE_HTTP,
            target=f"http://public-hop.example:{port}/redirect-private",
            follow_redirects=True,
            timeout_seconds=3,
        )
        outcome = execute_check(
            mon,
            resolver=hop_aware_resolver,
            ip_validator=hop_aware_validator,
        )
        assert outcome.ok is False
        assert (
            outcome.cause
            == "This target resolves to a private or restricted network address."
        )


@pytest.mark.django_db
def test_login_endpoint_is_rate_limited(client):
    url = reverse("accounts:login")
    for _ in range(10):
        resp = client.post(
            url,
            {"email": "nobody@example.com", "password": "wrong"},
            REMOTE_ADDR="198.51.100.10",
        )
        assert resp.status_code == 200

    blocked = client.post(
        url,
        {"email": "nobody@example.com", "password": "wrong"},
        REMOTE_ADDR="198.51.100.10",
    )
    assert blocked.status_code == 429
    assert "Retry-After" in blocked
    assert "Too many requests" in blocked.content.decode()

    # Different client IP is unaffected.
    other_ip = client.post(
        url,
        {"email": "nobody@example.com", "password": "wrong"},
        REMOTE_ADDR="198.51.100.11",
    )
    assert other_ip.status_code == 200


@pytest.mark.django_db
def test_public_subscribe_endpoint_is_rate_limited(client):
    org = OrganizationFactory()
    page = StatusPage.objects.create(
        organization=org, title="Rate Limit Co", slug="rl-co", is_published=True
    )
    url = reverse("public_status_subscribe", args=[page.slug])

    for idx in range(5):
        resp = client.post(
            url,
            {"email": f"user{idx}@example.com"},
            REMOTE_ADDR="203.0.113.5",
        )
        assert resp.status_code == 302

    blocked = client.post(
        url,
        {"email": "user99@example.com"},
        REMOTE_ADDR="203.0.113.5",
    )
    assert blocked.status_code == 429
    assert "Retry-After" in blocked
    assert "Too many requests" in blocked.content.decode()
