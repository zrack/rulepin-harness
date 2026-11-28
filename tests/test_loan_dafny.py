import os
from pathlib import Path

import pytest

from vah.engine_registry import proof_satisfied, read_tools
from vah.engines.loan_dafny import _encode, _outcome, prepare


SOURCE = Path(__file__).resolve().parents[1] / "contracts" / "library-loan" / "dafny"


def case(state, *operations):
    return {"initial_state": {"state": state},
            "steps": [{"operation": operation, "input": {}} for operation in operations]}


def test_input_order_is_retained_and_unregistered_operations_rejected():
    assert _encode(case("HELD", "return", "reserve", "checkout")) == "Htrc"
    assert _encode(case("HELD", "checkout", "return", "reserve")) == "Hctr"
    with pytest.raises(ValueError):
        _encode(case("AVAILABLE", "cancel"))


def test_missing_tools_and_empty_verifier_success_cannot_pass(tmp_path):
    report, oracle = prepare(SOURCE, tmp_path, {})
    assert report["status"] == "UNAVAILABLE" and not proof_satisfied("dafny", report)
    assert oracle is None
    result = {"exit": 0, "timed_out": False, "truncated": False,
              "output": "Dafny program verifier finished with 0 verified, 0 errors"}
    assert _outcome(result, False) == "ERROR"


@pytest.mark.skipif(not os.environ.get("VAH_TEST_LOAN_DAFNY_PROFILE"), reason="requires the pinned Dafny tool profile")
def test_verified_compiled_loan_oracle_checks_every_step_and_rejects_build_drift(tmp_path):
    tools = read_tools(Path(os.environ["VAH_TEST_LOAN_DAFNY_PROFILE"]))
    report, oracle = prepare(SOURCE, tmp_path, tools)
    assert proof_satisfied("dafny", report), report.get("reason")
    assert report["law_ids"] == ["LOAN-01", "LOAN-02", "LOAN-03"]
    negative = report["checks"]["negative"]
    assert negative["exit"] == 4 and negative["status"] == "REJECTED"
    assert "ensures Step(Available, Checkout) == Available" in negative["output"]
    assert {v["laws_sha256"] for v in report["checks"].values()} == {report["source_hashes"]["Laws.dfy"]}
    inputs = [case("AVAILABLE", "checkout", "reserve", "checkout", "return"),
              case("CHECKED_OUT", "reserve", "checkout", "return", "reserve")]
    observations = oracle(inputs)
    assert [[item["state"] for item in sequence] for sequence in observations] == [
        ["AVAILABLE", "HELD", "CHECKED_OUT", "AVAILABLE"], ["CHECKED_OUT", "CHECKED_OUT", "AVAILABLE", "HELD"],
    ]
    module = tmp_path / "LibraryLoan-py" / "module_.py"
    module.write_text(module.read_text() + "\n# drift\n")
    with pytest.raises(ValueError, match="differs from the verified build"):
        oracle(inputs)
