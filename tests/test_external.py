"""An external project can supply data but cannot choose the implementation or verdict."""

import hashlib
import json

import pytest

from vah import external


APP = """import json, os, sys
case = json.load(sys.stdin)
assert sys.flags.isolated and sys.flags.no_site
assert "SECRET_TOKEN" not in os.environ
assert len(sys.argv) == 1
assert not os.path.exists("ran")
open("ran", "w").close()
print(json.dumps({"balance": case["paid"] - case["refund"]}))
"""


def pin(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, data):
    path.write_text(json.dumps(data))


@pytest.fixture
def enrollment(tmp_path, monkeypatch):
    app = tmp_path / "my application.py"
    project = tmp_path / "rulepin.json"
    registry = tmp_path / "trusted.json"
    app.write_text(APP)
    monkeypatch.setenv("SECRET_TOKEN", "sensitive")
    cases = [{"id": "partial", "input": {"paid": 500, "refund": 123}, "expected": {"balance": 377}},
             {"id": "full", "input": {"paid": 500, "refund": 500}, "expected": {"balance": 0}}]
    write(project, {"format": "rulepin.external/1", "adapter": "refunds", "rule": "refund-cents", "cases": cases})
    enroll(project, registry, app)
    return project, registry, tmp_path / "runs", app


def enroll(project, registry, app):
    write(registry, {"format": "rulepin.registry/1", "adapters": {
        "refunds": {"script": str(app), "sha256": pin(app), "project_sha256": pin(project)},
    }})


def test_verification_exact_replay_and_repair(enrollment):
    project, registry, runs, app = enrollment
    app.write_text(APP.replace('case["paid"] - case["refund"]', '0'))
    enroll(project, registry, app)
    report, path = external.verify(project, registry, runs)
    before = path.read_bytes()
    assert json.loads(before) == report
    assert path == runs / report["run_id"] / "run.json"
    assert report["counts"] == {"required": 2, "completed": 2, "mismatched_cases": 1}
    assert report["conformance"] == "FAIL" and report["exit_code"] == 1
    assert report["cases"][0]["difference"] == "/balance"
    assert report["cases"][1]["status"] == "PASS"
    repeated, new = external.replay(project, registry, runs, report["run_id"], "partial")
    assert repeated["reproduced"] and repeated["exit_code"] == 1
    assert repeated["replay_of"] == {"run_id": report["run_id"], "case_id": "partial"}
    assert repeated["cases"] == [report["cases"][0]] and path != new
    assert path.read_bytes() == before
    app.write_text(APP)
    with pytest.raises(ValueError, match="application differs"):
        external.verify(project, registry, runs)
    enroll(project, registry, app)
    with pytest.raises(ValueError, match="identity differs"):
        external.replay(project, registry, runs, report["run_id"], "partial")
    repaired, _ = external.verify(project, registry, runs)
    assert repaired["conformance"] == "PASS" and repaired["exit_code"] == 0
    assert not (app.parent / "ran").exists()


def test_undetected_variation_must_not_count_as_exact_reproduction(enrollment, monkeypatch):
    project, registry, runs, _ = enrollment
    report, _ = external.verify(project, registry, runs)
    monkeypatch.setattr(external, "_invoke", lambda *args: {"balance": 12345})
    changed, _ = external.replay(project, registry, runs, report["run_id"], "partial")
    assert changed["exit_code"] == 2 and not changed["reproduced"]


@pytest.mark.parametrize("a,b,pointer", [
    ({"a/b": [True]}, {"a/b": [1]}, "/a~1b/0"),
    ({"c~d": 1}, {"c~d": 1.0}, "/c~0d"),
    ({"required": None}, {}, "/required"),
    ({"a": []}, {"a": [False]}, "/a/0"),
    ({"b": [1, {}], "a": False}, {"a": False, "b": [1, {}]}, None),
])
def test_strict_json_difference(a, b, pointer):
    assert external._difference(a, b) == pointer


@pytest.mark.parametrize("mutation", [
    {"format": "other"}, {"adapter": "../app"}, {"rule": "bad id"}, {"script": "bad.py"}, {"args": []},
    {"cases": []}, {"cases": [{"id": "ok", "input": {}, "expected": []}]},
    {"cases": [{"id": "ok", "input": {}, "expected": {}, "command": "bad"}]},
    {"cases": [{"id": "ok", "input": {}, "expected": {}}] * 2},
    {"cases": [{"id": "ok", "input": {"n": float("inf")}, "expected": {}}]},
    {"cases": [{"id": "ok", "input": {"n": "x" * 65536}, "expected": {}}]},
])
def test_malformed_project_never_executes(enrollment, mutation, monkeypatch):
    project, registry, runs, app = enrollment
    write(project, {**external.load_project(project), **mutation})
    enroll(project, registry, app)
    monkeypatch.setattr(external, "_invoke", lambda *args: pytest.fail("invalid project executed"))
    with pytest.raises(ValueError):
        external.verify(project, registry, runs)
    assert not runs.exists()


def test_inspection_checks_both_pins_without_executing(enrollment, monkeypatch):
    project, registry, runs, app = enrollment
    monkeypatch.setattr(external, "_invoke", lambda *args: pytest.fail("unexpected application execution"))
    assert external.inspect_project(project, registry) == external.load_project(project)
    manifest = external.load_project(project)
    manifest["cases"][0]["expected"]["balance"] = 999
    write(project, manifest)
    with pytest.raises(ValueError, match="project differs"):
        external.verify(project, registry, runs)
    enroll(project, registry, app)
    app.write_text("print('{}')")
    with pytest.raises(ValueError, match="application differs"):
        external.inspect_project(project, registry)
    assert not runs.exists()


@pytest.mark.parametrize("change", [
    {"script": "app.py"}, {"script": "/tmp/app.txt"}, {"args": []}, {"sha256": None},
    {"project_sha256": "short"}, {"sha256": "1" * 64},
])
def test_registry_rejects_bad_script_or_pin(enrollment, change):
    project, registry, runs, _ = enrollment
    obj = json.loads(registry.read_bytes())
    obj["adapters"]["refunds"].update(change)
    write(registry, obj)
    with pytest.raises(ValueError):
        external.verify(project, registry, runs)
    assert not runs.exists()


@pytest.mark.parametrize("code,reason", [
    ("print('[]')", "JSON object"),
    ("print('{} {}')", "invalid JSON"),
    ("""print('{"a":1,"a":2}')""", "invalid JSON"),
    ("""print('{"a":1e999}')""", "finite"),
    ("""print('{"a":NaN}')""", "invalid JSON"),
    ("print('A' * 100000)", "64 KiB"),
    ("raise RuntimeError('sensitive')", "unsuccessfully"),
    ("import socket; socket.socket()", "unsuccessfully"),
    ("import time; time.sleep(3)", "timed out"),
])
def test_execution_errors_are_sanitized(enrollment, monkeypatch, code, reason):
    project, registry, runs, app = enrollment
    if "sleep" in code:
        monkeypatch.setattr(external, "CASE_SECONDS", 0.2)
    app.write_text(code)
    enroll(project, registry, app)
    with pytest.raises(ValueError, match=reason) as exc:
        external.verify(project, registry, runs)
    assert "sensitive" not in str(exc.value) and not runs.exists()


def test_redaction_omits_cases_and_prevents_replay(enrollment):
    project, registry, runs, _ = enrollment
    report, path = external.verify(project, registry, runs, redact=True)
    assert report["redaction"]["replayable"] is False and report["cases"] == []
    assert not any(key in path.read_text() for key in ("partial", "balance", "paid", "project_sha256"))
    with pytest.raises(ValueError, match="redacted"):
        external.replay(project, registry, runs, report["run_id"], "partial")


def test_corrupt_and_rehashed_evidence_rejected_before_launch(enrollment, monkeypatch):
    project, registry, runs, _ = enrollment
    report, path = external.verify(project, registry, runs)
    monkeypatch.setattr(external, "_invoke", lambda *args: pytest.fail("bad case executed"))
    report["cases"][0]["input"]["paid"] = 9876
    write(path, report)
    with pytest.raises(ValueError, match="integrity"):
        external.replay(project, registry, runs, report["run_id"], "partial")
    receipt = path.with_name("manifest.json")
    manifest = json.loads(receipt.read_bytes())
    manifest["artifacts"]["run.json"] = pin(path)
    write(receipt, manifest)
    with pytest.raises(ValueError, match="reviewed"):
        external.replay(project, registry, runs, report["run_id"], "partial")
    with pytest.raises(ValueError, match="ID"):
        external.replay(project, registry, runs, "../saved", "partial")
