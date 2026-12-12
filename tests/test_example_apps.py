"""Exercise each independent app over its public stdin/stdout boundary."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import runpy
import subprocess
import sys
from threading import Barrier

import pytest


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def cases(name):
    manifest = json.loads((EXAMPLES / name / "rulepin.json").read_bytes())
    return {case["id"]: case for case in manifest["cases"]}


def execute(script, data, cwd):
    return subprocess.run([sys.executable, "-I", script], input=json.dumps(data), cwd=cwd,
                          capture_output=True, text=True, timeout=10)


@pytest.mark.parametrize("name,count,steps", [("refunds", 11, 25), ("reservations", 5, 16)])
def test_standalone_examples(name, count, steps, tmp_path):
    reviewed = cases(name)
    assert len(reviewed) == count
    assert sum(len(row["expected"]["steps"]) for row in reviewed.values()) == steps
    for case in reviewed.values():
        result = execute(EXAMPLES / name / "app.py", case["input"], tmp_path)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == case["expected"], case["id"]


@pytest.mark.parametrize("name,data", [
    ("refunds", {"paid": -1, "requests": []}),
    ("refunds", {"paid": True, "requests": []}),
    ("refunds", {"paid": 100, "requests": [{"id": 0, "cents": 2}]}),
    ("refunds", {"paid": 100, "requests": [{"id": 1, "cents": 10.5}]}),
    ("reservations", {"actions": [{"op": "reserve", "seat": "C", "user": "Ana"}]}),
    ("reservations", {"actions": [{"op": "release", "seat": "A", "user": ""}]}),
])
def test_bad_inputs_produce_no_partial_result(name, data, tmp_path):
    result = execute(EXAMPLES / name / "app.py", data, tmp_path)
    assert result.returncode == 2 and not result.stdout
    assert "Invalid" in result.stderr and "Traceback" not in result.stderr


@pytest.mark.parametrize("name,case_id,original,changed,wrong_result", [
    ("refunds", "over-refund", "elif cents > remaining:", "elif cents > paid:",
     {"status": "REFUNDED", "remaining": -100}),
    ("reservations", "wrong-owner", "elif owner != user:", "elif owner is None:",
     {"status": "RELEASED", "seats": {"A": None, "B": None}}),
])
def test_documented_regression_changes_only_step_two(name, case_id, original, changed, wrong_result, tmp_path):
    case = cases(name)[case_id]
    source = (EXAMPLES / name / "app.py").read_text()
    assert source.count(original) == 1
    broken = tmp_path / "app.py"
    broken.write_text(source.replace(original, changed))
    result = execute(broken, case["input"], tmp_path)
    assert result.returncode == 0, result.stderr
    first, second = json.loads(result.stdout)["steps"]
    assert first == case["expected"]["steps"][0]
    assert second == wrong_result and second != case["expected"]["steps"][1]


def race(requests):
    # These threads share a single payment. Each process invocation in the
    # ordinary case pack starts with an entirely new payment.
    refund = runpy.run_path(str(EXAMPLES / "refunds" / "app.py"))["ledger"](100)
    barrier = Barrier(2, timeout=5)

    def submit(request):
        barrier.wait()
        return refund(request)

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(submit, requests))


def test_competing_threads_match_a_reviewed_serial_order():
    reviewed = cases("refunds")
    left, right = reviewed["competing-first"], reviewed["competing-second"]
    requests = left["input"]["requests"]
    assert right["input"]["requests"] == requests[::-1]
    # The pool preserves submission order even if the second request wins.
    assert race(requests) in [left["expected"]["steps"], right["expected"]["steps"][::-1]]


def test_simultaneous_retries_consume_one_refund():
    results = race([{"id": 1, "cents": 30}] * 2)
    assert sorted(step["status"] for step in results) == ["DUPLICATE", "REFUNDED"]
    assert [step["remaining"] for step in results] == [70, 70]
