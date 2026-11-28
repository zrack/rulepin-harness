"""Loan rules and wire-order regressions for the independent Lean oracle."""

import os
from pathlib import Path

import pytest

from vah.engine_registry import proof_satisfied
from vah.engines import loan_lean

SOURCE = Path(__file__).resolve().parents[1] / "contracts/library-loan/lean"


def test_missing_loan_lean_cannot_supply_proof_or_oracle(tmp_path):
    report, oracle = loan_lean.prepare(SOURCE, tmp_path / "work", {})
    assert report["law_ids"] == ["LOAN-01", "LOAN-02", "LOAN-03"]
    assert report["status"] == "UNAVAILABLE"
    assert oracle is None


def test_changed_loan_law_fails_before_calling_lean(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    for name in loan_lean.SOURCE_PINS:
        data = (SOURCE / name).read_bytes()
        if name == "Laws.lean":
            data = data.replace(b"loan_02", b"missing_checkout_law")
        (source / name).write_bytes(data)
    report, oracle = loan_lean.prepare(source, tmp_path / "work", {})
    assert report["status"] == "FAIL"
    assert not report["checks"] and oracle is None


def test_real_loan_lean_audits_rejects_broken_checkout_and_keeps_step_order(tmp_path):
    lean = os.environ.get("VAH_LEAN")
    if not lean:
        pytest.skip("set VAH_LEAN to the pinned Lean executable")
    report, oracle = loan_lean.prepare(SOURCE, tmp_path, {"lean": Path(lean)})
    assert proof_satisfied("lean", report), report
    assert report["checks"]["negative"]["violated_law_ids"] == ["LOAN-02"]
    assert report["bridge_golden"]["passed"]
    cases, expected = [], []
    for start, results in (
        ("AVAILABLE", ("HELD", "AVAILABLE", "AVAILABLE")),
        ("HELD", ("HELD", "CHECKED_OUT", "HELD")),
        ("CHECKED_OUT", ("CHECKED_OUT", "CHECKED_OUT", "AVAILABLE")),
    ):
        for op, state in zip(("reserve", "checkout", "return"), results, strict=True):
            cases.append({"initial_state": {"state": start}, "steps": [{"operation": op, "input": {}}]})
            expected.append([{"state": state}])
    cases.append({"initial_state": {"state": "HELD"}, "steps": [
        {"operation": op, "input": {}} for op in ("return", "checkout", "reserve", "return", "checkout")
    ]})
    expected.append([{"state": state} for state in ("HELD", "CHECKED_OUT", "CHECKED_OUT", "AVAILABLE", "AVAILABLE")])
    assert oracle(cases) == expected
    with pytest.raises(ValueError, match="Undeclared"):
        oracle([{"initial_state": {"state": "HELD"}, "steps": [{"operation": "cancel", "input": {}}]}])
    (tmp_path / "restored" / "Model.olean").write_bytes(b"changed")
    with pytest.raises(ValueError, match="verified build"):
        oracle(cases)
