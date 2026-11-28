"""Independent checks for the library contract, Python oracle and loopback target."""

import pytest

from vah.contracts import ContractError
from vah.loan_contract import freeze_library, load_library
from vah.loan_oracle import python_batch
from vah.loan_target import compare_loan, library_target
from vah.target import TargetError


# All nine outcomes are expectations written independently of the product's code and data.
TRANSITIONS = {
    ("AVAILABLE", "reserve"): "HELD",
    ("AVAILABLE", "checkout"): "AVAILABLE",
    ("AVAILABLE", "return"): "AVAILABLE",
    ("HELD", "reserve"): "HELD",
    ("HELD", "checkout"): "CHECKED_OUT",
    ("HELD", "return"): "HELD",
    ("CHECKED_OUT", "reserve"): "CHECKED_OUT",
    ("CHECKED_OUT", "checkout"): "CHECKED_OUT",
    ("CHECKED_OUT", "return"): "AVAILABLE",
}


def case(initial, *operations):
    return {"scenario_id": "unit-case", "contract_id": "library.loan", "contract_version": "1.0.0",
            "initial_state": {"state": initial}, "steps": [{"operation": op, "input": {}} for op in operations]}


def local(variant="correct"):
    return library_target(variant, profile="local-library", timeout_ms=1000, max_response_bytes=4096)


def compare(contract, target, scenario, expected):
    result = {"observations": []}
    compare_loan(contract, target, scenario, expected, contract.manifest["operations"], result)
    assert "pending" not in result
    return result


def test_independent_transition_table_matches_manifest_oracle_and_http():
    contract = load_library()
    manifest_table = {(start, op): end for op, rule in contract.manifest["operations"].items()
                      for start, end in rule["transitions"].items()}
    assert manifest_table == TRANSITIONS
    with local() as target:
        for (start, operation), end in TRANSITIONS.items():
            scenario = case(start, operation)
            contract.validate_case(scenario)
            expected = [{"state": end}]
            assert python_batch([scenario]) == [expected]
            observed = compare(contract, target, scenario, expected)
            assert observed["status"] == "PASS"
            assert observed["observations"] == [{"step": 1, "operation": operation, "before": start,
                                                  "expected": expected[0], "actual": expected[0], "diff": None}]


def test_operation_order_and_reset_between_cases_on_one_http_instance():
    contract = load_library()
    cases = [case("AVAILABLE", "reserve", "checkout"), case("AVAILABLE", "checkout", "reserve")]
    expected = [[{"state": "HELD"}, {"state": "CHECKED_OUT"}], [{"state": "AVAILABLE"}, {"state": "HELD"}]]
    assert python_batch(cases) == expected
    with local() as target:
        with pytest.raises(TargetError, match="409"):
            target.execute("reserve", {})
        for i in (0, 1, 0):
            observed = compare(contract, target, cases[i], expected[i])
            assert observed["status"] == "PASS"
            assert [o["actual"] for o in observed["observations"]] == expected[i]
    with pytest.raises(TargetError, match="closed"):
        target.execute("reserve", {})


@pytest.mark.parametrize("op,payload,http_status", [("cancel", {}, 404), ("reserve", {"id": 1}, 400)])
def test_invalid_input_is_rejected_at_contract_oracle_client_and_server(op, payload, http_status):
    scenario = case("AVAILABLE", op)
    scenario["steps"][0]["input"] = payload
    with pytest.raises(ContractError):
        load_library().validate_case(scenario)
    with pytest.raises(ValueError):
        python_batch([scenario])
    with local() as target:
        target.reset("AVAILABLE")
        with pytest.raises(TargetError):
            target.execute(op, payload)
        # Exercise the actual HTTP handler as well as the adapter's public input check.
        with pytest.raises(TargetError, match=f"HTTP {http_status}"):
            target._post(op, payload)
        assert target.execute("checkout", {}) == {"state": "AVAILABLE"}


def test_freeze_preserves_order_and_repeats_the_exact_seeded_suite():
    contract = load_library()
    run = freeze_library(contract, 32, 19371)
    assert run == freeze_library(contract, 32, 19371)
    assert run["seed"] == 19371
    goldens = len(contract.examples)
    cases = run["cases"]
    assert cases[:goldens] == list(contract.examples)
    assert run["golden"] == goldens
    assert run["generated"] == 32
    assert len(cases[goldens:]) == 32
    assert len({c["scenario_id"] for c in cases}) == len(cases)
    signatures = []
    for scenario in cases:
        contract.validate_case(scenario)
        state = scenario["initial_state"]["state"]
        operations = tuple(s["operation"] for s in scenario["steps"])
        signatures.append((state, operations))
        trace = []
        for op in operations:
            state = TRANSITIONS[state, op]
            trace.append({"state": state})
        assert scenario["expected_observations"] == trace
    assert ("AVAILABLE", ("reserve", "checkout")) in signatures
    assert ("AVAILABLE", ("checkout", "reserve")) in signatures
    assert any(len(set(ops)) > 1 for _, ops in signatures[goldens:])
    assert run["unique_inputs"] == len(set(signatures))
    assert run["mixed_operation_cases"] == sum(len(set(ops)) > 1 for _, ops in signatures)
    pairs = {f"{a}/{b}" for _, ops in signatures for a, b in zip(ops, ops[1:])}
    assert run["adjacent_operation_pairs"] == sorted(pairs)


@pytest.mark.parametrize("variant,start,op,wanted,observed,law", [
    ("M1", "AVAILABLE", "reserve", "HELD", "AVAILABLE", "LOAN-01"),
    ("M2", "AVAILABLE", "checkout", "AVAILABLE", "CHECKED_OUT", "LOAN-02"),
    ("M3", "CHECKED_OUT", "return", "AVAILABLE", "CHECKED_OUT", "LOAN-03"),
])
def test_one_step_mutant_witness_is_repeatable_and_identifies_its_law(variant, start, op, wanted, observed, law):
    contract = load_library()
    scenario = case(start, op)
    expected = [{"state": wanted}]
    with local(variant) as target:
        trial = compare(contract, target, scenario, expected)
        assert trial == compare(contract, target, scenario, expected)
    assert trial["status"] == "FAIL"
    assert trial["observations"] == [
        {"step": 1, "operation": op, "before": start, "expected": {"state": wanted}, "actual": {"state": observed},
         "diff": {"field": "state", "law_ids": [law], "expected": wanted, "actual": observed}},
    ]


def test_library_rejects_mislabeled_law(tmp_path, monkeypatch):
    import json
    import shutil
    from importlib.resources import files
    import vah.loan_contract as library

    root = tmp_path / "data/library_loan"
    shutil.copytree(files("vah").joinpath("data/library_loan"), root)
    path = root / "contract.json"
    changed = json.loads(path.read_bytes())
    changed["operations"]["checkout"]["law"] = "LOAN-01"
    path.write_text(json.dumps(changed))
    monkeypatch.setattr(library, "files", lambda _: tmp_path)
    with pytest.raises(ValueError, match="unregistered"):
        library.load_library()


def test_library_limits_and_fixture_startup_fail_closed(monkeypatch):
    import vah.loan_target as fixture

    for count, seed in ((True, 1), (1, 1.5)):
        with pytest.raises(ValueError):
            freeze_library(load_library(), count, seed)
    with pytest.raises(TargetError, match="limits"):
        with library_target("correct", profile="local-library", timeout_ms=True, max_response_bytes=4.5):
            pytest.fail("invalid limits accepted")

    def unavailable(self):
        raise RuntimeError("no thread available")
    monkeypatch.setattr(fixture.Thread, "start", unavailable)
    with pytest.raises(TargetError, match="worker"):
        with local():
            pytest.fail("fixture started")
