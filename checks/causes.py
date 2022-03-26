import errno
import socket
import ssl

import httpx

from checks.safety import BlockedTargetError


def _iter_exception_chain(exc):
    seen = set()
    current = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def cause_for_http_status(actual_code, expected_code):
    return f"The server returned HTTP {actual_code} (expected {expected_code})."


def cause_for_keyword(keyword, should_exist):
    if should_exist:
        return f'The expected keyword "{keyword}" was not found on the page.'
    return f'The keyword "{keyword}" was found on the page, but should not be present.'


def cause_for_ssl_error(exc):
    message = str(exc).lower()
    if "expired" in message or "not yet valid" in message:
        if "not yet valid" in message:
            return "The SSL certificate is not valid yet."
        return "The SSL certificate has expired."
    if (
        "hostname mismatch" in message
        or "ip address mismatch" in message
        or "doesn't match" in message
        or "does not match" in message
    ):
        return "The SSL certificate does not match this domain name."
    if (
        "self signed" in message
        or "self-signed" in message
        or "unable to get local issuer" in message
        or "unable to verify the first certificate" in message
        or "untrusted" in message
        or "unknown ca" in message
    ):
        return "The SSL certificate is not trusted."
    return "Could not establish a secure TLS connection."


def cause_for_exception(exc, timeout_seconds=None):
    chain = list(_iter_exception_chain(exc))

    for err in chain:
        if isinstance(err, BlockedTargetError):
            return str(err)

    for err in chain:
        if isinstance(err, httpx.TooManyRedirects):
            return "The server redirected too many times (redirect loop)."

    for err in chain:
        if isinstance(err, (httpx.TimeoutException, socket.timeout, TimeoutError)):
            if timeout_seconds:
                return f"The server did not answer within {timeout_seconds} s."
            return "The server did not answer before the timeout."

    for err in chain:
        if isinstance(err, (ssl.SSLCertVerificationError, ssl.SSLError)):
            return cause_for_ssl_error(err)

    for err in chain:
        if isinstance(err, socket.gaierror):
            return "Could not look up the domain name (DNS failure)."

    for err in chain:
        if isinstance(err, ConnectionRefusedError) or (
            isinstance(err, OSError) and err.errno == errno.ECONNREFUSED
        ):
            return "The server refused the connection."

    for err in chain:
        if isinstance(
            err, (ConnectionResetError, BrokenPipeError, httpx.RemoteProtocolError)
        ):
            return "The server closed the connection unexpectedly."

    for err in chain:
        msg = str(err).lower()
        if "name or service not known" in msg or "temporary failure in name" in msg:
            return "Could not look up the domain name (DNS failure)."
        if "connection refused" in msg:
            return "The server refused the connection."
        if "timed out" in msg:
            if timeout_seconds:
                return f"The server did not answer within {timeout_seconds} s."
            return "The server did not answer before the timeout."
        if "certificate" in msg or "ssl" in msg or "tls" in msg:
            return cause_for_ssl_error(err)

    if any(
        isinstance(err, (httpx.ConnectError, httpx.NetworkError, OSError))
        for err in chain
    ):
        return "Could not connect to the server."

    return "The check failed unexpectedly."
