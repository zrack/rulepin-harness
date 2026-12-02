import json
from dataclasses import replace

import pytest

from vah import matrix, workflow_matrix
from vah.engine_registry import prepare_engine
from vah.matrix_store import read_matrix
from vah.workflow_profiles import get_profile


@pytest.mark.parametrize("workflow,goldens,case_id,law", [
    ("cancellation", 4, "cancel-completed", "CANCEL-03"),
    ("library-loan", 6, "checkout-then-reserve", "LOAN-02"),
])
def test_real_matrix_and_automatic_replay(tmp_path, workflow, goldens, case_id, law):
    card, folder = workflow_matrix.run_matrix(tmp_path, {}, ("python",), 3, workflow=workflow)
    read, hashes = read_matrix(tmp_path, folder.name)
    assert read("scorecard.json") == card
    assert card["format"] == "vah.scorecard/2" and card["workflow"] == workflow
    assert read("profile.json")["format"] == "vah.workflow-profile/2"
    assert read("profile.json")["workflow"] == workflow
    assert card["selected_passed"] and not card["expanded_acceptance"]
    row = card["engines"]["python"]
    assert row["proof"] == "NOT_CONFIGURED" and row["integration"] == "COMPLETE"
    assert row["golden_agreement"] == goldens and row["total_agreement"] == goldens + 3
    assert row["target"]["correct"]["mismatched_cases"] == 0
    assert row["target"]["correct"]["conformance"] == "PASS"
    for mutant in ("M1", "M2", "M3"):
        assert row["target"][mutant]["conformance"] == "FAIL"
        assert row["target"][mutant]["completed"] == goldens + 3
        assert row["replays"][mutant]["reproduced"]
    trial = read("python/M2.json")
    assert trial["scenario_sha256"] == hashes["scenarios.json"] == card["scenario_sha256"]
    assert trial["proof_sha256"] == hashes["python/proof.json"]
    original = next(r for r in trial["cases"] if r["scenario_id"] == case_id)
    replay = workflow_matrix.replay_matrix(tmp_path, folder.name, "python", "M2", case_id, {})
    assert replay["reproduced"] and replay["trial"]["cases"] == [original]
    assert any(law in (o["diff"] or {}).get("law_ids", []) for o in original["observations"])

    # A reader must validate profile bytes before allowing them to select a workflow.
    profile_file = folder / "profile.json"
    profile_file.write_bytes(profile_file.read_bytes() + b" ")
    with pytest.raises(ValueError, match="integrity"):
        workflow_matrix.replay_matrix(tmp_path, folder.name, "python", "M2", case_id, {})


@pytest.mark.parametrize("workflow", ["cancellation", "library-loan"])
def test_missing_tools_cannot_run_formal_targets(tmp_path, workflow):
    formal = ("bend", "dafny", "lean")
    card, folder = workflow_matrix.run_matrix(tmp_path, {}, formal, 3, workflow=workflow)
    assert not card["selected_passed"] and not card["expanded_acceptance"]
    for engine in formal:
        row = card["engines"][engine]
        assert row["proof"] == "UNAVAILABLE" and row["integration"] == "NOT_RUN"
        assert row["target"] == {} and row["replays"] == {}
        assert not (folder / engine / "oracle.json").exists()
        assert not (folder / engine / "correct.json").exists()


def test_cancellation_receipt_cannot_authorize_library_even_with_changed_labels(tmp_path, monkeypatch, formal_tools):
    proof, _ = prepare_engine("lean", tmp_path / "proof", formal_tools)
    assert get_profile("cancellation").proof_ok("lean", proof)
    library = get_profile("library-loan")
    assert not library.proof_ok("lean", proof)
    proof["law_ids"] = ["LOAN-01", "LOAN-02", "LOAN-03"]

    def substituted_prepare(engine, work, tools):
        def forbidden_oracle(_):
            pytest.fail("matrix executed an oracle with a mismatched proof")
        return proof, forbidden_oracle

    monkeypatch.setattr(workflow_matrix, "get_profile", lambda _: replace(library, prepare=substituted_prepare))
    card, folder = workflow_matrix.run_matrix(tmp_path, {}, ("lean",), 3, workflow="library-loan")
    row = card["engines"]["lean"]
    assert not row["passed"] and row["integration"] == "NOT_RUN"
    assert row["proof"] == "PROFILE_MISMATCH"
    assert not (folder / "lean" / "oracle.json").exists()


def test_v1_counterexample_replays_through_workflow_dispatch(tmp_path):
    card, folder = matrix.run_matrix(tmp_path, {}, ("python",), 3)
    assert card["selected_passed"]
    read, _ = read_matrix(tmp_path, folder.name)
    assert read("scorecard.json")["format"] == "vah.scorecard/1"
    replay = workflow_matrix.replay_matrix(tmp_path, folder.name, "python", "M2", "cancel-completed", {})
    assert replay["reproduced"] and replay["trial"]["conformance"] == "FAIL"


@pytest.mark.parametrize("engine", ["bend", "dafny", "lean"])
def test_formal_oracles_accept_legacy_input_and_return_canonical_state(tmp_path, formal_tools, engine):
    profile = get_profile("cancellation")
    proof, oracle = profile.prepare(engine, tmp_path / engine, formal_tools)
    assert profile.proof_ok(engine, proof), proof
    case = dict(profile.contract.examples[2], initial_state={"state": "CANCELLED"})
    assert oracle(matrix.model_inputs([case])) == [[{"state": "CANCELED"}, {"state": "CANCELED"}]]
