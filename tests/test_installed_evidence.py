"""Exercise the installed command, evidence files and exit contract."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sysconfig

import pytest

from vah.contracts import load_contract


@pytest.fixture
def invoke(tmp_path):
    executable = Path(sysconfig.get_path("scripts")) / "vah"

    def cli(*args, fault=None):
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        if fault:
            # Faults exist only in the test subprocess. It still enters the
            # installed console script and writes through the real sinks.
            injection = tmp_path / "injection"
            injection.mkdir(exist_ok=True)
            (injection / "sitecustomize.py").write_text(fault)
            env["PYTHONPATH"] = str(injection)
        return subprocess.run([executable, *args], cwd=tmp_path, env=env,
                              capture_output=True, text=True, timeout=20)

    return cli


def contract_file(tmp_path, **options):
    manifest = load_contract().manifest
    if options.pop("require_proof", False):
        manifest["reference_model"]["proof_policy"] = "verdict_required"
    manifest["limits"].update(options)
    path = tmp_path / "contract.json"
    path.write_text(json.dumps(manifest))
    return path


def read_receipt(root, filename):
    folder, = root.iterdir()
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["run_id"] == folder.name
    path = folder / filename
    assert manifest["artifacts"][filename] == hashlib.sha256(path.read_bytes()).hexdigest()
    return folder, json.loads(path.read_text())


def test_installed_runner_exit_precedence(invoke, tmp_path):
    required = contract_file(tmp_path, require_proof=True)
    for variant, expected in [("correct", 0), ("M2", 1), ("proof", 3), ("limit", 2)]:
        root = tmp_path / variant
        args = []
        if variant == "proof":
            args = ["--contract", required, "--variant", "M2"]
        elif variant == "limit":
            required = contract_file(tmp_path, require_proof=True, max_response_bytes=1)
            args = ["--contract", required, "--variant", "M2"]
        else:
            args = ["--variant", variant]
        result = invoke("run", "--runs-dir", root, *args)
        assert result.returncode == expected, result
        _, report = read_receipt(root, "run.json")
        assert report["exit_code"] == expected
        assert report["conformance"] == {0: "PASS", 1: "FAIL", 2: "INCONCLUSIVE", 3: "FAIL"}[expected]
        assert report["integration"] == ("ERROR" if expected == 2 else "COMPLETE")
        assert report["proof"]["status"] == "NOT_CONFIGURED"
        if expected == 2:
            assert report["counts"]["completed"] == 0
            assert "response exceeds" in result.stderr


def test_installed_cli_rejects_invalid_configuration_empty_suite_and_corrupt_replay(invoke, tmp_path):
    path = tmp_path / "bad.json"
    path.write_text('{"schema_version":"invalid"}')
    root = tmp_path / "runs"
    invalid = invoke("run", "--contract", path, "--runs-dir", root)
    assert invalid.returncode == 2 and "INCONCLUSIVE" in invalid.stderr
    empty = invoke("matrix", "--count", "0", "--engine", "python", "--runs-dir", root)
    assert empty.returncode == 2 and "budget" in empty.stderr
    assert not root.exists()

    assert invoke("run", "--variant", "M2", "--runs-dir", root).returncode == 1
    folder, _ = read_receipt(root, "run.json")
    report = folder / "run.json"
    report.write_bytes(report.read_bytes() + b" ")
    failed = invoke("replay", "--run", folder.name, "--case", "cancel-completed", "--runs-dir", root)
    assert failed.returncode == 2 and "integrity" in failed.stderr
    assert list(root.iterdir()) == [folder]


def test_installed_cli_rejects_disagreeing_oracle_and_unavailable_proof(invoke, tmp_path):
    oracle_root = tmp_path / "oracle"
    wrong = invoke("run", "--runs-dir", oracle_root, fault="""
from vah.runner import PythonOracle
PythonOracle.step = lambda *args: {"state": "RUNNING"}
""")
    assert wrong.returncode == 2 and "oracle disagreement" in wrong.stderr
    _, report = read_receipt(oracle_root, "run.json")
    assert report["conformance"] == "INCONCLUSIVE" and report["integration"] == "NOT_RUN"

    matrix_root = tmp_path / "proof"
    unavailable = invoke("matrix", "--count", "1", "--engine", "lean", "--runs-dir", matrix_root)
    assert unavailable.returncode == 2 and "proof UNAVAILABLE" in unavailable.stdout
    _, card = read_receipt(matrix_root, "scorecard.json")
    assert card["engines"]["lean"]["integration"] == "NOT_RUN"
    assert not card["selected_passed"]


@pytest.mark.parametrize(("verdict", "expected"), [("FAIL", "FAIL"), ("VERIFIED", "PROFILE_MISMATCH")])
def test_installed_matrix_keeps_incomplete_proof_and_omits_diagnostics(invoke, tmp_path, verdict, expected):
    root = tmp_path / "failed-proof"
    failed = invoke("matrix", "--count", "1", "--engine", "lean", "--redact-field", "state",
                    "--runs-dir", root, fault=f"""
from dataclasses import replace
from vah import workflow_matrix
from vah.engine_registry import METHODS
profile = workflow_matrix.get_profile("cancellation")
def reject(*args):
    return {{
        "status": {verdict!r}, "method": METHODS["lean"], "versions": {{"lean": "test"}},
        "source_hashes": {{"Model.lean": "test"}}, "error": "COMPLETED CANARY-UNTRUSTED",
    }}, None
workflow_matrix.get_profile = lambda workflow: replace(profile, prepare=reject)
""")
    assert failed.returncode == 2 and f"proof {expected}" in failed.stdout
    folder, card = read_receipt(root, "scorecard.json")
    assert card["engines"]["lean"]["integration"] == "NOT_RUN"
    assert not card["selected_passed"]
    assert_omitted(folder, failed)


def test_installed_cli_timeout_stays_inconclusive(invoke, tmp_path):
    root = tmp_path / "timeout"
    contract = contract_file(tmp_path, require_proof=True, timeout_ms=100)
    result = invoke("run", "--contract", contract, "--runs-dir", root, fault="""
from time import sleep
from vah.fixture import WorkflowHandler
reply = WorkflowHandler._reply
def delayed(self, *args):
    if self.path.endswith("/cancel"):
        sleep(0.3)
    return reply(self, *args)
WorkflowHandler._reply = delayed
""")
    assert result.returncode == 2 and "request timed out" in result.stderr
    _, report = read_receipt(root, "run.json")
    assert report["conformance"] == "INCONCLUSIVE" and report["integration"] == "ERROR"
    assert report["cases"][0]["pending"]["phase"] == "execute"


def assert_omitted(folder, result):
    output = result.stdout.encode() + result.stderr.encode()
    for file in folder.iterdir():
        assert file.is_file() and not file.name.endswith(".pending")
        assert file.stat().st_mode & 0o077 == 0
        output += file.read_bytes()
    for value in (b"QUEUED", b"RUNNING", b"COMPLETED", b"CANCELED", b"CANCELLED", b"AVAILABLE", b"CHECKED_OUT",
                  b"HELD", b"cancel-completed", b"CANARY-UNTRUSTED"):
        assert value not in output, value


@pytest.mark.parametrize("variant,code", [("correct", 0), ("M2", 1), ("invalid-response", 2)])
def test_installed_redacted_run_omits_state_and_rejects_replay(invoke, tmp_path, variant, code):
    root = tmp_path / "private"
    fault = None
    if variant == "invalid-response":
        variant = "correct"
        fault = """
from vah.fixture import WorkflowHandler
reply = WorkflowHandler._reply
def include_unexpected_value(self, status, body):
    if self.path.endswith("/cancel"):
        body = dict(body, unknown="CANARY-UNTRUSTED")
    return reply(self, status, body)
WorkflowHandler._reply = include_unexpected_value
"""
    result = invoke("run", "--variant", variant, "--redact-field", "state", "--runs-dir", root, fault=fault)
    assert result.returncode == code, result
    folder, report = read_receipt(root, "run.json")
    assert report["redaction"] == {"fields": ["state"], "replayable": False}
    assert report["exit_code"] == code and "cases" not in report
    assert_omitted(folder, result)
    replay = invoke("replay", "--run", folder.name, "--case", "cancel-completed", "--runs-dir", root)
    assert replay.returncode == 2 and "redacted evidence omits replay inputs" in replay.stderr
    assert list(root.iterdir()) == [folder]


@pytest.mark.parametrize("workflow", ["cancellation", "library-loan"])
def test_installed_redacted_matrix_omits_all_payload_and_proof_artifacts(invoke, tmp_path, workflow):
    root = tmp_path / "matrix"
    result = invoke("matrix", "--workflow", workflow, "--count", "2", "--engine", "python",
                    "--redact-field", "state", "--runs-dir", root)
    assert result.returncode == 0, result
    folder, card = read_receipt(root, "scorecard.json")
    assert card["redaction"]["replayable"] is False and card["selected_passed"]
    assert card["engines"]["python"]["target"]["M2"]["conformance"] == "FAIL"
    assert card["engines"]["python"]["replays"]["M2"] == {"reproduced": True}
    assert {p.name for p in folder.iterdir()} == {"manifest.json", "scorecard.json"}
    assert_omitted(folder, result)
    replay = invoke("matrix-replay", "--run", folder.name, "--case", "cancel-completed", "--engine", "python",
                    "--variant", "M2", "--runs-dir", root)
    assert replay.returncode == 2 and "redacted evidence omits replay inputs" in replay.stderr


def test_installed_replay_can_redact_its_new_report(invoke, tmp_path):
    root = tmp_path / "replay"
    original = invoke("run", "--variant", "M2", "--runs-dir", root)
    assert original.returncode == 1
    source, report = read_receipt(root, "run.json")
    replay = invoke("replay", "--run", source.name, "--case", "cancel-completed",
                    "--redact-field", "state", "--runs-dir", root)
    assert replay.returncode == 1 and "target FAIL" in replay.stdout
    summary, = set(root.iterdir()) - {source}
    redacted = json.loads((summary / "run.json").read_text())
    assert redacted["replay_of"] == {"run_id": source.name}
    assert_omitted(summary, replay)
    assert json.loads((source / "run.json").read_text()) == report


@pytest.mark.parametrize(("workflow", "case"), [("cancellation", "cancel-completed"),
                                                 ("library-loan", "checkout-then-reserve")])
def test_installed_cli_replays_new_v2_runs(invoke, tmp_path, workflow, case):
    root = tmp_path / "runs"
    original = invoke("matrix", "--runs-dir", root, "--workflow", workflow, "--engine", "python", "--count", "3")
    assert original.returncode == 0, original
    folder, card = read_receipt(root, "scorecard.json")
    assert card["format"] == "vah.scorecard/2" and card["workflow"] == workflow
    result = invoke("matrix-replay", "--run", folder.name, "--case", case, "--engine", "python",
                    "--variant", "M2", "--runs-dir", root)
    assert result.returncode == 0 and "Observed target conformance: FAIL" in result.stdout
