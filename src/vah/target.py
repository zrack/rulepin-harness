"""HTTP adapter for the local-demo profile's enrolled cancellation fixture."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
from threading import Thread

from .contracts import canonical_state
from .fixture import STATES, VARIANTS, WorkflowFixture


class TargetError(Exception):
    """Target setup, scope, transport or protocol failure."""


def _invalid_json_number(value: str):
    raise ValueError("Non-finite JSON number")


class _LocalTarget:
    def __init__(self, fixture: WorkflowFixture, timeout_ms: int, max_response_bytes: int):
        self._port = fixture.server_port
        self._prefix = f"/runs/{fixture.namespace}"
        self._timeout = timeout_ms / 1000
        self._response_limit = max_response_bytes
        self.closed = False

    def _post(self, route: str, payload: dict) -> object:
        if self.closed:
            raise TargetError("Fixture has been closed")
        # A direct connection to the fixture we started has no proxy or redirect machinery.
        connection = HTTPConnection("127.0.0.1", self._port, timeout=self._timeout)
        try:
            connection.request(
                "POST", f"{self._prefix}/{route}", json.dumps(payload).encode("utf-8"),
                {"Content-Type": "application/json"},
            )
            response = connection.getresponse()
            if response.status != 200:
                raise TargetError(f"Fixture returned HTTP {response.status}")
            if response.headers.get_content_type() != "application/json":
                raise TargetError("Fixture response has an unexpected content type")
            length = response.headers.get("Content-Length", "")
            if not length.isascii() or not length.isdecimal() or len(length) > 8:
                raise TargetError("Fixture response has an invalid content length")
            if int(length) > self._response_limit:
                raise TargetError("Fixture response exceeds the configured limit")
            raw = response.read(self._response_limit + 1)
            if len(raw) != int(length):
                raise TargetError("Incomplete fixture response")
            return json.loads(raw.decode("utf-8"), parse_constant=_invalid_json_number)
        except TimeoutError:
            raise TargetError("Fixture request timed out") from None
        except (OSError, HTTPException):
            raise TargetError("Fixture transport failed") from None
        except (ValueError, RecursionError):
            raise TargetError("Fixture returned invalid JSON") from None
        finally:
            connection.close()

    def reset(self, state: str) -> None:
        expected = canonical_state(state)
        if expected not in STATES:
            raise TargetError("Unsupported initial fixture state")
        response = self._post("reset", {"state": state})
        if response not in ({"state": expected}, {"state": state}):
            raise TargetError("Fixture did not confirm the requested reset")

    def execute(self, operation: str, payload: dict) -> object:
        if operation != "cancel" or payload != {}:
            raise TargetError("Operation or input is outside the enrolled profile")
        return self._post("cancel", {})


@contextmanager
def local_target(
    variant: str = "correct", *, timeout_ms: int = 1000, max_response_bytes: int = 4096,
    profile: str = "local-demo",
) -> Iterator[_LocalTarget]:
    if profile != "local-demo" or variant not in VARIANTS:
        raise TargetError("Unknown fixture profile or variant")
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 10_000:
        raise TargetError("Fixture timeout must be between 1 and 10000 milliseconds")
    if type(max_response_bytes) is not int or not 1 <= max_response_bytes <= 65_536:
        raise TargetError("Fixture response limit must be between 1 and 65536 bytes")
    try:
        fixture = WorkflowFixture(variant)
    except OSError:
        raise TargetError("Could not start the enrolled loopback fixture") from None
    with fixture:
        thread = Thread(target=fixture.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        target = _LocalTarget(fixture, timeout_ms, max_response_bytes)
        try:
            thread.start()
        except RuntimeError:
            raise TargetError("Could not start the fixture worker") from None
        try:
            yield target
        finally:
            target.closed = True
            fixture.shutdown()
            thread.join()
