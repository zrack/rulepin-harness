import json
import subprocess
import sys
from contextlib import contextmanager
from dataclasses import replace

import pytest

from vah.contracts import load_contract
from vah.evidence import EvidenceError, load_run
from vah.runner import execute, replay


def cli(*args):
    return subprocess.run([sys.executable, "-m", "vah", *args], capture_output=True, text=True)


def test_installed_command_exercises_and_replays_the_completed_job(tmp_path):
    assert cli("validate").returncode == 0
    good = cli("run", "--runs-dir", str(tmp_path))
    assert good.returncode == 0, good.stderr
    good_run = load_run(tmp_path, good.stdout.split()[0])
    assert good_run["counts"] == {"required": 4, "started": 4, "completed": 4,
                                  "observations": 8, "mismatched_cases": 0}
    assert good_run["proof"]["status"] == "NOT_CONFIGURED"
    broken = cli("run", "--variant", "M2", "--runs-dir", str(tmp_path))
    assert broken.returncode == 1, broken.stderr
    assert "CANCEL-03: expected COMPLETED, observed CANCELLED" in broken.stdout
    run_id = broken.stdout.split()[0]
    report = load_run(tmp_path, run_id)
    repeat = cli("replay", "--case", "cancel-completed", "--run", run_id, "--runs-dir", str(tmp_path))
    assert repeat.returncode == 1
    reproduced = load_run(tmp_path, repeat.stdout.split()[0])
    failed = next(case for case in report["cases"] if case["status"] == "FAIL")
    assert reproduced["cases"] == [failed]
    assert reproduced["replay_of"] == {"run_id": run_id, "case": "cancel-completed"}
    assert reproduced["run_id"] != run_id
    assert reproduced["cases"][0]["observations"][1]["diff"]["law_ids"] == []
    assert (tmp_path / run_id).stat().st_mode & 0o077 == 0


def test_selective_law_attribution(tmp_path):
    contract = load_contract()
    report, _ = execute(contract, "M1", tmp_path)
    case = next(c for c in report["cases"] if c["scenario"]["scenario_id"] == "cancel-queued")
    assert [r["diff"]["law_ids"] for r in case["observations"]] == [["CANCEL-01"], ["CANCEL-01"]]
    case = next(c for c in contract.examples if c["scenario_id"] == "cancel-running")
    longer = dict(case, steps=case["steps"] * 2, expected_observations=case["expected_observations"] * 2)
    report, _ = execute(contract, "M3", tmp_path, saved_case=longer, parent={"case": "test"})
    rows = report["cases"][0]["observations"]
    assert rows[1]["diff"]["law_ids"] == ["CANCEL-02", "CANCEL-04"]
    assert rows[2]["actual"] == rows[2]["expected"]
    assert rows[2]["diff"]["law_ids"] == ["CANCEL-04"]


def test_policy_and_incomplete_execution_take_precedence(tmp_path):
    manifest = load_contract().manifest
    manifest["reference_model"]["proof_policy"] = "verdict_required"
    path = tmp_path / "contract.json"
    path.write_text(json.dumps(manifest))
    contract = load_contract(path)
    report, _ = execute(contract, "M2", tmp_path)
    assert (report["conformance"], report["proof"]["status"], report["exit_code"]) == ("FAIL", "NOT_CONFIGURED", 3)
    manifest["limits"]["max_response_bytes"] = 1
    path.write_text(json.dumps(manifest))
    report, _ = execute(load_contract(path), "correct", tmp_path)
    assert (report["conformance"], report["integration"], report["exit_code"]) == ("INCONCLUSIVE", "ERROR", 2)
    assert report["cases"][0]["pending"] == {"phase": "reset"}
    assert report["counts"]["completed"] == 0


def test_oracle_or_missing_cases_cannot_pass(tmp_path, monkeypatch):
    contract = load_contract()
    monkeypatch.setattr("vah.runner.local_target", lambda *a, **kw: pytest.fail("target contacted"))
    report, _ = execute(replace(contract, examples=()), "correct", tmp_path)
    assert report["exit_code"] == 2
    monkeypatch.setattr("vah.runner.PythonOracle.step", lambda *a: {"state": "COMPLETED"})
    report, _ = execute(contract, "correct", tmp_path)
    assert report["integration"] == "NOT_RUN" and report["exit_code"] == 2


def test_invalid_output_is_classified_without_persisting_unknown_fields(tmp_path, monkeypatch):
    class BadOutput:
        def reset(self, state):
            pass

        def execute(self, op, payload):
            return {"state": "RUNNING", "unknown": "UNTRUSTED-SENTINEL"}

    @contextmanager
    def target(*args, **kwargs):
        yield BadOutput()

    monkeypatch.setattr("vah.runner.local_target", target)
    report, path = execute(load_contract(), "correct", tmp_path)
    assert report["exit_code"] == 2
    assert report["cases"][0]["pending"]["phase"] == "validate_observation"
    assert "UNTRUSTED-SENTINEL" not in path.read_text()


def test_replay_rejects_invalid_source_and_identity(tmp_path, monkeypatch):
    contract = load_contract()
    report, path = execute(contract, "M2", tmp_path)
    monkeypatch.setattr("vah.runner.local_target", lambda *a, **kw: pytest.fail("target contacted"))
    with pytest.raises(EvidenceError, match="identity"):
        replay(replace(contract, digest="changed"), tmp_path, report["run_id"], "cancel-completed")
    with pytest.raises(EvidenceError, match="case ID"):
        replay(contract, tmp_path, report["run_id"], "absent")
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(EvidenceError, match="integrity"):
        replay(contract, tmp_path, report["run_id"], "cancel-completed")
    with pytest.raises(EvidenceError):
        load_run(tmp_path, "../outside")
