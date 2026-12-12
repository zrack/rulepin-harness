"""Exercise target failures separately from the deliberately broken controls."""

import json
import sys
from dataclasses import replace
from uuid import uuid4

import pytest

from vah import cli, workflow_matrix as matrix
from vah.fixture import WorkflowFixture
from vah.loan_target import LibraryFixture
from vah.matrix_store import file_digest, read_matrix
from vah.redaction import evidence_policy
from vah.workflow_profiles import get_profile


def break_third_cancel(monkeypatch):
    cancel = WorkflowFixture.cancel_job

    def regression(self):
        cancel(self)
        if self.variant == "correct" and self.job_state == "COMPLETED" and self.cancel_count == 3:
            self.job_state = "CANCELED"

    monkeypatch.setattr(WorkflowFixture, "cancel_job", regression)


def break_checkout(monkeypatch):
    perform = LibraryFixture.perform

    def regression(self, operation):
        if self.variant == "correct" and operation == "checkout" and self.state == "HELD":
            return
        perform(self, operation)

    monkeypatch.setattr(LibraryFixture, "perform", regression)


@pytest.mark.parametrize("workflow,regression,expected", [
    ("cancellation", break_third_cancel,
     {"step": 3, "law_ids": ["CANCEL-03", "CANCEL-04"], "expected": "COMPLETED", "actual": "CANCELED"}),
    ("library-loan", break_checkout,
     {"step": 2, "law_ids": ["LOAN-02"], "expected": "CHECKED_OUT", "actual": "HELD"}),
])
def test_normal_failure_is_explained_and_replayed_exactly(tmp_path, monkeypatch, workflow, regression, expected):
    profile = get_profile(workflow)
    with monkeypatch.context() as broken:
        regression(broken)
        count = 30 if workflow == "cancellation" else 1
        card, folder = matrix.run_matrix(tmp_path, {}, ("python",), count, workflow=workflow)
        assert not card["selected_passed"]
        row = card["engines"]["python"]
        assert row["integration"] == "COMPLETE" and row["target"]["correct"]["conformance"] == "FAIL"
        assert set(row["replays"]) == {"M1", "M2", "M3"}
        assert all(replay["reproduced"] for replay in row["replays"].values())
        detail = row["target"]["correct"]["first_failure"]
        case = detail["case"]
        assert detail == {"case": case, **expected}
        read, _ = read_matrix(tmp_path, folder.name)
        rows = read("python/correct.json")["cases"]
        if workflow == "cancellation":
            assert case.startswith("generated-") and all(item["status"] == "PASS" for item in rows[:4])
        failed = [item for item in rows if item["status"] == "FAIL"]
        retained = min(failed, key=lambda item: len(item["observations"]))
        assert retained["scenario_id"] == case
        markdown = (folder / "scorecard.md").read_text()
        for text in (f"--variant correct --case {case}", f"step {detail['step']}", *detail["law_ids"],
                     detail["expected"], detail["actual"], "python/correct.json"):
            assert text in markdown

        def no_generation(*args):
            pytest.fail("replay must not regenerate cases")

        monkeypatch.setattr(matrix, "get_profile", lambda name: replace(profile, freeze=no_generation))
        replay = matrix.replay_matrix(tmp_path, folder.name, "python", "correct", case, {})
        assert replay["reproduced"] and replay["trial"]["cases"] == [retained]
        with pytest.raises(ValueError, match="counterexample"):
            passing = next(item for item in rows if item["status"] == "PASS")
            matrix.replay_matrix(tmp_path, folder.name, "python", "correct", passing["scenario_id"], {})

    # Restoring the behavior must not count as reproducing the original failure.
    repaired = matrix.replay_matrix(tmp_path, folder.name, "python", "correct", case, {})
    assert not repaired["reproduced"] and repaired["trial"]["conformance"] == "PASS"
    if workflow == "cancellation":
        cancel = WorkflowFixture.cancel_job

        def different_regression(self):
            cancel(self)
            if self.cancel_count == 2:
                self.job_state = "CANCELED"

        monkeypatch.setattr(WorkflowFixture, "cancel_job", different_regression)
        changed = matrix.replay_matrix(tmp_path, folder.name, "python", "correct", case, {})
        assert changed["trial"]["conformance"] == "FAIL" and not changed["reproduced"]


def test_redacted_failure_has_no_replay_or_failure_details(tmp_path, monkeypatch):
    break_checkout(monkeypatch)
    with evidence_policy("state"):
        card, folder = matrix.run_matrix(tmp_path, {}, ("python",), 1, workflow="library-loan")
    assert not card["selected_passed"]
    assert "first_failure" not in card["engines"]["python"]["target"]["correct"]
    assert {file.name for file in folder.iterdir()} == {"manifest.json", "scorecard.json"}
    summary = (folder / "scorecard.json").read_text()
    assert not any(value in summary for value in ("HELD", "CHECKED_OUT", "reserve-then-checkout", "first_failure"))
    with pytest.raises(ValueError, match="redacted"):
        matrix.replay_matrix(tmp_path, folder.name, "python", "correct", "reserve-then-checkout", {})


@pytest.mark.parametrize("content", ["[]", "null", '{"format":2,"format":1}', "[" * 1500])
def test_bad_manifest_is_a_handled_cli_error(tmp_path, monkeypatch, capsys, content):
    folder = tmp_path / str(uuid4())
    folder.mkdir()
    (folder / "manifest.json").write_text(content)
    monkeypatch.setattr(sys, "argv", ["vah", "matrix-replay", "--runs-dir", str(tmp_path), "--run", folder.name,
                                    "--engine", "python", "--variant", "M2", "--case", "cancel-completed"])
    assert cli.main() == 2
    err = capsys.readouterr().err
    assert err and "Traceback" not in err


def test_rehashed_malformed_trial_is_rejected_before_execution(tmp_path, monkeypatch):
    break_checkout(monkeypatch)
    _, folder = matrix.run_matrix(tmp_path, {}, ("python",), 1, workflow="library-loan")
    path = folder / "python/correct.json"
    manifest = folder / "manifest.json"
    index = json.loads(manifest.read_bytes())
    original = path.read_bytes()
    profile = get_profile("library-loan")

    def no_prepare(*args):
        pytest.fail("bad evidence should fail before preparing the engine")

    monkeypatch.setattr(matrix, "get_profile", lambda name: replace(profile, prepare=no_prepare))
    for mutation in ("duplicate", "bad-step", "wrong-state", "truncated", "bad-shape", "incomplete"):
        trial = json.loads(original)
        case = trial["cases"][0]
        if mutation == "duplicate":
            trial["cases"].append(case)
        elif mutation == "bad-step":
            case["observations"][0]["step"] = True  # bool compares equal to 1
        elif mutation == "wrong-state":
            case["observations"][1]["actual"]["state"] = "AVAILABLE"
        elif mutation == "truncated":
            case["observations"].pop()
        elif mutation == "bad-shape":
            case["observations"] = None
        else:
            trial["integration"] = "ERROR"
        path.write_text(json.dumps(trial))
        index["artifacts"]["python/correct.json"] = file_digest(path.read_bytes())
        manifest.write_text(json.dumps(index))
        with pytest.raises(ValueError):
            matrix.replay_matrix(tmp_path, folder.name, "python", "correct", "reserve-then-checkout", {})


def test_cli_command_reproduces_normal_failure_without_manual_edits(tmp_path, monkeypatch, capsys):
    import shlex

    break_checkout(monkeypatch)
    tools = tmp_path / "my tools.json"
    tools.write_text("{}")
    args = ["rulepin", "matrix", "--workflow", "library-loan", "--engine", "python", "--count", "1",
            "--runs-dir", str(tmp_path / "my runs"), "--tools", str(tools)]
    monkeypatch.setattr(sys, "argv", args)
    assert cli.main() == 2
    output = capsys.readouterr().out
    assert "experiment FAIL · execution COMPLETE · normal target FAIL" in output
    assert "step 2 · LOAN-02 · expected CHECKED_OUT, observed HELD" in output
    assert "python/correct.json" in output
    command = next(line.strip() for line in output.splitlines() if "matrix-replay" in line)
    assert command.startswith("rulepin matrix-replay")
    monkeypatch.setattr(sys, "argv", shlex.split(command))
    assert cli.main() == 0
    assert "reproduced" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", [*args, "--redact-field", "state"])
    assert cli.main() == 2
    output = capsys.readouterr().out
    assert "normal target FAIL" in output
    assert not any(token in output for token in ("matrix-replay", "HELD", "CHECKED_OUT", "LOAN-02"))


def test_cli_distinguishes_replay_execution_failure(monkeypatch, capsys):
    monkeypatch.setattr(matrix, "replay_matrix", lambda *args: {
        "reproduced": False,
        "trial": {"integration": "ERROR", "conformance": "INCONCLUSIVE", "error": "loopback unavailable"},
    })
    monkeypatch.setattr(sys, "argv", ["vah", "matrix-replay", "--run", str(uuid4()), "--case", "generated-030",
                                    "--engine", "python", "--variant", "correct"])
    assert cli.main() == 2
    result = capsys.readouterr()
    assert "INCONCLUSIVE" in result.out and "Execution ERROR: loopback unavailable" in result.err


def test_contradictory_scorecard_cannot_support_a_normal_failure(tmp_path, monkeypatch):
    break_checkout(monkeypatch)
    card, folder = matrix.run_matrix(tmp_path, {}, ("python",), 1, workflow="library-loan")
    manifest = folder / "manifest.json"
    index = json.loads(manifest.read_bytes())
    for field, value in [("passed", True), ("proof", "ERROR"), ("integration", "NOT_RUN"),
                         ("selected_passed", True), ("expanded_acceptance", True)]:
        altered = json.loads(json.dumps(card))
        target = altered if field in altered else altered["engines"]["python"]
        target[field] = value
        path = folder / "scorecard.json"
        path.write_text(json.dumps(altered))
        index["artifacts"]["scorecard.json"] = file_digest(path.read_bytes())
        manifest.write_text(json.dumps(index))
        with pytest.raises(ValueError, match="contradicts"):
            matrix.replay_matrix(tmp_path, folder.name, "python", "correct", "reserve-then-checkout", {})


def test_verifier_timeout_hides_command_and_reports_inconclusive(monkeypatch, capsys):
    import subprocess

    def timeout(*args):
        raise subprocess.TimeoutExpired(["lean", "private-command"], 60)

    monkeypatch.setattr(matrix, "replay_matrix", timeout)
    monkeypatch.setattr(sys, "argv", ["rulepin", "matrix-replay", "--run", str(uuid4()), "--case", "cancel-completed",
                                    "--engine", "lean", "--variant", "M2"])
    assert cli.main() == 2
    error = capsys.readouterr().err
    assert "timed out" in error and "private-command" not in error and "Traceback" not in error
