import socket
from datetime import datetime
from datetime import timezone as dt_timezone

import pytest
from freezegun import freeze_time

from checks.runners import execute_check, ssl_days_remaining
from monitors.models import Monitor
from tests.factories import MonitorFactory
from tests.local_servers import (
    create_test_ca,
    get_closed_local_port,
    run_local_http_server,
    run_local_tcp_server,
    run_local_tls_server,
)


def _localhost_resolver(host, port, family=0, socktype=0):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]


@pytest.mark.django_db
def test_keyword_check_present_and_missing():
    with run_local_http_server() as (base_url, _, _):
        ok_monitor = MonitorFactory(
            monitor_type=Monitor.TYPE_KEYWORD,
            target=f"{base_url}/ok",
            keyword="storefront is up",
            keyword_should_exist=True,
        )
        ok_outcome = execute_check(ok_monitor)
        assert ok_outcome.ok is True
        assert ok_outcome.status_code == 200
        assert ok_outcome.cause == ""

        missing_monitor = MonitorFactory(
            monitor_type=Monitor.TYPE_KEYWORD,
            target=f"{base_url}/ok",
            keyword="Checkout Ready",
            keyword_should_exist=True,
        )
        missing_outcome = execute_check(missing_monitor)
        assert missing_outcome.ok is False
        assert (
            missing_outcome.cause
            == 'The expected keyword "Checkout Ready" was not found on the page.'
        )


@pytest.mark.django_db
def test_keyword_check_forbidden_absent_and_present():
    with run_local_http_server() as (base_url, _, _):
        clean_monitor = MonitorFactory(
            monitor_type=Monitor.TYPE_KEYWORD,
            target=f"{base_url}/ok",
            keyword="Scheduled maintenance",
            keyword_should_exist=False,
        )
        assert execute_check(clean_monitor).ok is True

        triggered_monitor = MonitorFactory(
            monitor_type=Monitor.TYPE_KEYWORD,
            target=f"{base_url}/maintenance-banner",
            keyword="Scheduled maintenance",
            keyword_should_exist=False,
        )
        outcome = execute_check(triggered_monitor)
        assert outcome.ok is False
        assert "should not be present" in outcome.cause


@pytest.mark.django_db
def test_ssl_check_valid_certificate_extracts_metadata():
    with run_local_tls_server(
        common_name="localhost",
        san_dns=("localhost",),
        san_ips=("127.0.0.1",),
        not_before_offset_days=-30,
        not_after_offset_days=60,
    ) as (_, host, port, ca_path):
        monitor = MonitorFactory(
            monitor_type=Monitor.TYPE_SSL,
            target=f"{host}:{port}",
            timeout_seconds=5,
        )
        outcome = execute_check(
            monitor,
            verify=ca_path,
            resolver=_localhost_resolver,
        )
        assert outcome.ok is True
        assert outcome.cause == ""
        assert outcome.ssl_expires_at is not None
        assert "StatusKit Test CA" in outcome.ssl_issuer
        assert outcome.ssl_subject == "localhost"
        assert outcome.tls_ms is not None and outcome.tls_ms >= 0


@pytest.mark.django_db
def test_ssl_check_expired_certificate():
    with run_local_tls_server(
        common_name="localhost",
        san_dns=("localhost",),
        san_ips=("127.0.0.1",),
        not_before_offset_days=-90,
        not_after_offset_days=-2,
    ) as (_, host, port, ca_path):
        monitor = MonitorFactory(
            monitor_type=Monitor.TYPE_SSL,
            target=f"{host}:{port}",
            timeout_seconds=5,
        )
        outcome = execute_check(
            monitor,
            verify=ca_path,
            resolver=_localhost_resolver,
        )
        assert outcome.ok is False
        assert outcome.cause == "The SSL certificate has expired."


@pytest.mark.django_db
def test_ssl_check_wrong_host_certificate():
    with run_local_tls_server(
        common_name="other.example.com",
        san_dns=("other.example.com",),
        san_ips=(),
        not_before_offset_days=-30,
        not_after_offset_days=60,
    ) as (_, host, port, ca_path):
        monitor = MonitorFactory(
            monitor_type=Monitor.TYPE_SSL,
            target=f"{host}:{port}",
            timeout_seconds=5,
        )
        outcome = execute_check(
            monitor,
            verify=ca_path,
            resolver=_localhost_resolver,
        )
        assert outcome.ok is False
        assert outcome.cause == "The SSL certificate does not match this domain name."


@pytest.mark.django_db
def test_ssl_check_untrusted_certificate():
    other_ca = create_test_ca("Different Untrusted CA")
    with run_local_tls_server(
        common_name="localhost",
        san_dns=("localhost",),
        san_ips=("127.0.0.1",),
        trusted_ca=other_ca,
    ) as (_, host, port, ca_path):
        monitor = MonitorFactory(
            monitor_type=Monitor.TYPE_SSL,
            target=f"{host}:{port}",
            timeout_seconds=5,
        )
        outcome = execute_check(
            monitor,
            verify=ca_path,
            resolver=_localhost_resolver,
        )
        assert outcome.ok is False
        assert outcome.cause == "The SSL certificate is not trusted."


@pytest.mark.django_db
def test_https_http_check_captures_ssl_details():
    with run_local_tls_server() as (base_url, _, _, ca_path):
        monitor = MonitorFactory(
            monitor_type=Monitor.TYPE_HTTP,
            target=f"{base_url}/ok",
            expected_status_code=200,
            timeout_seconds=5,
        )
        outcome = execute_check(
            monitor,
            verify=ca_path,
            resolver=_localhost_resolver,
        )
        assert outcome.ok is True
        assert outcome.ssl_expires_at is not None
        assert "StatusKit Test CA" in outcome.ssl_issuer


@freeze_time("2022-01-22 17:30:00")
def test_ssl_days_remaining_with_frozen_2022_time():
    expires = datetime(2022, 1, 29, 17, 30, 0, tzinfo=dt_timezone.utc)
    assert ssl_days_remaining(expires) == 7

    expired = datetime(2022, 1, 21, 17, 30, 0, tzinfo=dt_timezone.utc)
    assert ssl_days_remaining(expired) == -1


@pytest.mark.django_db
def test_tcp_check_open_and_closed_ports():
    with run_local_tcp_server() as (host, port):
        open_monitor = MonitorFactory(
            monitor_type=Monitor.TYPE_TCP,
            target=f"{host}:{port}",
            timeout_seconds=3,
        )
        open_outcome = execute_check(open_monitor)
        assert open_outcome.ok is True
        assert open_outcome.cause == ""
        assert open_outcome.connect_ms is not None and open_outcome.connect_ms >= 0

    closed_port = get_closed_local_port()
    closed_monitor = MonitorFactory(
        monitor_type=Monitor.TYPE_TCP,
        target=f"127.0.0.1:{closed_port}",
        timeout_seconds=3,
    )
    closed_outcome = execute_check(closed_monitor)
    assert closed_outcome.ok is False
    assert closed_outcome.cause == "The server refused the connection."


@pytest.mark.django_db
def test_tcp_check_dns_failure():
    def failing_resolver(host, port, family=0, socktype=0):
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    monitor = MonitorFactory(
        monitor_type=Monitor.TYPE_TCP,
        target="db.nonexistent.invalid:5432",
        timeout_seconds=3,
    )
    outcome = execute_check(monitor, resolver=failing_resolver)
    assert outcome.ok is False
    assert outcome.cause == "Could not look up the domain name (DNS failure)."
