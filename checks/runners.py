import math
import socket
import ssl
import time
from dataclasses import dataclass
from datetime import datetime
from datetime import timezone as dt_timezone
from typing import Callable, Optional

import httpcore
import httpx
from django.conf import settings
from django.utils import timezone
from httpcore import ConnectError, ConnectTimeout
from httpcore._backends.sync import SyncBackend, SyncStream
from httpcore._exceptions import map_exceptions

from checks.causes import cause_for_exception, cause_for_http_status, cause_for_keyword
from checks.models import CheckResult
from checks.safety import validate_ip_address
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


def _format_x509_name(name_tuples):
    fields = {}
    for rdn in name_tuples or ():
        for key, value in rdn:
            fields[key] = value
    org = fields.get("organizationName", "")
    cn = fields.get("commonName", "")
    if org and cn and org != cn:
        return f"{org} ({cn})"
    return cn or org or ""


def _parse_peer_cert(cert_dict):
    if not cert_dict:
        return None, "", ""
    expires_at = None
    not_after = cert_dict.get("notAfter")
    if not_after:
        timestamp = ssl.cert_time_to_seconds(not_after)
        expires_at = datetime.fromtimestamp(timestamp, tz=dt_timezone.utc)
    issuer = _format_x509_name(cert_dict.get("issuer"))
    subject = _format_x509_name(cert_dict.get("subject"))
    return expires_at, issuer[:255], subject[:255]


def ssl_days_remaining(expires_at, now=None):
    if expires_at is None:
        return None
    current = now or timezone.now()
    delta_seconds = (expires_at - current).total_seconds()
    return math.floor(delta_seconds / 86400)


def _open_tcp_socket(
    host,
    port,
    *,
    timeout,
    timings,
    resolver=None,
    ip_validator=None,
    local_address=None,
    socket_options=None,
):
    resolve_fn = resolver or socket.getaddrinfo
    dns_start = time.monotonic()
    infos = resolve_fn(host, port, 0, socket.SOCK_STREAM)
    dns_ms = int(round((time.monotonic() - dns_start) * 1000))
    timings["dns_ms"] = (timings.get("dns_ms") or 0) + dns_ms

    if not infos:
        raise socket.gaierror(socket.EAI_NONAME, "No address returned")

    if ip_validator is not None:
        for _, _, _, _, sockaddr in infos:
            ip_validator(sockaddr[0], host)

    last_err = None
    sock = None
    connect_start = time.monotonic()
    for family, socktype, proto, _, sockaddr in infos:
        candidate = None
        try:
            candidate = socket.socket(family, socktype, proto)
            if timeout is not None:
                candidate.settimeout(timeout)
            for option in socket_options or ():
                candidate.setsockopt(*option)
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
    timings["connect_ms"] = (timings.get("connect_ms") or 0) + connect_ms
    return sock


class TimedSyncStream(SyncStream):
    def __init__(self, sock: socket.socket, timings: dict) -> None:
        super().__init__(sock)
        self._timings = timings

    def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: Optional[str] = None,
        timeout: Optional[float] = None,
    ):
        start = time.monotonic()
        stream = super().start_tls(
            ssl_context=ssl_context,
            server_hostname=server_hostname,
            timeout=timeout,
        )
        elapsed_ms = int(round((time.monotonic() - start) * 1000))
        self._timings["tls_ms"] = (self._timings.get("tls_ms") or 0) + elapsed_ms
        ssl_obj = stream.get_extra_info("ssl_object")
        if ssl_obj is not None:
            self._timings["peer_cert"] = ssl_obj.getpeercert()
        elif isinstance(stream._sock, ssl.SSLSocket):
            self._timings["peer_cert"] = stream._sock.getpeercert()
        return TimedSyncStream(stream._sock, self._timings)


class TimedSyncBackend(SyncBackend):
    """httpcore 1.0 SyncBackend capturing DNS/TCP/TLS timings with pluggable DNS."""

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
        timeout: Optional[float] = None,
        local_address: Optional[str] = None,
        socket_options=None,
    ):
        exc_map = {TimeoutError: ConnectTimeout, OSError: ConnectError}
        with map_exceptions(exc_map):
            sock = _open_tcp_socket(
                host,
                port,
                timeout=timeout,
                timings=self._timings,
                resolver=self._resolver,
                ip_validator=self._ip_validator,
                local_address=local_address,
                socket_options=socket_options,
            )
            return TimedSyncStream(sock, self._timings)


class CheckHTTPTransport(httpx.HTTPTransport):
    """HTTPTransport backed by our custom httpcore 1.0 network backend."""

    def __init__(self, network_backend, verify=True, **kwargs):
        ssl_context = _build_ssl_context(verify=verify)
        super().__init__(verify=ssl_context, **kwargs)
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
        "peer_cert": None,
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
        ip_validator=(
            ip_validator if ip_validator is not None else validate_ip_address
        ),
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

    expires_at, issuer, subject = _parse_peer_cert(timings["peer_cert"])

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
            ssl_expires_at=expires_at,
            ssl_issuer=issuer,
            ssl_subject=subject,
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
        ssl_expires_at=expires_at,
        ssl_issuer=issuer,
        ssl_subject=subject,
    )
    return (outcome, body_text) if read_body else outcome


def run_keyword_check(
    monitor: Monitor,
    *,
    verify=True,
    resolver: Optional[Callable] = None,
    ip_validator: Optional[Callable] = None,
) -> CheckOutcome:
    outcome, body_text = run_http_check(
        monitor,
        verify=verify,
        resolver=resolver,
        ip_validator=ip_validator,
        read_body=True,
    )
    if not outcome.ok:
        return outcome

    found = monitor.keyword in body_text
    if monitor.keyword_should_exist and not found:
        outcome.ok = False
        outcome.cause = cause_for_keyword(monitor.keyword, should_exist=True)
    elif not monitor.keyword_should_exist and found:
        outcome.ok = False
        outcome.cause = cause_for_keyword(monitor.keyword, should_exist=False)
    return outcome


def _build_ssl_context(verify=True):
    if isinstance(verify, ssl.SSLContext):
        return verify
    ctx = ssl.create_default_context()
    if isinstance(verify, str):
        ctx.load_verify_locations(cafile=verify)
    elif verify is False:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def run_ssl_check(
    monitor: Monitor,
    *,
    verify=True,
    resolver: Optional[Callable] = None,
    ip_validator: Optional[Callable] = None,
) -> CheckOutcome:
    host, port = monitor.parsed_host_port()
    timings = {"dns_ms": None, "connect_ms": None, "tls_ms": None}
    timeout = float(monitor.timeout_seconds)
    start = time.monotonic()

    sock = None
    sslsock = None
    try:
        sock = _open_tcp_socket(
            host,
            port,
            timeout=timeout,
            timings=timings,
            resolver=resolver,
            ip_validator=(
                ip_validator if ip_validator is not None else validate_ip_address
            ),
        )
        ssl_context = _build_ssl_context(verify=verify)
        tls_start = time.monotonic()
        sslsock = ssl_context.wrap_socket(sock, server_hostname=host)
        timings["tls_ms"] = int(round((time.monotonic() - tls_start) * 1000))
        peer_cert = sslsock.getpeercert()
        total_ms = int(round((time.monotonic() - start) * 1000))
    except Exception as exc:
        total_ms = int(round((time.monotonic() - start) * 1000))
        return CheckOutcome(
            ok=False,
            response_ms=total_ms,
            dns_ms=timings["dns_ms"],
            connect_ms=timings["connect_ms"],
            tls_ms=timings["tls_ms"],
            cause=cause_for_exception(exc, timeout_seconds=monitor.timeout_seconds),
        )
    finally:
        if sslsock is not None:
            sslsock.close()
        elif sock is not None:
            sock.close()

    expires_at, issuer, subject = _parse_peer_cert(peer_cert)
    if expires_at is not None and expires_at <= timezone.now():
        return CheckOutcome(
            ok=False,
            response_ms=total_ms,
            dns_ms=timings["dns_ms"],
            connect_ms=timings["connect_ms"],
            tls_ms=timings["tls_ms"],
            cause="The SSL certificate has expired.",
            ssl_expires_at=expires_at,
            ssl_issuer=issuer,
            ssl_subject=subject,
        )

    return CheckOutcome(
        ok=True,
        response_ms=total_ms,
        dns_ms=timings["dns_ms"],
        connect_ms=timings["connect_ms"],
        tls_ms=timings["tls_ms"],
        cause="",
        ssl_expires_at=expires_at,
        ssl_issuer=issuer,
        ssl_subject=subject,
    )


def run_tcp_check(
    monitor: Monitor,
    *,
    resolver: Optional[Callable] = None,
    ip_validator: Optional[Callable] = None,
) -> CheckOutcome:
    host, port = monitor.parsed_host_port()
    timings = {"dns_ms": None, "connect_ms": None}
    timeout = float(monitor.timeout_seconds)
    start = time.monotonic()

    sock = None
    try:
        sock = _open_tcp_socket(
            host,
            port,
            timeout=timeout,
            timings=timings,
            resolver=resolver,
            ip_validator=(
                ip_validator if ip_validator is not None else validate_ip_address
            ),
        )
        total_ms = int(round((time.monotonic() - start) * 1000))
    except Exception as exc:
        total_ms = int(round((time.monotonic() - start) * 1000))
        return CheckOutcome(
            ok=False,
            response_ms=total_ms,
            dns_ms=timings["dns_ms"],
            connect_ms=timings["connect_ms"],
            cause=cause_for_exception(exc, timeout_seconds=monitor.timeout_seconds),
        )
    finally:
        if sock is not None:
            sock.close()

    return CheckOutcome(
        ok=True,
        response_ms=total_ms,
        dns_ms=timings["dns_ms"],
        connect_ms=timings["connect_ms"],
        cause="",
    )


def execute_check(monitor: Monitor, **kwargs) -> CheckOutcome:
    if monitor.monitor_type == Monitor.TYPE_HTTP:
        return run_http_check(monitor, **kwargs)
    if monitor.monitor_type == Monitor.TYPE_KEYWORD:
        return run_keyword_check(monitor, **kwargs)
    if monitor.monitor_type == Monitor.TYPE_SSL:
        return run_ssl_check(monitor, **kwargs)
    if monitor.monitor_type == Monitor.TYPE_TCP:
        tcp_kwargs = {
            k: v for k, v in kwargs.items() if k in ("resolver", "ip_validator")
        }
        return run_tcp_check(monitor, **tcp_kwargs)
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
