"""Isolated HTTP circulation fixture and its three deliberately faulty variants."""

import json
from contextlib import contextmanager
from http.server import HTTPServer
from threading import Thread
from uuid import uuid4

from .fixture import VARIANTS, WorkflowHandler
from .target import TargetError, _LocalTarget

STATES = ("AVAILABLE", "HELD", "CHECKED_OUT")
OPERATIONS = ("reserve", "checkout", "return")


class LibraryFixture(HTTPServer):
    def __init__(self, variant):
        self.namespace = uuid4().hex
        self.variant = variant
        self.state = None
        super().__init__(("127.0.0.1", 0), LibraryHandler)

    def perform(self, op):
        if op == "reserve" and self.state == "AVAILABLE" and self.variant != "M1":
            self.state = "HELD"
        if op == "checkout" and (self.state == "HELD" or (self.variant == "M2" and self.state == "AVAILABLE")):
            self.state = "CHECKED_OUT"
        if op == "return" and self.state == "CHECKED_OUT" and self.variant != "M3":
            self.state = "AVAILABLE"


class LibraryHandler(WorkflowHandler):
    server: LibraryFixture

    def do_POST(self):
        prefix = f"/runs/{self.server.namespace}/"
        op = self.path.removeprefix(prefix)
        if not self.path.startswith(prefix) or op not in (*OPERATIONS, "reset"):
            return self._reply(404, {"error": "unknown route"})
        if self.headers.get_content_type() != "application/json":
            return self._reply(415, {"error": "JSON required"})
        try:
            length = int(self.headers.get("Content-Length", ""))
            if not 0 < length <= 256:
                raise ValueError
            payload = json.loads(self.rfile.read(length).decode())
        except (ValueError, RecursionError):
            return self._reply(400, {"error": "invalid request"})
        if op == "reset":
            if not isinstance(payload, dict) or set(payload) != {"state"} or payload["state"] not in STATES:
                return self._reply(400, {"error": "invalid reset"})
            self.server.state = payload["state"]
        elif payload != {}:
            return self._reply(400, {"error": "expected empty input"})
        elif self.server.state is None:
            return self._reply(409, {"error": "reset required"})
        else:
            self.server.perform(op)
        self._reply(200, {"state": self.server.state})


class LibraryTarget(_LocalTarget):
    def reset(self, state):
        if state not in STATES or self._post("reset", {"state": state}) != {"state": state}:
            raise TargetError("library reset failed")

    def execute(self, operation, payload):
        if operation not in OPERATIONS or payload != {}:
            raise TargetError("operation or input outside the library profile")
        return self._post(operation, payload)


@contextmanager
def library_target(variant, *, profile, timeout_ms, max_response_bytes):
    if profile != "local-library" or variant not in VARIANTS:
        raise TargetError("invalid library fixture profile or variant")
    if (type(timeout_ms) is not int or type(max_response_bytes) is not int
            or not 1 <= timeout_ms <= 10_000 or not 1 <= max_response_bytes <= 65536):
        raise TargetError("invalid library fixture limits")
    with LibraryFixture(variant) as fixture:
        server = Thread(target=fixture.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        target = LibraryTarget(fixture, timeout_ms, max_response_bytes)
        try:
            server.start()
        except RuntimeError as exc:
            raise TargetError("could not start the library fixture worker") from exc
        try:
            yield target
        finally:
            target.closed = True
            fixture.shutdown()
            server.join()


def compare_loan(contract, target, case, expected, transitions, result):
    before = case["initial_state"]["state"]
    result["pending"] = {"phase": "reset"}
    target.reset(before)
    for number, (step, wanted) in enumerate(zip(case["steps"], expected, strict=True), start=1):
        op = step["operation"]
        result["pending"] = {"phase": "execute", "operation": op, "step": number}
        actual = target.execute(op, step["input"])
        try:
            contract.validate_observation(actual)
        except ValueError as error:
            raise TargetError("invalid library target observation") from error
        rule = transitions[op]
        legal = rule["transitions"][before]
        laws = [rule["law"]] if actual["state"] != legal else []
        diff = None
        if actual != wanted or laws:
            diff = {"field": "state", "law_ids": laws, "expected": wanted["state"] if actual != wanted else legal,
                    "actual": actual["state"]}
        result["observations"].append({"step": number, "operation": op, "before": before,
                                       "expected": wanted, "actual": actual, "diff": diff})
        before = actual["state"]
    del result["pending"]
    result["status"] = "FAIL" if any(row["diff"] for row in result["observations"]) else "PASS"
