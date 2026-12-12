"""Local web server for PULSE: `pulse web [--results DIR] [--port N]`.

Standard library only. It serves the static page and a read-only JSON API:

    GET /api/runs                       recordings with their metadata
    GET /api/matrix                     totals of the grading files
    GET /api/runs/<run_id>              full view of one recording
    GET /api/compare?a=<run_id>&b=<id>  exploratory A/B comparison

Bound to 127.0.0.1 by default: recordings describe processes on this host.
"""

from __future__ import annotations

import json
import mimetypes
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from pulse.core import RecordingError
from pulse.web.api import Library, NotFound, compare_view, run_view

STATIC = Path(__file__).resolve().parent / "static"
STATIC_FILES = {"/": "index.html", "/index.html": "index.html",
                "/app.js": "app.js", "/style.css": "style.css"}


class Handler(BaseHTTPRequestHandler):
    library: Library  # set on the subclass made by make_server
    quiet = False
    server_version = "pulse-web"

    def do_GET(self):  # noqa: N802 (http.server naming)
        url = urlparse(self.path)
        try:
            if url.path in STATIC_FILES:
                return self._static(STATIC_FILES[url.path])
            if url.path == "/api/runs":
                return self._json(self.library.runs())
            if url.path == "/api/matrix":
                return self._json(self.library.matrix())
            if url.path.startswith("/api/runs/"):
                run_id = unquote(url.path[len("/api/runs/"):])
                return self._json(run_view(self.library.recording(run_id)))
            if url.path == "/api/compare":
                query = parse_qs(url.query)
                a, b = query.get("a", [""])[0], query.get("b", [""])[0]
                return self._json(compare_view(self.library.recording(a),
                                               self.library.recording(b)))
            return self._error(HTTPStatus.NOT_FOUND, "not found")
        except NotFound as error:
            return self._error(HTTPStatus.NOT_FOUND, f"no recording {error}")
        except RecordingError as error:
            # Invalid data is reported, never half-drawn.
            return self._error(HTTPStatus.UNPROCESSABLE_ENTITY, str(error))

    def _static(self, name: str):
        body = (STATIC / name).read_bytes()
        kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
        self._send(HTTPStatus.OK, body, f"{kind}; charset=utf-8")

    def _json(self, data):
        self._send(HTTPStatus.OK, json.dumps(data).encode(), "application/json")

    def _error(self, status: HTTPStatus, message: str):
        self._send(status, json.dumps({"error": message}).encode(), "application/json")

    def _send(self, status, body: bytes, kind: str):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self'; script-src 'self'")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):  # quieter than the default
        if not self.quiet and not self.path.startswith("/api/runs/"):
            sys.stderr.write(f"{self.address_string()} {fmt % args}\n")


def make_server(results: str | Path, host: str = "127.0.0.1", port: int = 8000, *,
                session_run: Path | None = None, quiet: bool = False):
    handler = type("PulseHandler", (Handler,),
                   {"library": Library(results, session_run), "quiet": quiet})
    return ThreadingHTTPServer((host, port), handler)


def serve(results: str | Path, host: str, port: int) -> int:
    server = make_server(results, host, port)
    print(f"PULSE web: http://{host}:{server.server_address[1]}/  (results: {results})")
    print("Ctrl-C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
