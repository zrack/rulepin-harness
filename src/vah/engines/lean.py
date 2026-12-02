"""Standalone Lean 4.34.0 kernel checks and batch oracle for workflow.cancel."""

import hashlib
import os
import re
import subprocess
from pathlib import Path
from time import perf_counter

from ..contracts import canonical_state

VERSION = "Lean (version 4.34.0, arm64-apple-darwin24.6.0, commit 293d5d0c0c3f3dded4688b3ccd6a33939ac5102b, Release)"
BINARY_SHA = "1b370cfcbf44e80d1b004ab1b1ab9a4c73951f9f7c242140bcff9bc577576554"
SHARED_SHA = "2c4cdca4a03ef56e2c37e3d1ecd202ae5310e146e41580c6036770965ea93ef6"
ARCHIVE_SHA = "69f263fa6e21bbc2466bbfb1affcd92479ee2714c883a07de548e099a5922932"
SOURCE_PINS = {
    "Model.lean": "82e5ffd64b2101d622449431284ae35e6941fe188c7eb982ceac83bfbbcc9cd2",
    "Laws.lean": "cb5313309ac94a966d414fa51f9f3a5959a8c7311fb0d50f5caf9484a6615e7c",
    "Audit.lean": "0f7088f1ce8ae5ffef9c686ec7627628a42a527b0c331f509bb4942824d0d013",
    "Bridge.lean": "66ae542117b3b7da2b669f41c15daf86f4e9c04c1093343cc5eecc63cc5a9d5a",
}
MODULES = ("Model.lean", "Laws.lean", "Audit.lean", "Bridge.lean")
AXIOM_REPORT = [f"'Workflow.cancel_0{i}' does not depend on any axioms" for i in range(1, 5)]
FORBIDDEN = re.compile(r"\b(sorry|admit|sorryAx|axiom|constant|unsafe|partial|extern|implemented_by|native_decide|run_tac|run_cmd|elab|macro|set_option)\b")
STATES = ("QUEUED", "RUNNING", "CANCELED", "COMPLETED")
TABLE = """  | .queued => .canceled
  | .running => .canceled
  | .canceled => .canceled
  | .completed => .completed"""
EXTRACTED = """private def canceledResult : State := .canceled

def cancel : State → State
""" + TABLE.replace("=> .canceled", "=> canceledResult")


def _digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _command(lean, work, arguments, payload=None):
    start = perf_counter()
    result = subprocess.run(
        [str(lean), *arguments], cwd=work,
        env={"PATH": os.defpath, "LEAN_PATH": str(work.resolve()), "TMPDIR": str(work.resolve())},
        input=payload, capture_output=True, text=True, timeout=60,
    )
    return {"command": ["lean", *arguments], "exit": result.returncode, "stdout": result.stdout,
            "stderr": result.stderr, "seconds": round(perf_counter() - start, 6)}


def _check(lean, directory, modules, negative=False):
    directory.mkdir()
    for name, contents in modules.items():
        (directory / name).write_text(contents, encoding="utf-8")
    checks = []
    record = {"status": "ERROR", "commands": checks,
              "source_hashes": {name: _digest(directory / name) for name in MODULES}}
    for module in ("Model", "Laws", "Audit"):
        args = ["-DwarningAsError=true", "-o", module + ".olean", module + ".lean"]
        if module == "Audit":
            args.insert(0, "--trust=0")
        result = _command(lean, directory, args)
        checks.append(result)
        if result["exit"]:
            if negative and module == "Laws":
                line = next(i for i, s in enumerate(modules["Laws.lean"].splitlines(), 1)
                            if s.startswith("theorem cancel_03 "))
                message = result["stdout"] + result["stderr"]
                locations = re.findall(r"^(\S+\.lean):(\d+):\d+: error:", message, re.MULTILINE)
                if (result["exit"] == 1 and set(locations) == {("Laws.lean", str(line))}
                        and "cancel State.completed = State.completed" in message):
                    record["status"] = "REJECTED"
            elif module == "Laws" and result["exit"] == 1:
                record["status"] = "FAIL"
            break
        if module == "Audit":
            clean = result["stdout"].strip().splitlines() == AXIOM_REPORT and not result["stderr"]
            record["status"] = "PASS" if clean else "FAIL"
    record["seconds"] = round(sum(item["seconds"] for item in checks), 6)
    return record


def _batch(lean, directory, runtime_hashes, scenarios):
    if _digest(lean) != BINARY_SHA or any(_digest(directory / name) != digest for name, digest in runtime_hashes.items()):
        raise ValueError("Lean executable or checked runtime artifacts changed before oracle execution")
    if not 1 <= len(scenarios) <= 1000:
        raise ValueError("Lean bridge expects 1–1000 canonical scenarios")
    rows, lengths = [], []
    for scenario in scenarios:
        initial, steps = scenario["initial_state"], scenario["steps"]
        if (set(initial) != {"state"} or canonical_state(initial["state"]) not in STATES
                or not 1 <= len(steps) <= 10):
            raise ValueError("Invalid Lean bridge initial state or sequence budget")
        if any(step != {"operation": "cancel", "input": {}} for step in steps):
            raise ValueError("Lean bridge supports only the declared cancel operation")
        rows.append(f"{initial['state']} {len(steps)}")
        lengths.append(len(steps))
    result = _command(lean, directory, ["-DwarningAsError=true", "--run", "Bridge.lean"], "\n".join(rows) + "\n")
    if result["exit"] or result["stderr"]:
        raise ValueError("Lean batch oracle failed to execute")
    observed = []
    for row, expected_length in zip(result["stdout"].splitlines(), lengths, strict=True):
        states = row.split(" ")
        if len(states) != expected_length or any(state not in STATES for state in states):
            raise ValueError("Lean batch oracle returned an invalid state or sequence length")
        observed.append([{"state": state} for state in states])
    return observed


def prepare(source: Path, work: Path, tools: dict[str, Path]):
    """Check the curated model and its controls; return an independent executable oracle."""
    report = {
        "status": "ERROR", "method": "Lean 4 kernel elaboration and zero-axiom theorem audit",
        "versions": {}, "source_hashes": {}, "checks": {}, "build_seconds": 0.0, "effort": {},
        "assumptions": ["Trusted pinned Lean release and standard library", "Four synthetic states and cancel only",
                        "Empty permitted axiom dependencies for all four theorems"],
        "integration_notes": ["Single stdin/stdout batch through lean --run; each row carries the initial state and count of identical cancellations."],
        "limitations": ["Darwin arm64 tool profile", "Proof scope excludes marshalling, target and transport",
                        "Oracle timings include Lean startup and bridge elaboration once per batch."],
    }
    try:
        executable = tools.get("lean")
        if not executable or not executable.is_absolute() or not executable.is_file():
            report.update(status="UNAVAILABLE", error="A trusted absolute Lean 4.34.0 executable is required")
            return report, None
        lean = executable.resolve()
        library = lean.parents[1] / "lib" / "lean" / "libleanshared.dylib"
        if _digest(lean) != BINARY_SHA or not library.is_file() or _digest(library) != SHARED_SHA:
            report.update(status="UNAVAILABLE", error="Executable or shared kernel differs from the pinned Darwin arm64 profile")
            return report, None
        work.mkdir(parents=True, exist_ok=True)
        version = _command(lean, work, ["--version"])
        report["versions"] = {"lean": version["stdout"].strip(), "executable_sha256": BINARY_SHA,
                              "shared_kernel_sha256": SHARED_SHA, "release_archive_sha256": ARCHIVE_SHA}
        if version["exit"] or report["versions"]["lean"] != VERSION:
            report.update(status="UNAVAILABLE", error="Incompatible Lean release identity")
            return report, None
        raw = {name: (source / name).read_bytes() for name in MODULES}
        modules = {name: data.decode("utf-8") for name, data in raw.items()}
        report["source_hashes"] = {name: hashlib.sha256(data).hexdigest() for name, data in raw.items()}
        if any(FORBIDDEN.search(content) for content in modules.values()) or report["source_hashes"] != SOURCE_PINS:
            report.update(status="FAIL", error="Unapproved proof construct or modified pinned Lean source")
            return report, None
        model = modules["Model.lean"]
        if model.count(TABLE) != 1:
            raise ValueError("Cannot apply the declared controls to this model revision")
        variants = {"valid": model, "negative": model.replace("| .completed => .completed", "| .completed => .canceled"),
                    "restored": model, "refactor": model.replace("def cancel : State → State\n" + TABLE, EXTRACTED)}
        if variants["refactor"] == model:
            raise ValueError("Refactor control did not change the model")
        for name, contents in variants.items():
            report["checks"][name] = _check(lean, work / name, {**modules, "Model.lean": contents}, name == "negative")
        checks = report["checks"]
        if any(check["status"] != ("REJECTED" if name == "negative" else "PASS") for name, check in checks.items()):
            report["status"] = "ERROR" if any(check["status"] == "ERROR" for check in checks.values()) else "FAIL"
            return report, None
        restored = work / "restored"
        result = _command(lean, restored, ["-DwarningAsError=true", "-o", "Bridge.olean", "Bridge.lean"])
        report["build_seconds"], report["build"] = result["seconds"], result
        if result["exit"] or result["stderr"]:
            raise ValueError("Lean bridge elaboration failed")
        runtime_hashes = {name: _digest(restored / name)
                          for name in ("Model.lean", "Model.olean", "Bridge.lean", "Bridge.olean")}
        report["runtime_sha256"] = dict(runtime_hashes)
        def oracle(scenarios):
            return _batch(lean, restored, runtime_hashes, scenarios)

        golden = [{"initial_state": {"state": state}, "steps": [{"operation": "cancel", "input": {}}] * 2}
                  for state in STATES]
        expected = [[{"state": state}] * 2 for state in ("CANCELED", "CANCELED", "CANCELED", "COMPLETED")]
        started = perf_counter()
        observed = oracle(golden)
        report["bridge_golden"] = {"start_states": list(STATES), "actual": observed, "expected": expected,
                                   "seconds": round(perf_counter() - started, 6), "passed": observed == expected}
        if observed != expected:
            report.update(status="FAIL", error="Lean executable bridge disagrees with the four-state golden table")
            return report, None
        report["status"] = "VERIFIED"
        return report, oracle
    except (OSError, ValueError, StopIteration, subprocess.TimeoutExpired) as error:
        report["error"] = str(error)
        return report, None
