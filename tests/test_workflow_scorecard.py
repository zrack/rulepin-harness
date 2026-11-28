import json
from pathlib import Path
import subprocess
import sys

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "update_workflow_scorecard.py"


def sample(workflow):
    card = {
        "format": "vah.scorecard/1", "profile": "workflow-cancel-engine-comparison/1",
        "run_id": "00000000-0000-4000-8000-000000000001", "scenario_sha256": "a" * 64,
        "scenarios": {"golden": 4, "generated": 100, "unique_inputs": 29},
        "engines": {}, "expanded_acceptance": True, "selected_passed": True,
    }
    if workflow == "library-loan":
        card.update(workflow=workflow, profile="library-loan-engine-comparison/2",
                    run_id="00000000-0000-4000-8000-000000000002", scenario_sha256="b" * 64)
        card["scenarios"].update(mixed_operation_cases=44, adjacent_operation_pairs=[["checkout", "return"]])
    for engine in ("bend", "dafny", "lean"):
        card["engines"][engine] = {
            "engine": engine, "proof": "VERIFIED", "passed": True, "total_agreement": 104,
            "checks": {"valid": {"status": "PASS", "seconds": 1.5}, "negative": {"status": "REJECTED"}},
            "oracle_seconds": 0.123, "build_seconds": 1.0,
            "target": {"correct": {"conformance": "PASS", "mismatched_cases": 0},
                       "mutant": {"conformance": "FAIL", "integration": "COMPLETE"}},
            "replays": {"mutant": {"reproduced": True}},
        }
    return card


def run(tmp_path, one, two):
    first, second = tmp_path / "first.json", tmp_path / "second.json"
    first.write_text(json.dumps(one))
    second.write_text(json.dumps(two))
    return subprocess.run([sys.executable, SCRIPT, first, second, "--output-dir", tmp_path / "out"],
                          capture_output=True, text=True)


@pytest.mark.parametrize("legacy", [True, False])
def test_preserves_runs_reports_failed_target_and_replay_and_is_deterministic(tmp_path, legacy):
    cancel, loan = sample("cancellation"), sample("library-loan")
    if not legacy:
        cancel.update(workflow="cancellation", profile="workflow-cancel-engine-comparison/2")
    loan.update(expanded_acceptance=False, selected_passed=False)
    loan["engines"]["lean"].update(passed=False, error="target rejected fixture")
    loan["engines"]["lean"]["target"]["correct"] = {"conformance": "FAIL", "mismatched_cases": 2}
    loan["engines"]["lean"]["replays"]["mutant"] = {"reproduced": False}
    first = run(tmp_path, cancel, loan)
    assert first.returncode == 0, first.stderr
    out = tmp_path / "out"
    md = (out / "scorecard.md").read_text()
    machine = json.loads((out / "scorecard.json").read_text())
    assert machine["workflows"] == {"cancellation": cancel, "library-loan": loan}
    assert not machine["both_workflows_accepted"] and "acceptance is incomplete" in md
    assert "| library-loan | lean | Incomplete | VERIFIED | REJECTED | 104/104 | FAIL (2) | 1/1 | 0/1 |" in md
    assert "target rejected fixture" in md and "44 mixed-operation" in md
    assert "cancellation/scorecard.md" in md and "library-loan/scorecard.md" in md
    assert cancel["scenario_sha256"] in md and loan["run_id"] in md
    assert "1.500 | 1.000 | 0.123" in md
    assert run(tmp_path, cancel, loan).returncode == 0
    assert (out / "scorecard.md").read_text() == md


def test_repeated_or_crosswired_workflow_is_rejected_before_outputs(tmp_path):
    cancel = sample("cancellation")
    assert run(tmp_path, cancel, cancel).returncode == 2
    forged = dict(sample("library-loan"), workflow="cancellation")
    result = run(tmp_path, cancel, forged)
    assert result.returncode == 2 and "expected a library-loan scorecard" in result.stderr
    assert not (tmp_path / "out" / "scorecard.json").exists()

def test_positive_labels_without_python_cannot_pass_the_combined_experiment(tmp_path):
    assert run(tmp_path, sample("cancellation"), sample("library-loan")).returncode == 0
    card = json.loads((tmp_path / "out/scorecard.json").read_bytes())
    assert not card["both_workflows_accepted"]
