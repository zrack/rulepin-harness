"""Fail-closed behavior that does not require the optional macOS proof toolchain."""

import os
import shutil
import sys
from pathlib import Path

import pytest

from vah.engine_registry import proof_satisfied, read_tools, tool_sources
from vah.engines.bend import prepare


def test_missing_bend_tools_are_unavailable(tmp_path):
    report, oracle = prepare(tmp_path, tmp_path / "work", {})
    assert oracle is None
    assert report["status"] == "UNAVAILABLE"
    assert all(not item["attempted"] for item in report["checks"].values())
    assert report["build_seconds"] is None


def test_changed_bend_law_is_reported_before_any_tool_runs(tmp_path):
    source = Path(__file__).resolve().parents[1] / "contracts" / "workflow-cancel" / "model"
    copy = tmp_path / "source"
    shutil.copytree(source, copy)
    laws = copy / "LAWS.bend"
    laws.write_text(laws.read_text().replace("== Workflow.Completed{}", "== Workflow.Cancelled{}"))
    # Paths exist so the law pin is exercised. These executables must never be invoked.
    tools = {name: Path(sys.executable) for name in ("bend", "kernel", "node")}
    report, oracle = prepare(copy, tmp_path / "work", tools)
    assert oracle is None
    assert report["status"] == "ERROR"
    assert "LAWS.bend differs" in report["diagnostic"]
    assert all(not item["attempted"] for item in report["checks"].values())


def test_real_bend_verdict_and_executable_bridge(tmp_path):
    profile = os.environ.get("VAH_TEST_BEND_TOOLS")
    if not profile:
        pytest.skip("set VAH_TEST_BEND_TOOLS to the local tools profile")
    report, oracle = prepare(tool_sources("bend"), tmp_path / "work", read_tools(Path(profile)))
    assert proof_satisfied("bend", report), report.get("diagnostic")
    rejected = report["checks"]["negative"]["methods"]["verdict"]
    assert rejected["exit"] == 1
    assert "Laws.cancel_03" in rejected["stdout"] + rejected["stderr"]
    case = {"initial_state": {"state": "COMPLETED"}, "steps": [{"operation": "cancel", "input": {}}] * 2}
    assert oracle([case]) == [[{"state": "COMPLETED"}, {"state": "COMPLETED"}]]
