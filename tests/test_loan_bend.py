import itertools
import os
import shutil
import sys
from pathlib import Path

import pytest

from vah.engine_registry import proof_satisfied, read_tools
from vah.engines.loan_bend import prepare

SOURCE = Path(__file__).resolve().parents[1] / "contracts" / "library-loan" / "bend"


def test_missing_tools_and_changed_laws_fail_closed(tmp_path):
    report, oracle = prepare(SOURCE, tmp_path / "missing", {})
    assert report["status"] == "UNAVAILABLE" and oracle is None
    copy = tmp_path / "source"
    shutil.copytree(SOURCE, copy)
    laws = copy / "LAWS.bend"
    laws.write_text(laws.read_text() + "\n# drift\n")
    tools = {key: Path(sys.executable) for key in ("bend", "kernel", "node")}
    report, oracle = prepare(copy, tmp_path / "changed", tools)
    assert report["status"] == "ERROR" and oracle is None
    assert "LAWS.bend differs" in report["diagnostic"]
    assert all(not stage["attempted"] for stage in report["checks"].values())


def test_real_loan_verdict_and_ordered_dispatch(tmp_path):
    profile = os.environ.get("VAH_TEST_BEND_TOOLS")
    if not profile:
        pytest.skip("set VAH_TEST_BEND_TOOLS to an enrolled local profile")
    work = tmp_path / "work"
    report, oracle = prepare(SOURCE, work, read_tools(Path(profile)))
    assert proof_satisfied("bend", report), report.get("diagnostic")
    assert report["law_ids"] == ["LOAN-01", "LOAN-02", "LOAN-03"]
    checks = report["checks"]
    for check in checks.values():
        assert check["hashes"]["PROOF.bend"] == report["source_hashes"]["PROOF.bend"]
    for method in checks["negative"]["methods"].values():
        assert method["exit"] == 1
        assert "Location: Laws.loan_02" in method["stdout"] + method["stderr"]
    # These hand-written transitions are independent of the Bend inputs and bridge witnesses.
    changes = {("AVAILABLE", "reserve"): "HELD", ("HELD", "checkout"): "CHECKED_OUT",
               ("CHECKED_OUT", "return"): "AVAILABLE"}
    ops = ("reserve", "checkout", "return")
    cases, expected = [], []
    for initial in ("AVAILABLE", "HELD", "CHECKED_OUT"):
        for length in (1, 2, 3):
            for order in itertools.product(ops, repeat=length):
                case = {"initial_state": {"state": initial},
                        "steps": [{"operation": op, "input": {}} for op in order]}
                cases.append(case)
                state, observations = initial, []
                for op in order:
                    state = changes.get((state, op), state)
                    observations.append({"state": state})
                expected.append(observations)
    assert len(cases) == 117
    assert oracle(cases) == expected
    for bad_step in ({"operation": "cancel", "input": {}}, {"operation": "reserve", "input": {"id": 1}}):
        with pytest.raises(ValueError, match="empty input"):
            oracle([{"initial_state": {"state": "AVAILABLE"}, "steps": [bad_step]}])
    (work / "compiled-model.mjs").write_text("")
    with pytest.raises(ValueError, match="changed after verification"):
        oracle(cases[:1])
