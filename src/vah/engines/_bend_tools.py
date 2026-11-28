"""Shared checks for VAH’s pinned Bend 2.0.40 finite workflow profile."""

import hashlib
import json
import subprocess
import tempfile
from time import perf_counter

CORRECT_BRANCH = "case Completed{}:\n      Completed{}"
BROKEN_BRANCH = "case Completed{}:\n      Cancelled{}"


# These are the reviewed artifacts for this macOS arm64 feasibility profile.
TOOL_PINS = {
    "bend": "c362cdac355d84f51278db97cb29a3b2e0be084d59b76a5cff013199b3513539",
    "kernel": "7742fd5db4799db967e784df997263e9df673122608c3fdacd375dd55c4a325a",
    "base": "ff90fb27ed19d5c7a6165170f28ad81562bf345b9a9e6134e5c2e326beff9de4",
    "kernel_source": "776bfba6f08e9cbebb26fb3d43fa892b80d1d74b0a57698db4bc5d6b5db5b567",
}


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def capture(executable, arguments, directory, environment):
    """Keep exact arguments and both output streams, using portable executable names."""
    command = [str(executable), *arguments]
    with tempfile.TemporaryFile(dir=directory) as stdout, tempfile.TemporaryFile(dir=directory) as stderr:
        completed = subprocess.run(
            command, cwd=directory, env=environment, stdout=stdout, stderr=stderr, timeout=30,
        )
        stdout.seek(0)
        stderr.seek(0)
        out, err = stdout.read(8193), stderr.read(8193)
    if len(out) > 8192 or len(err) > 8192:
        raise ValueError(f"{executable.name} exceeded the 8192-byte diagnostic limit")
    return {
        "command": [executable.name, *arguments],
        "exit": completed.returncode,
        "stdout": out.decode("utf-8"),
        "stderr": err.decode("utf-8"),
    }


def success(result):
    if result["exit"]:
        raise ValueError(f"{result['command'][0]} failed: {result['stderr'][:500]}")


def check_proof_pair(bend, directory, environment):
    checks = {}
    for method, arguments in (("ordinary", []), ("verdict", ["--verdict"])):
        result = capture(bend, ["PROOF.bend", *arguments], directory, environment)
        diagnostic = result["stdout"] + result["stderr"]
        expected_stdout = "ALL PROOFS CHECK\n"
        if method == "ordinary":
            expected_stdout += "Use --verdict for mathematical validity.\n"
        if result["exit"] == 0 and result["stdout"] == expected_stdout and not result["stderr"]:
            status = "VERDICT_PASS" if method == "verdict" else "CHECK_PASS_ONLY"
        elif (result["exit"] == 1 and "SOME PROOFS FAIL" in diagnostic.splitlines()
              and "Location: Laws.cancel_03" in diagnostic.splitlines()):
            status = "FAIL"
        else:
            status = "ERROR"
        checks[method] = {**result, "status": status}
    return checks


def verify_proofs(record, directory, bend, environment, *, refactor=False, timings=None):
    model_path = directory / "model.bend"
    original = model_path.read_text()
    if original.count(CORRECT_BRANCH) != 1:
        raise ValueError("The negative control requires one exact completed-job transition")
    variants = {
        "valid": original,
        "broken": original.replace(CORRECT_BRANCH, BROKEN_BRANCH),
        "restored": original,
    }
    if refactor:
        declaration = "def cancel(state: State) -> State:"
        if original.count(declaration) != 1:
            raise ValueError("Expected one cancellation entry point for the refactor")
        variants["refactor"] = original.replace(declaration, "def transition_after_cancel(state: State) -> State:") + (
            "\ndef cancel(state: State) -> State:\n  transition_after_cancel(state)\n"
        )
    for name, model in variants.items():
        start = perf_counter()
        model_path.write_text(model)
        variant = {
            "source_sha256": {file: sha256(directory / file) for file in ("model.bend", "LAWS.bend", "PROOF.bend")},
            "checks": {},
        }
        record["variants"][name] = variant
        try:
            variant["checks"] = check_proof_pair(bend, directory, environment)
        finally:
            if timings is not None:
                timings[name] = perf_counter() - start
            model_path.write_text(original)
    valid = record["variants"]["valid"]["source_sha256"]
    broken = record["variants"]["broken"]["source_sha256"]
    restored = record["variants"]["restored"]["source_sha256"]
    if valid != restored or any(broken[f] != valid[f] for f in ("LAWS.bend", "PROOF.bend")):
        raise ValueError("The negative control changed a law or failed to restore the model")


def verify_bridge(record, directory, bend, node, environment, *, timings=None):
    bridge = record["bridge"] = {"cases": []}
    start = perf_counter()
    build = bridge["build"] = capture(
        bend, ["model.bend", "-o", "compiled-model.mjs"], directory, environment,
    )
    if timings is not None:
        timings["build"] = perf_counter() - start
    success(build)
    bridge["module_sha256"] = sha256(directory / "compiled-model.mjs")
    cases = json.loads((directory / "bridge-cases.json").read_text())
    if len(cases) != 4 or {case["start"] for case in cases} != {"QUEUED", "RUNNING", "COMPLETED", "CANCELLED"}:
        raise ValueError("The golden bridge fixture must cover exactly the four distinct initial states")
    for case in cases:
        if len(case["expected"]) != 2:
            raise ValueError("The golden bridge fixture must exercise repeated cancellation")
        scenario = {
            "initial_state": {"state": case["start"]},
            "steps": [{"operation": "cancel", "input": {}} for _ in case["expected"]],
        }
        expected = [{"state": state} for state in case["expected"]]
        result = capture(node, ["bridge.mjs", json.dumps(scenario, separators=(",", ":"))], directory, environment)
        item = {"scenario": scenario, "expected": expected, "process": result}
        bridge["cases"].append(item)
        success(result)
        item["actual"] = json.loads(result["stdout"])
        item["matched"] = item["actual"] == expected

    invalid = {"initial_state": {"state": "UNKNOWN"}, "steps": [{"operation": "cancel", "input": {}}]}
    probe = bridge["unknown_state"] = capture(
        node, ["bridge.mjs", json.dumps(invalid, separators=(",", ":"))], directory, environment,
    )
    if probe["exit"] != 2 or probe["stdout"] or "known starting state" not in probe["stderr"]:
        raise ValueError("The bridge accepted an unknown state or returned the wrong error")


def inspect_tools(toolchain, bend, kernel, node, directory, environment):
    for name, path in (("bend", bend), ("kernel", kernel), ("node", node),
                       ("base", bend.parent.parent / "bend2" / "base.bend"),
                       ("kernel_source", bend.parent.parent / "bend2" / "bendtt.lean")):
        digest = toolchain[name + "_sha256"] = sha256(path)
        if name in TOOL_PINS and digest != TOOL_PINS[name]:
            raise ValueError(f"{name} digest differs from the reviewed macOS arm64 proof profile")
    toolchain["bend_version"] = capture(bend, ["version"], directory, environment)
    success(toolchain["bend_version"])
    if toolchain["bend_version"]["stdout"].strip() != "bend 2.0.40":
        raise ValueError("This packet pins Bend 2.0.40")
    toolchain["node_version"] = capture(node, ["--version"], directory, environment)
    success(toolchain["node_version"])
