import socket
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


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


def get_closed_local_port():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port
