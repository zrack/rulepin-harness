"""The installed CLI must disclose which behavior it checks before accepting a result."""

import json
import os
import shutil
import subprocess
import sysconfig
from importlib.metadata import version
from pathlib import Path

import pytest

from vah import doctor
from vah.contracts import load_contract
from vah.loan_contract import load_library

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = Path("src/vah/data/workflow_cancel/examples.json")


def invoke(cwd, *args, command="rulepin", source=False):
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    if source:
        env["PYTHONPATH"] = str(cwd / "src")
    executable = Path(sysconfig.get_path("scripts")) / command
    return subprocess.run([executable, *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=20)


@pytest.fixture
def checkout(tmp_path):
    for name in ("src/vah", "contracts", "examples"):
        shutil.copytree(ROOT / name, tmp_path / name, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(ROOT / "pyproject.toml", tmp_path / "pyproject.toml")
    return tmp_path


@pytest.mark.parametrize("command,workflow", [("rulepin", "cancellation"), ("vah", "library-loan")])
def test_alias_reports_active_version_and_workflow(command, workflow):
    release = version("verified-application-harness")
    assert invoke(ROOT, "--version", command=command).stdout.strip() == f"{command} {release}"
    assert "RulePin Harness" in invoke(ROOT, "--help", command=command).stdout
    result = invoke(ROOT, "doctor", "--workflow", workflow, command=command)
    assert result.returncode == 0, result
    contract = load_contract() if workflow == "cancellation" else load_library()
    assert contract.digest in result.stdout and contract.manifest["id"] in result.stdout
    assert f"RulePin Harness {release}" in result.stdout and "Loaded files:" in result.stdout
    assert "127.0.0.1" in result.stdout and "No cases or proofs ran" in result.stdout
    assert "verify and replay --project rulepin.json" in result.stdout and "compare-refunds" in result.stdout
    assert "Preflight passed" in result.stdout and "lean: missing" in result.stdout


def test_changed_expected_answer_blocks_stale_cli_before_success(checkout):
    original = invoke(checkout, "validate")
    assert original.returncode == 0, original
    path = checkout / EXAMPLES
    cases = json.loads(path.read_text())
    completed = next(case for case in cases if case["scenario_id"] == "cancel-completed")
    completed["expected_observations"][0]["state"] = "CANCELED"
    path.write_text(json.dumps(cases))
    saved = ("--run", "missing", "--case", "cancel-completed")
    for args in (("doctor",), ("validate",), ("run",), ("matrix", "--engine", "python"),
                 ("replay", *saved), ("matrix-replay", "--engine", "python", "--variant", "correct", *saved)):
        result = invoke(path.parent, *args)
        assert result.returncode == 2 and "stale installation" in result.stderr, result
        assert str(EXAMPLES) in result.stderr and "pip install -e ." in result.stderr
        assert "PASS" not in result.stdout and "Traceback" not in result.stderr
    assert not (path.parent / "runs").exists()
    # Explicitly opt into this trusted test source. The edited expected answer
    # is now visible, and the independent Python model rejects it.
    source = invoke(checkout, "run", source=True)
    assert source.returncode == 2 and "oracle disagreement" in source.stderr, source
    assert "stale installation" not in source.stderr


@pytest.mark.parametrize("name", ["src/vah/fixture.py", "contracts/library-loan/lean/Laws.lean",
                                   "examples/refunds/rulepin.json", "contracts/refunds/lean/Laws.lean"])
def test_changed_source_is_compared_without_executing_it(checkout, name):
    (checkout / name).write_text('raise RuntimeError("unexpected import")')
    result = invoke(checkout, "doctor")
    assert result.returncode == 2 and name in result.stderr, result
    assert "unexpected import" not in result.stderr


def test_library_manifest_points_to_supported_matrix_command(tmp_path):
    path = ROOT / "src/vah/data/library_loan/contract.json"
    for args in (("validate",), ("run",), ("doctor", "--workflow", "library-loan")):
        result = invoke(tmp_path, *args, "--contract", path)
        assert result.returncode == 2 and "workflow.cancel" in result.stderr
        assert "rulepin matrix --workflow library-loan --engine python" in result.stderr


def test_required_tool_availability_checks_do_not_execute_tools(tmp_path):
    binary = tmp_path / "lean"
    binary.write_text("#!/bin/sh\ntouch executed\n")
    binary.chmod(0o700)
    profile = tmp_path / "tools.json"
    profile.write_text(json.dumps({"lean": str(binary)}))
    args = ("doctor", "--engine", "lean", "--tools", profile)
    available = invoke(tmp_path, *args)
    assert available.returncode == 0 and "lean: paths available" in available.stdout, available
    assert not (tmp_path / "executed").exists()
    missing = invoke(tmp_path, *args, "--engine", "bend")
    assert missing.returncode == 2 and "unavailable engines: bend" in missing.stderr
    assert "Preflight passed" not in missing.stdout


def test_blocked_loopback_is_actionable(monkeypatch):
    def blocked(address):
        raise PermissionError

    monkeypatch.setattr(doctor.socket, "create_server", blocked)
    with pytest.raises(ValueError, match="Allow local loopback"):
        doctor.diagnose("cancellation", None, None, ("python",))


def test_external_manifest_cannot_hide_an_edited_checkout(tmp_path, checkout):
    path = checkout / "src/vah/data/workflow_cancel/contract.json"
    (checkout / EXAMPLES).unlink()
    result = invoke(tmp_path.parent, "validate", "--contract", path)
    assert result.returncode == 2 and str(EXAMPLES) in result.stderr, result


def test_malformed_library_resource_returns_inconclusive(checkout):
    (checkout / "src/vah/data/library_loan/contract.json").write_text("[]")
    result = invoke(checkout, "doctor", "--workflow", "library-loan", source=True)
    assert result.returncode == 2 and "invalid library-loan" in result.stderr
    assert "Traceback" not in result.stderr
