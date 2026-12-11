import ipaddress
import os
import socket
import socketserver
import ssl
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


class LocalTestHTTPHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def _send(
        self, code, body="", content_type="text/plain; charset=utf-8", headers=None
    ):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if data:
            self.wfile.write(data)

    def do_GET(self):
        if self.path == "/ok":
            self._send(200, "StatusKit storefront is up and running.")
        elif self.path == "/error":
            self._send(500, "Internal error")
        elif self.path == "/slow":
            time.sleep(1.5)
            self._send(200, "Finally answered")
        elif self.path == "/redirect-loop":
            self._send(302, "", headers={"Location": "/redirect-loop"})
        elif self.path == "/redirect-ok":
            self._send(302, "", headers={"Location": "/ok"})
        elif self.path == "/redirect-private":
            self._send(
                302,
                "",
                headers={"Location": "http://169.254.169.254/latest/meta-data/"},
            )
        elif self.path == "/maintenance-banner":
            self._send(200, "Scheduled maintenance in progress")
        else:
            self._send(404, "Not found")


@contextmanager
def run_local_http_server(handler_class=LocalTestHTTPHandler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_class)
    host, port = server.server_address
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://{host}:{port}", host, port
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


class _AcceptCloseHandler(socketserver.BaseRequestHandler):
    def handle(self):
        return


class _LocalTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


@contextmanager
def run_local_tcp_server():
    server = _LocalTCPServer(("127.0.0.1", 0), _AcceptCloseHandler)
    host, port = server.server_address
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield host, port
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def get_closed_local_port():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def create_test_ca(common_name="StatusKit Test CA"):
    now = datetime.now(dt_timezone.utc)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, common_name),
            x509.NameAttribute(NameOID.COMMON_NAME, common_name),
        ]
    )
    ski = x509.SubjectKeyIdentifier.from_public_key(key.public_key())
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=365))
        .not_valid_after(now + timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(ski, critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(ski),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    return key, cert


def issue_test_cert(
    ca_key,
    ca_cert,
    *,
    common_name="localhost",
    san_dns=("localhost",),
    san_ips=("127.0.0.1",),
    not_before_offset_days=-30,
    not_after_offset_days=60,
):
    now = datetime.now(dt_timezone.utc)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
    san_entries = [x509.DNSName(name) for name in san_dns] + [
        x509.IPAddress(ipaddress.ip_address(ip)) for ip in san_ips
    ]
    ca_ski = ca_cert.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now + timedelta(days=not_before_offset_days))
        .not_valid_after(now + timedelta(days=not_after_offset_days))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=True,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(key.public_key()),
            critical=False,
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(ca_ski),
            critical=False,
        )
        .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    return key, cert


@contextmanager
def run_local_tls_server(
    *,
    common_name="localhost",
    san_dns=("localhost",),
    san_ips=("127.0.0.1",),
    not_before_offset_days=-30,
    not_after_offset_days=60,
    trusted_ca=None,
    handler_class=LocalTestHTTPHandler,
):
    ca_key, ca_cert = create_test_ca("StatusKit Test CA")
    leaf_key, leaf_cert = issue_test_cert(
        ca_key,
        ca_cert,
        common_name=common_name,
        san_dns=san_dns,
        san_ips=san_ips,
        not_before_offset_days=not_before_offset_days,
        not_after_offset_days=not_after_offset_days,
    )
    verify_ca_cert = trusted_ca[1] if trusted_ca is not None else ca_cert

    with tempfile.TemporaryDirectory() as tmpdir:
        ca_path = os.path.join(tmpdir, "ca.pem")
        cert_path = os.path.join(tmpdir, "server.pem")
        key_path = os.path.join(tmpdir, "server.key")

        with open(ca_path, "wb") as fh:
            fh.write(verify_ca_cert.public_bytes(serialization.Encoding.PEM))
        with open(cert_path, "wb") as fh:
            fh.write(leaf_cert.public_bytes(serialization.Encoding.PEM))
        with open(key_path, "wb") as fh:
            fh.write(
                leaf_key.private_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PrivateFormat.TraditionalOpenSSL,
                    encryption_algorithm=serialization.NoEncryption(),
                )
            )

        server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server_ctx.load_cert_chain(certfile=cert_path, keyfile=key_path)

        server = ThreadingHTTPServer(("127.0.0.1", 0), handler_class)
        server.socket = server_ctx.wrap_socket(server.socket, server_side=True)
        host, port = server.server_address
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"https://localhost:{port}", "localhost", port, ca_path
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
