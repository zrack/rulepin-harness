"""Exercise the drift CLI against independent, disposable source repositories."""

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


PROJECT = Path(__file__).resolve().parents[1]
LIBRARY_CONTRACT = "src/vah/data/library_loan/contract.json"
CANCEL_CONTRACT = "src/vah/data/workflow_cancel/contract.json"
LOAN_TARGET = "src/vah/loan_target.py"


def git(repo, *args):
    return subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args],
        cwd=repo, text=True, capture_output=True, check=True,
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    for folder in ("src/vah", "contracts", "examples"):
        shutil.copytree(PROJECT / folder, tmp_path / folder, ignore=shutil.ignore_patterns("__pycache__"))
    git(tmp_path, "init", "--quiet")
    git(tmp_path, "config", "user.name", "VAH test")
    git(tmp_path, "config", "user.email", "test@example.invalid")
    git(tmp_path, "add", "src", "contracts", "examples")
    git(tmp_path, "commit", "-qm", "Accepted workflow behavior")
    return tmp_path


def drift(repo, *args, baseline="HEAD"):
    return subprocess.run(
        [sys.executable, "-m", "vah", "drift", "--repo", repo, "--baseline", baseline, *args],
        cwd=PROJECT, text=True, capture_output=True,
    )


def report(repo, status, *args, baseline="HEAD"):
    result = drift(repo, "--json", *args, baseline=baseline)
    assert result.returncode == status, (result.stdout, result.stderr)
    packet = json.loads(result.stdout)
    assert packet["format"] == "vah.drift/1"
    assert packet["baseline"] == git(repo, "rev-parse", baseline)
    return packet


def edit(repo, path, before, after):
    source = repo / path
    original = source.read_text()
    assert before in original
    source.write_text(original.replace(before, after, 1))


def repair_targets(repo):
    edit(repo, "src/vah/fixture.py",
         '        elif self.job_state == "COMPLETED" and self.variant == "M2":\n            self.job_state = "CANCELED"\n',
         "")
    edit(repo, LOAN_TARGET, '(self.state == "HELD" or (self.variant == "M2" and self.state == "AVAILABLE"))',
         'self.state == "HELD"')


def test_target_only_repairs_remain_clean_for_both_workflows(repo):
    repair_targets(repo)
    packet = report(repo, 0)
    assert set(packet["workflows"]) == {"cancellation", "library-loan", "external"}
    assert packet["changes"] == []


def test_drift_runs_from_candidate_without_importing_its_workflow_code(repo, monkeypatch):
    path = "src/vah/contracts.py"
    (repo / path).write_text('raise RuntimeError("candidate contracts module was imported")\n')
    monkeypatch.setenv("PYTHONPATH", str(repo / "src"))
    result = drift(repo, "--json")
    assert result.returncode == 1, (result.stdout, result.stderr)
    changes = json.loads(result.stdout)["changes"]
    assert {(row["workflow"], row["path"]) for row in changes} == {
        ("cancellation", path), ("library-loan", path),
    }
    assert "candidate contracts module was imported" not in result.stderr


def test_repair_cannot_hide_a_removed_law_or_comparison(repo):
    repair_targets(repo)
    edit(repo, CANCEL_CONTRACT, ', "CANCEL-04"', "")
    edit(repo, LOAN_TARGET, "if actual != wanted or laws:", "if False:")

    packet = report(repo, 1)
    changes = {(row["workflow"], row["path"]): row for row in packet["changes"]}
    assert set(changes) == {("cancellation", CANCEL_CONTRACT), ("library-loan", LOAN_TARGET)}
    assert "CANCEL-04" in changes["cancellation", CANCEL_CONTRACT]["diff"]
    comparator = changes["library-loan", LOAN_TARGET]
    assert comparator["scope"] == "comparison"
    assert "if actual != wanted or laws:" in comparator["diff"]
    assert "if False:" in comparator["diff"]
    assert 'self.variant == "M2"' not in comparator["diff"]

    for workflow, path in changes:
        scoped = report(repo, 1, "--workflow", workflow)
        assert scoped["workflows"] == [workflow]
        assert {row["path"] for row in scoped["changes"]} == {path}


def test_semantic_change_shows_old_and_new_values_without_modifying_repo(repo):
    baseline = git(repo, "rev-parse", "HEAD")
    path = repo / LIBRARY_CONTRACT
    accepted = path.read_bytes()
    manifest = json.loads(path.read_text())
    manifest["operations"]["checkout"]["transitions"]["AVAILABLE"] = "CHECKED_OUT"
    path.write_text(json.dumps(manifest, indent=2) + "\n")
    git(repo, "add", LIBRARY_CONTRACT)
    edit(repo, LIBRARY_CONTRACT, '"version": "1.0.0"', '"version": "1.1.0"')
    staged = git(repo, "write-tree")
    candidate = path.read_bytes()

    row, = report(repo, 1, baseline=baseline)["changes"]
    assert (row["workflow"], row["scope"], row["path"]) == ("library-loan", "contract", LIBRARY_CONTRACT)
    assert row["before"] == hashlib.sha256(accepted).hexdigest()
    assert row["after"] == hashlib.sha256(candidate).hexdigest()
    removed = [line for line in row["diff"].splitlines() if line.startswith("-")]
    added = [line for line in row["diff"].splitlines() if line.startswith("+")]
    assert any('"AVAILABLE": "AVAILABLE"' in line for line in removed)
    assert any('"AVAILABLE": "CHECKED_OUT"' in line for line in added)
    assert any("1.1.0" in line for line in added)
    assert report(repo, 0, "--workflow", "cancellation")["changes"] == []
    assert git(repo, "rev-parse", "HEAD") == baseline
    assert git(repo, "write-tree") == staged
    assert path.read_bytes() == candidate


def test_all_reference_model_implementations_have_independent_diffs(repo):
    edits = {
        "src/vah/oracle.py": ('if self._state in ("QUEUED", "RUNNING"):', 'if self._state == "QUEUED":'),
        "contracts/workflow-cancel/model/model.bend": ("case Completed{}:\n      Completed{}",
                                                       "case Completed{}:\n      Canceled{}"),
        "contracts/workflow-cancel/dafny/Model.dfy": ("Completed => Completed", "Completed => Canceled"),
        "contracts/workflow-cancel/lean/Model.lean": (".completed => .completed", ".completed => .canceled"),
        "src/vah/loan_oracle.py": ('("AVAILABLE", "reserve"): "HELD"', '("AVAILABLE", "reserve"): "AVAILABLE"'),
        "contracts/library-loan/bend/model.bend": ("case Available{}:\n      Held{}", "case Available{}:\n      Available{}"),
        "contracts/library-loan/dafny/Model.dfy": ("Reserve then Held", "Reserve then Available"),
        "contracts/library-loan/lean/Model.lean": (".available => .held", ".available => .available"),
    }
    for path, (before, after) in edits.items():
        edit(repo, path, before, after)
    changes = report(repo, 1)["changes"]
    assert {row["path"] for row in changes} == edits.keys()
    assert all(row["scope"] == "model" and row["before"] != row["after"] for row in changes)


def test_deleted_candidate_law_is_drift_and_incomplete_baseline_is_inconclusive(repo):
    path = "contracts/workflow-cancel/dafny/Laws.dfy"
    git(repo, "rm", path)
    row, = report(repo, 1, "--workflow", "cancellation")["changes"]
    assert (row["scope"], row["path"], row["after"]) == ("laws", path, None)
    assert row["before"] and row["diff"]

    git(repo, "commit", "-qm", "Incomplete baseline")
    failed = drift(repo, "--workflow", "cancellation")
    assert failed.returncode == 2
    assert path in failed.stderr


def test_disabled_shared_comparator_is_visible_in_both_workflows(repo):
    path = "src/vah/workflow_matrix.py"
    edit(repo, path, "profile.compare(contract, target, case, expected, transitions, row)", "pass")
    changes = report(repo, 1)["changes"]
    assert {(row["workflow"], row["path"], row["scope"]) for row in changes} == {
        ("cancellation", path, "comparison"), ("library-loan", path, "comparison"),
    }
    human = drift(repo)
    assert human.returncode == 1
    assert path in human.stdout and "profile.compare(" in human.stdout
    assert "cancellation" in human.stdout and "library-loan" in human.stdout


def test_golden_removal_and_malformed_schema_are_visible(repo):
    golden_path = "src/vah/data/library_loan/examples.json"
    schema_path = "src/vah/data/workflow_cancel/observation.schema.json"
    goldens = json.loads((repo / golden_path).read_text())
    (repo / golden_path).write_text(json.dumps(goldens[1:]))
    (repo / schema_path).write_text("{")
    changes = {(row["path"], row["scope"]): row for row in report(repo, 1)["changes"]}
    assert set(changes) == {(golden_path, "goldens"), (schema_path, "schema")}
    assert goldens[0]["id"] in changes[golden_path, "goldens"]["diff"]
    assert '"required"' in changes[schema_path, "schema"]["diff"]


@pytest.mark.parametrize("destination", [CANCEL_CONTRACT, LIBRARY_CONTRACT], ids=["symlink", "looped-symlink"])
def test_invalid_file_type_is_inconclusive(repo, destination):
    path = repo / LIBRARY_CONTRACT
    path.unlink()
    path.symlink_to(repo / destination)
    failed = drift(repo)
    assert failed.returncode == 2
    assert LIBRARY_CONTRACT in failed.stderr


def test_unchanged_malformed_json_in_the_approved_commit_is_inconclusive(repo):
    (repo / CANCEL_CONTRACT).write_text("{")
    git(repo, "add", CANCEL_CONTRACT)
    git(repo, "commit", "-qm", "Malformed baseline contract")
    failed = drift(repo, "--workflow", "cancellation")
    assert failed.returncode == 2
    assert CANCEL_CONTRACT in failed.stderr


def test_invalid_baseline_and_nonrepository_are_inconclusive(repo, tmp_path_factory):
    for directory, revision in ((repo, "no-such-revision"), (tmp_path_factory.mktemp("not-a-repo"), "HEAD")):
        failed = drift(directory, baseline=revision)
        assert failed.returncode == 2
        assert "INCONCLUSIVE" in failed.stderr


def test_external_drift_separates_app_repairs_from_changed_answers(repo):
    edit(repo, "examples/refunds/app.py", "cents > remaining", "cents > paid")
    assert not report(repo, 0, "--workflow", "external")["changes"]
    edit(repo, "examples/refunds/rulepin.json", '"id": "over-refund"', '"id": "changed-witness"')
    path = "contracts/refunds/lean/Laws.lean"
    (repo / path).unlink()
    paths = {row["path"] for row in report(repo, 1, "--workflow", "external")["changes"]}
    assert paths == {"examples/refunds/rulepin.json", path}
    git(repo, "add", "-u")
    git(repo, "commit", "-qm", "Incomplete refund model")
    assert drift(repo, "--workflow", "external").returncode == 2
