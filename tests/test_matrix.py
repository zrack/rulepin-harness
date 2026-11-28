import copy
import json
from pathlib import Path

import pytest

from vah.contracts import load_contract
from vah.engine_registry import ENGINES, REQUIRED_CHECKS, METHODS, prepare_engine, proof_satisfied, read_tools
from vah.matrix import model_inputs, replay_matrix, run_matrix
from vah.scenarios import freeze_scenarios


def test_generation_is_reproducible_bounded_and_blind():
    contract = load_contract()
    suite = freeze_scenarios(contract, 100, 20261127)
    assert suite == freeze_scenarios(contract, 100, 20261127)
    assert (suite["golden"], suite["generated"], len(suite["cases"])) == (4, 100, 104)
    assert len({c["scenario_id"] for c in suite["cases"]}) == 104
    assert 4 <= suite["unique_inputs"] <= 40
    inputs = model_inputs(suite["cases"])
    assert all("expected_observations" not in c for c in inputs)
    inputs[0]["initial_state"]["state"] = "unrelated"
    assert suite["cases"][0] == contract.examples[0]
    with pytest.raises(ValueError):
        freeze_scenarios(contract, 101, 0)


def test_no_toolchain_is_a_non_success_and_inputs_exist_before_prepare(tmp_path, monkeypatch):
    import vah.matrix as matrix
    prepare = matrix.prepare_engine
    calls = []

    def checked(engine, work, tools):
        assert len(list(tmp_path.glob("*/scenarios.json"))) == 1
        calls.append(engine)
        return prepare(engine, work, tools)
    monkeypatch.setattr(matrix, "prepare_engine", checked)
    card, folder = run_matrix(tmp_path, {}, selected=ENGINES[:3], count=2)
    assert not card["selected_passed"] and not card["expanded_acceptance"]
    assert calls == list(ENGINES[:3])
    for engine in calls:
        assert card["engines"][engine]["proof"] == "UNAVAILABLE"
        assert card["engines"][engine]["integration"] == "NOT_RUN"
        assert not list((folder / engine).glob("correct.json"))
    assert (folder / "manifest.json").exists()


def test_all_formal_checks_required_and_python_cannot_supply_them():
    payload = {"status": "VERIFIED", "checks": {key: {"status": status} for key, status in REQUIRED_CHECKS.items()}}
    assert not proof_satisfied("lean", payload)  # Labels alone do not establish checked obligations.
    assert not proof_satisfied("dafny", {"status": "NOT_CONFIGURED"})
    assert proof_satisfied("python", {"status": "NOT_CONFIGURED", "method": METHODS["python"], "versions": {"python": "3.12"}})
    assert not proof_satisfied("python", payload)


@pytest.mark.parametrize("engine", ["bend", "dafny", "lean"])
def test_each_stage_is_required_for_an_otherwise_verified_receipt(engine, formal_tools, tmp_path):
    valid, _ = prepare_engine(engine, tmp_path / engine, formal_tools)
    assert proof_satisfied(engine, valid)
    for name in REQUIRED_CHECKS:
        failed = copy.deepcopy(valid)
        failed["checks"][name]["status"] = "ERROR"
        assert not proof_satisfied(engine, failed)
        del failed["checks"][name]
        assert not proof_satisfied(engine, failed)


def test_python_matrix_and_replay_read_saved_scenarios(tmp_path, monkeypatch):
    card, folder = run_matrix(tmp_path, {}, selected=("python",), count=5)
    assert card["selected_passed"] and not card["expanded_acceptance"]
    row = card["engines"]["python"]
    assert row["golden_agreement"] == 4 and row["total_agreement"] == 9
    assert row["target"]["correct"]["mismatched_cases"] == 0
    assert sum(v["reproduced"] for v in row["replays"].values()) == 3
    monkeypatch.setattr("vah.matrix.freeze_scenarios", lambda *a: pytest.fail("regenerated"))
    outcome = replay_matrix(tmp_path, card["run_id"], "python", "M2", "cancel-completed", {})
    assert outcome["reproduced"]
    manifest = json.loads((folder / "manifest.json").read_bytes())
    assert manifest["artifacts"]["scenarios.json"] == card["scenario_sha256"]
    scenarios = folder / "scenarios.json"
    scenarios.write_bytes(scenarios.read_bytes() + b" ")
    with pytest.raises(ValueError, match="integrity"):
        replay_matrix(tmp_path, card["run_id"], "python", "M2", "cancel-completed", {})


def test_explicit_tool_profile_validates_paths(tmp_path):
    path = tmp_path / "tools.json"
    path.write_text('{"anything":"/tmp/x"}')
    with pytest.raises(ValueError):
        read_tools(path)
    path.write_text('{"lean":"lean"}')
    with pytest.raises(ValueError):
        read_tools(path)


@pytest.mark.parametrize("selected", [(), ("lean", "lean"), ("unknown",)])
def test_empty_duplicate_and_unregistered_selections_do_not_start_a_run(tmp_path, selected):
    with pytest.raises(ValueError):
        run_matrix(tmp_path, {}, selected=selected)
    assert not list(tmp_path.iterdir())
