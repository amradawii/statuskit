import socket
import ssl
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Optional

import httpcore
import httpx
from django.conf import settings
from django.utils import timezone
from httpcore._exceptions import ConnectError, ConnectTimeout, map_exceptions
from httpcore.backends.sync import SyncBackend, SyncStream

from checks.causes import cause_for_exception, cause_for_http_status
from checks.models import CheckResult
from monitors.models import Monitor

USER_AGENT = "StatusKit/1.0"
MAX_REDIRECTS = 10
MAX_RESPONSE_BYTES = 1024 * 1024  # 1 MiB safety cap


@dataclass
class CheckOutcome:
    ok: bool
    status_code: Optional[int] = None
    response_ms: Optional[int] = None
    dns_ms: Optional[int] = None
    connect_ms: Optional[int] = None
    tls_ms: Optional[int] = None
    ttfb_ms: Optional[int] = None
    cause: str = ""
    ssl_expires_at: Optional[datetime] = None
    ssl_issuer: str = ""
    ssl_subject: str = ""


class TimedSyncStream(SyncStream):
    def __init__(self, sock: socket.socket, timings: dict) -> None:
        super().__init__(sock)
        self._timings = timings

    def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: str = None,
        timeout: float = None,
    ):
        start = time.monotonic()
        stream = super().start_tls(
            ssl_context=ssl_context,
            server_hostname=server_hostname,
            timeout=timeout,
        )
        elapsed_ms = int(round((time.monotonic() - start) * 1000))
        self._timings["tls_ms"] = (self._timings.get("tls_ms") or 0) + elapsed_ms
        return TimedSyncStream(stream._sock, self._timings)


class TimedSyncBackend(SyncBackend):
    """httpcore 0.14 SyncBackend capturing DNS/TCP/TLS timings with pluggable DNS."""

    def __init__(
        self,
        timings: dict,
        resolver: Optional[Callable] = None,
        ip_validator: Optional[Callable] = None,
    ) -> None:
        self._timings = timings
        self._resolver = resolver or socket.getaddrinfo
        self._ip_validator = ip_validator

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float = None,
        local_address: str = None,
    ):
        exc_map = {socket.timeout: ConnectTimeout, socket.error: ConnectError}
        with map_exceptions(exc_map):
            dns_start = time.monotonic()
            infos = self._resolver(host, port, 0, socket.SOCK_STREAM)
            dns_ms = int(round((time.monotonic() - dns_start) * 1000))
            self._timings["dns_ms"] = (self._timings.get("dns_ms") or 0) + dns_ms

            if not infos:
                raise socket.gaierror(socket.EAI_NONAME, "No address returned")

            if self._ip_validator is not None:
                for _, _, _, _, sockaddr in infos:
                    self._ip_validator(sockaddr[0], host)

            last_err = None
            sock = None
            connect_start = time.monotonic()
            for family, socktype, proto, _, sockaddr in infos:
                candidate = None
                try:
                    candidate = socket.socket(family, socktype, proto)
                    if timeout is not None:
                        candidate.settimeout(timeout)
                    if local_address is not None:
                        candidate.bind((local_address, 0))
                    candidate.connect(sockaddr)
                    sock = candidate
                    break
                except OSError as exc:
                    last_err = exc
                    if candidate is not None:
                        candidate.close()

            if sock is None:
                if last_err is not None:
                    raise last_err
                raise OSError("Could not connect to resolved addresses.")

            connect_ms = int(round((time.monotonic() - connect_start) * 1000))
            self._timings["connect_ms"] = (
                self._timings.get("connect_ms") or 0
            ) + connect_ms
            return TimedSyncStream(sock, self._timings)


class CheckHTTPTransport(httpx.HTTPTransport):
    """HTTPTransport backed by our custom httpcore 0.14 network backend."""

    def __init__(self, network_backend, verify=True, **kwargs):
        super().__init__(verify=verify, **kwargs)
        ssl_context = httpx.create_ssl_context(verify=verify, trust_env=False)
        self._pool = httpcore.ConnectionPool(
            ssl_context=ssl_context,
            max_connections=4,
            max_keepalive_connections=0,
            http1=True,
            http2=False,
            retries=0,
            network_backend=network_backend,
        )


def _read_bounded_body(response, max_bytes=MAX_RESPONSE_BYTES):
    chunks = []
    total = 0
    for chunk in response.iter_bytes():
        remaining = max_bytes - total
        if remaining <= 0:
            break
        if len(chunk) > remaining:
            chunks.append(chunk[:remaining])
            break
        chunks.append(chunk)
        total += len(chunk)
    return b"".join(chunks)


def run_http_check(
    monitor: Monitor,
    *,
    verify=True,
    resolver: Optional[Callable] = None,
    ip_validator: Optional[Callable] = None,
    read_body: bool = False,
):
    timings = {
        "dns_ms": None,
        "connect_ms": None,
        "tls_ms": None,
        "ttfb_ms": None,
    }
    request_sent_at = [None]

    def trace_callback(event_name, info):
        if event_name == "http11.send_request_headers.complete":
            request_sent_at[0] = time.monotonic()
        elif (
            event_name == "http11.receive_response_headers.complete"
            and request_sent_at[0] is not None
        ):
            timings["ttfb_ms"] = int(
                round((time.monotonic() - request_sent_at[0]) * 1000)
            )

    backend = TimedSyncBackend(
        timings=timings,
        resolver=resolver,
        ip_validator=ip_validator,
    )
    transport = CheckHTTPTransport(network_backend=backend, verify=verify)
    timeout = httpx.Timeout(float(monitor.timeout_seconds))
    start = time.monotonic()
    body_text = ""

    try:
        with httpx.Client(
            transport=transport,
            timeout=timeout,
            follow_redirects=monitor.follow_redirects,
            max_redirects=MAX_REDIRECTS,
            headers={"User-Agent": USER_AGENT},
        ) as client:
            with client.stream(
                "GET",
                monitor.target,
                extensions={"trace": trace_callback},
            ) as response:
                status_code = response.status_code
                if read_body:
                    raw = _read_bounded_body(response)
                    encoding = response.encoding or "utf-8"
                    body_text = raw.decode(encoding, errors="replace")
        total_ms = int(round((time.monotonic() - start) * 1000))
    except Exception as exc:
        total_ms = int(round((time.monotonic() - start) * 1000))
        outcome = CheckOutcome(
            ok=False,
            response_ms=total_ms,
            dns_ms=timings["dns_ms"],
            connect_ms=timings["connect_ms"],
            tls_ms=timings["tls_ms"],
            ttfb_ms=timings["ttfb_ms"],
            cause=cause_for_exception(exc, timeout_seconds=monitor.timeout_seconds),
        )
        return (outcome, "") if read_body else outcome

    if status_code != monitor.expected_status_code:
        outcome = CheckOutcome(
            ok=False,
            status_code=status_code,
            response_ms=total_ms,
            dns_ms=timings["dns_ms"],
            connect_ms=timings["connect_ms"],
            tls_ms=timings["tls_ms"],
            ttfb_ms=timings["ttfb_ms"],
            cause=cause_for_http_status(status_code, monitor.expected_status_code),
        )
        return (outcome, body_text) if read_body else outcome

    outcome = CheckOutcome(
        ok=True,
        status_code=status_code,
        response_ms=total_ms,
        dns_ms=timings["dns_ms"],
        connect_ms=timings["connect_ms"],
        tls_ms=timings["tls_ms"],
        ttfb_ms=timings["ttfb_ms"],
        cause="",
    )
    return (outcome, body_text) if read_body else outcome


def execute_check(monitor: Monitor, **kwargs) -> CheckOutcome:
    if monitor.monitor_type == Monitor.TYPE_HTTP:
        return run_http_check(monitor, **kwargs)
    raise NotImplementedError(
        f"Check runner not implemented for type {monitor.monitor_type!r}."
    )


def record_check_result(
    monitor: Monitor,
    outcome: CheckOutcome,
    *,
    checked_at=None,
    region: Optional[str] = None,
) -> CheckResult:
    timestamp = checked_at or timezone.now()
    return CheckResult.objects.create(
        monitor=monitor,
        checked_at=timestamp,
        ok=outcome.ok,
        status_code=outcome.status_code,
        response_ms=outcome.response_ms,
        dns_ms=outcome.dns_ms,
        connect_ms=outcome.connect_ms,
        tls_ms=outcome.tls_ms,
        ttfb_ms=outcome.ttfb_ms,
        cause=outcome.cause[:255],
        region=region or getattr(settings, "STATUSKIT_REGION", "default"),
    )
