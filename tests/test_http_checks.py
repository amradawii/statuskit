import socket

import pytest

from checks.models import CheckResult
from checks.runners import execute_check, record_check_result
from monitors.models import Monitor
from tests.factories import MonitorFactory
from tests.local_servers import get_closed_local_port, run_local_http_server


@pytest.mark.django_db
def test_http_check_200_records_timings_and_region():
    with run_local_http_server() as (base_url, _, _):
        monitor = MonitorFactory(
            monitor_type=Monitor.TYPE_HTTP,
            target=f"{base_url}/ok",
            expected_status_code=200,
            timeout_seconds=5,
        )
        outcome = execute_check(monitor)
        assert outcome.ok is True
        assert outcome.status_code == 200
        assert outcome.cause == ""
        assert outcome.response_ms is not None and outcome.response_ms >= 0
        assert outcome.dns_ms is not None and outcome.dns_ms >= 0
        assert outcome.connect_ms is not None and outcome.connect_ms >= 0
        assert outcome.ttfb_ms is not None and outcome.ttfb_ms >= 0

        result = record_check_result(monitor, outcome)
        assert CheckResult.objects.count() == 1
        assert result.ok is True
        assert result.status_code == 200
        assert result.region == "default"


@pytest.mark.django_db
def test_http_check_500_returns_plain_english_cause():
    with run_local_http_server() as (base_url, _, _):
        monitor = MonitorFactory(
            monitor_type=Monitor.TYPE_HTTP,
            target=f"{base_url}/error",
            expected_status_code=200,
            timeout_seconds=5,
        )
        outcome = execute_check(monitor)
        assert outcome.ok is False
        assert outcome.status_code == 500
        assert outcome.cause == "The server returned HTTP 500 (expected 200)."


@pytest.mark.django_db
def test_http_check_timeout_returns_plain_english_cause():
    with run_local_http_server() as (base_url, _, _):
        monitor = MonitorFactory(
            monitor_type=Monitor.TYPE_HTTP,
            target=f"{base_url}/slow",
            timeout_seconds=1,
        )
        outcome = execute_check(monitor)
        assert outcome.ok is False
        assert outcome.status_code is None
        assert outcome.cause == "The server did not answer within 1 s."
        assert "ReadTimeout" not in outcome.cause


@pytest.mark.django_db
def test_http_check_refused_port():
    closed_port = get_closed_local_port()
    monitor = MonitorFactory(
        monitor_type=Monitor.TYPE_HTTP,
        target=f"http://127.0.0.1:{closed_port}/",
        timeout_seconds=3,
    )
    outcome = execute_check(monitor)
    assert outcome.ok is False
    assert outcome.cause == "The server refused the connection."


@pytest.mark.django_db
def test_http_check_redirect_loop_and_follow_setting():
    with run_local_http_server() as (base_url, _, _):
        loop_monitor = MonitorFactory(
            monitor_type=Monitor.TYPE_HTTP,
            target=f"{base_url}/redirect-loop",
            follow_redirects=True,
            timeout_seconds=5,
        )
        loop_outcome = execute_check(loop_monitor)
        assert loop_outcome.ok is False
        assert (
            loop_outcome.cause
            == "The server redirected too many times (redirect loop)."
        )

        follow_ok = MonitorFactory(
            monitor_type=Monitor.TYPE_HTTP,
            target=f"{base_url}/redirect-ok",
            follow_redirects=True,
            expected_status_code=200,
            timeout_seconds=5,
        )
        assert execute_check(follow_ok).ok is True

        no_follow = MonitorFactory(
            monitor_type=Monitor.TYPE_HTTP,
            target=f"{base_url}/redirect-ok",
            follow_redirects=False,
            expected_status_code=200,
            timeout_seconds=5,
        )
        no_follow_outcome = execute_check(no_follow)
        assert no_follow_outcome.ok is False
        assert no_follow_outcome.status_code == 302


@pytest.mark.django_db
def test_http_check_dns_failure_via_fake_resolver():
    def failing_resolver(host, port, family=0, socktype=0):
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    monitor = MonitorFactory(
        monitor_type=Monitor.TYPE_HTTP,
        target="http://nonexistent.invalid/",
        timeout_seconds=3,
    )
    outcome = execute_check(monitor, resolver=failing_resolver)
    assert outcome.ok is False
    assert outcome.cause == "Could not look up the domain name (DNS failure)."
