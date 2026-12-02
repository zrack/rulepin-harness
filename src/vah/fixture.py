"""Resettable synthetic workflow service for VAH's bundled demo."""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from uuid import uuid4

from .contracts import canonical_state


VARIANTS = ("correct", "M1", "M2", "M3")
STATES = ("QUEUED", "RUNNING", "CANCELED", "COMPLETED")


class WorkflowFixture(HTTPServer):
    """One serial HTTP server owns one job and one run-specific route prefix."""

    def __init__(self, variant: str):
        if variant not in VARIANTS:
            raise ValueError("Unknown synthetic fixture variant")
        self.variant = variant
        self.namespace = uuid4().hex
        self.job_state: str | None = None
        self.cancel_count = 0
        super().__init__(("127.0.0.1", 0), WorkflowHandler)

    def reset_job(self, state: str) -> None:
        self.job_state = canonical_state(state)
        self.cancel_count = 0

    def cancel_job(self) -> None:
        if self.job_state in ("QUEUED", "RUNNING"):
            if self.variant != "M1":
                self.job_state = "CANCELED"
        elif self.job_state == "COMPLETED" and self.variant == "M2":
            self.job_state = "CANCELED"
        elif self.job_state == "CANCELED" and self.variant == "M3" and self.cancel_count:
            self.job_state = "RUNNING"
        self.cancel_count += 1


class WorkflowHandler(BaseHTTPRequestHandler):
    server: WorkflowFixture
    timeout = 1.0

    def log_message(self, *args) -> None:
        # Requests are synthetic. Keep wire content out of the CLI and evidence logs.
        pass

    def _reply(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        base = f"/runs/{self.server.namespace}"
        if self.path not in (f"{base}/reset", f"{base}/cancel"):
            self._reply(404, {"error": "unknown route"})
            return
        if self.headers.get_content_type() != "application/json":
            self._reply(415, {"error": "JSON required"})
            return
        try:
            size = int(self.headers.get("Content-Length", ""))
            if not 0 < size <= 256:
                raise ValueError
            payload = json.loads(self.rfile.read(size).decode("utf-8"))
        except (ValueError, RecursionError):
            self._reply(400, {"error": "invalid request"})
            return

        if self.path == f"{base}/reset":
            if (not isinstance(payload, dict) or set(payload) != {"state"}
                    or canonical_state(payload["state"]) not in STATES):
                self._reply(400, {"error": "invalid initial state"})
                return
            self.server.reset_job(payload["state"])
        elif payload != {}:
            self._reply(400, {"error": "cancel takes an empty object"})
            return
        elif self.server.job_state is None:
            self._reply(409, {"error": "fixture needs a reset"})
            return
        else:
            self.server.cancel_job()
        self._reply(200, {"state": self.server.job_state})
