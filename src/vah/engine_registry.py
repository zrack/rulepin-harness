"""Select fixed local adapters and bind their individual proof policies."""

import importlib
import json
import sys
import sysconfig
from pathlib import Path

from .oracle import PythonOracle

ENGINES = ("bend", "dafny", "lean", "python")
SOURCE_DIRS = {"bend": "model", "dafny": "dafny", "lean": "lean"}
REQUIRED_CHECKS = {"valid": "PASS", "negative": "REJECTED", "restored": "PASS", "refactor": "PASS"}
METHODS = {"bend": "Bend 2 type check and BendTT kernel verdict",
           "dafny": "Dafny deductive verification via Boogie and Z3",
           "lean": "Lean 4 kernel elaboration and zero-axiom theorem audit",
           "python": "Python executable model"}
TOOL_KEYS = {"bend", "kernel", "node", "lean", "dafny", "dafny_archive", "z3", "python"}


def read_tools(path: Path | None) -> dict[str, Path]:
    if path is None:
        return {}
    with path.open("rb") as handle:
        data = handle.read(16385)
    if len(data) > 16384:
        raise ValueError("tool profile exceeds 16 KiB")
    profile = json.loads(data)
    if not isinstance(profile, dict) or set(profile) - TOOL_KEYS:
        raise ValueError("unknown tool profile keys")
    if not all(isinstance(value, str) and Path(value).is_absolute() for value in profile.values()):
        raise ValueError("tool profile must contain absolute executable paths")
    return {name: Path(value) for name, value in profile.items()}


def tool_sources(engine: str) -> Path:
    # In a source checkout prefer its exact revisions; wheels install the same source files as data.
    checkout = Path(__file__).resolve().parents[2] / "contracts" / "workflow-cancel"
    installed = Path(sysconfig.get_path("data")) / "share" / "verified-application-harness"
    return (checkout if (checkout / SOURCE_DIRS[engine]).is_dir() else installed) / SOURCE_DIRS[engine]


def python_batch(cases):
    outputs = []
    for case in cases:
        model = PythonOracle(case["initial_state"])
        outputs.append([model.step(step["operation"], step["input"]) for step in case["steps"]])
    return outputs


def prepare_engine(engine: str, work: Path, tools):
    if engine not in ENGINES:
        raise ValueError("unknown engine")
    if engine == "python":
        return {"status": "NOT_CONFIGURED", "method": "Python executable model",
                "versions": {"python": sys.version.split()[0]}, "checks": {}, "build_seconds": 0,
                "source_hashes": {}, "effort": {}, "assumptions": ["Conventional reference only"],
                "integration_notes": "In-process model; no formal verifier.", "limitations": ["Unproved"]}, python_batch
    adapter = importlib.import_module(f".engines.{engine}", __package__)
    work.mkdir()
    return adapter.prepare(tool_sources(engine), work, tools)


def proof_satisfied(engine, report):
    if engine not in METHODS or report.get("method") != METHODS[engine] or not report.get("versions"):
        return False
    if engine == "python":
        return report.get("status") == "NOT_CONFIGURED"
    if report.get("status") != "VERIFIED" or not report.get("source_hashes"):
        return False
    stages = {}
    try:
        for name, expected in REQUIRED_CHECKS.items():
            check = report["checks"][name]
            if engine == "bend":
                command = check["methods"]["verdict"]
                model, law = check["hashes"]["model.bend"], check["hashes"]["LAWS.bend"]
                if command["status"] != ("FAIL" if name == "negative" else "VERDICT_PASS"):
                    return False
            elif engine == "dafny":
                command = check
                model, law = check["model_sha256"], check["laws_sha256"]
            else:
                command = check["commands"][-1]
                model, law = check["source_hashes"]["Model.lean"], check["source_hashes"]["Laws.lean"]
            if (check["status"] != expected or not command["command"] or not isinstance(command["exit"], int)
                    or (command["exit"] != 0) != (name == "negative") or check["seconds"] < 0):
                return False
            stages[name] = (model, law)
        model_file, law_file = {"bend": ("model.bend", "LAWS.bend"), "dafny": ("Model.dfy", "Laws.dfy"),
                                "lean": ("Model.lean", "Laws.lean")}[engine]
        original = report["source_hashes"][model_file]
        return (all(law == report["source_hashes"][law_file] for _, law in stages.values())
                and stages["valid"][0] == stages["restored"][0] == original
                and all(stages[name][0] != original for name in ("negative", "refactor")))
    except (KeyError, TypeError, IndexError):
        return False
