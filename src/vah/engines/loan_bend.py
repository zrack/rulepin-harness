"""Bend proof and ordered executable oracle for the finite library-loan contract."""

import json
import os
import shutil
import subprocess
from pathlib import Path
from time import perf_counter

from ._bend_tools import capture, inspect_tools, sha256, success
from .bend import NODE_PIN

SOURCE_PINS = {
    "model.bend": "c0278641f8c77e853ebdc9eefc178e5a684f2fd945abd4109b5d8a8eb52054a8",
    "LAWS.bend": "d246afdbb2bada7845ea4e9bbb28a44a406674ef52f7aa1a1b640580f70ad2f4",
    "PROOF.bend": "98293bad2221ea51c1a649fffda1454921a6c88d0b8fa608e14bae0d4cfbe9dc",
    "bridge.mjs": "02390d85f91578cb7513471bebf3966efbe7f1123aa0966ba7f6e4404cda2bfe",
}
LAW_IDS = ["LOAN-01", "LOAN-02", "LOAN-03"]
CHECKOUT = "def checkout(state: State) -> State:"
AVAILABLE_CHECKOUT = CHECKOUT + "\n  match state:\n    case Available{}:\n      Available{}"
EXPECTED = {"valid": "PASS", "negative": "REJECTED", "restored": "PASS", "refactor": "PASS"}
STATES = ("AVAILABLE", "HELD", "CHECKED_OUT")
# Independent single-step witnesses exercise all wire bindings during compilation.
WITNESSES = {
    "reserve": ("HELD", "HELD", "CHECKED_OUT"),
    "checkout": ("AVAILABLE", "CHECKED_OUT", "CHECKED_OUT"),
    "return": ("AVAILABLE", "HELD", "AVAILABLE"),
}


def _variant_sources(model):
    if model.count(AVAILABLE_CHECKOUT) != 1 or model.count(CHECKOUT) != 1:
        raise ValueError("Expected one reviewed checkout transition")
    negative = model.replace(AVAILABLE_CHECKOUT, AVAILABLE_CHECKOUT.removesuffix("Available{}") + "CheckedOut{}")
    refactor = model.replace(CHECKOUT, "def checkout_item(state: State) -> State:")
    refactor += "\n" + CHECKOUT + "\n  checkout_item(state)\n"
    return {"valid": model, "negative": negative, "restored": model, "refactor": refactor}


def _proof(bend, work, env, name, check):
    methods = check["methods"] = {}
    for method, flags in (("ordinary", []), ("verdict", ["--verdict"])):
        call = methods[method] = capture(bend, ["PROOF.bend", *flags], work, env)
        output = (call["stdout"] + call["stderr"]).splitlines()
        positive = ["ALL PROOFS CHECK"]
        if method == "ordinary":
            positive.append("Use --verdict for mathematical validity.")
        locations = [line for line in output if line.startswith("Location:")]
        if call["exit"] == 0 and not call["stderr"] and output == positive:
            call["status"] = "CHECK_PASS_ONLY" if method == "ordinary" else "VERDICT_PASS"
        elif (call["exit"] == 1 and "SOME PROOFS FAIL" in output and locations == ["Location: Laws.loan_02"]
              and "- expected : Loan.CheckedOut{}" in output and "- observed : Loan.Available{}" in output):
            call["status"] = "FAIL"
        else:
            call["status"] = "ERROR"
    check["exit"] = methods["verdict"]["exit"]
    pair = (methods["ordinary"]["status"], methods["verdict"]["status"])
    if pair == ("CHECK_PASS_ONLY", "VERDICT_PASS"):
        check["status"] = "FAIL" if name == "negative" else "PASS"
    elif pair == ("FAIL", "FAIL"):
        check["status"] = "REJECTED" if name == "negative" else "FAIL"


def _oracle(node, work, env, digest):
    def execute(scenarios):
        if sha256(work / "bridge.mjs") != SOURCE_PINS["bridge.mjs"] or sha256(work / "compiled-model.mjs") != digest:
            raise ValueError("Bend library bridge or compiled model changed after verification")
        observations = []
        # Eight ten-step scenarios keep even a full response inside the bounded diagnostic reader.
        for offset in range(0, len(scenarios), 8):
            batch = [{"initial_state": case["initial_state"], "steps": case["steps"]} for case in scenarios[offset:offset + 8]]
            call = capture(node, ["bridge.mjs", json.dumps(batch, separators=(",", ":"))], work, env)
            success(call)
            rows = json.loads(call["stdout"])
            if not isinstance(rows, list) or len(rows) != len(batch):
                raise ValueError("Unexpected Bend scenario count")
            for case, states in zip(batch, rows, strict=True):
                if (not isinstance(states, list) or len(states) != len(case["steps"])
                        or any(not isinstance(row, dict) or set(row) != {"state"} or row["state"] not in STATES
                               for row in states)):
                    raise ValueError("Invalid Bend library observation")
            observations.extend(rows)
        return observations
    return execute


def _case(state, operations):
    return {"initial_state": {"state": state}, "steps": [{"operation": op, "input": {}} for op in operations]}


def prepare(source: Path, work: Path, tools: dict[str, Path]):
    report = {
        "status": "ERROR", "method": "Bend 2 type check and BendTT kernel verdict",
        "law_ids": LAW_IDS.copy(), "versions": {}, "source_hashes": {}, "build_seconds": None,
        "checks": {name: {"status": "ERROR", "seconds": None, "attempted": False} for name in EXPECTED},
        "effort": {},
        "assumptions": ["One library item, three exhaustive states and three serial operations with empty inputs."],
        "integration_notes": ["Bend compiles the restored model to an ES module. The reviewed Node bridge "
                              "calls one exported function per step and carries its returned state forward."],
        "limitations": ["The reviewed tool build is macOS arm64. Model proofs cover the finite transitions. "
                        "HTTP, compiler and bridge behavior require separate observation."],
    }
    try:
        missing = [key for key in ("bend", "kernel", "node") if not tools.get(key) or not Path(tools[key]).is_file()]
        if missing:
            report.update(status="UNAVAILABLE", diagnostic="Missing local tools: " + ", ".join(missing))
            return report, None
        work = work.resolve()
        work.mkdir(parents=True, exist_ok=True)
        if any(work.iterdir()):
            raise ValueError("Bend library verification requires an empty work directory")
        for name, expected in SOURCE_PINS.items():
            shutil.copyfile(source / name, work / name)
            digest = report["source_hashes"][name] = sha256(work / name)
            if digest != expected:
                raise ValueError(f"{name} differs from the enrolled library-loan source")
        bend, kernel, node = (Path(tools[key]).resolve() for key in ("bend", "kernel", "node"))
        env = {"PATH": os.defpath, "TMPDIR": str(work), "BENDTT": str(kernel), "BEND_NO_TELEMETRY": "1"}
        if sha256(node) != NODE_PIN:
            raise ValueError("Node differs from the reviewed Bend runtime")
        identity = report["toolchain"] = {}
        inspect_tools(identity, bend, kernel, node, work, env)
        report["versions"] = {"bend": identity["bend_version"]["stdout"].strip(),
                              "node": identity["node_version"]["stdout"].strip(),
                              "kernel": "BendTT from Bend 2.0.40, independently compiled with Lean 4.34.0"}
        path = work / "model.bend"
        original = path.read_text()
        try:
            for name, model in _variant_sources(original).items():
                start = perf_counter()
                check = report["checks"][name]
                check["attempted"] = True
                if name == "refactor":
                    report["effort"]["refactor_attempts"] = 1
                try:
                    path.write_text(model)
                    hashes = check["hashes"] = {s: sha256(work / s) for s in ("model.bend", "LAWS.bend", "PROOF.bend")}
                    if any(hashes[s] != SOURCE_PINS[s] for s in ("LAWS.bend", "PROOF.bend")):
                        raise ValueError("Library laws or proofs changed between controls")
                    if (hashes["model.bend"] == SOURCE_PINS["model.bend"]) != (name in ("valid", "restored")):
                        raise ValueError("Unexpected library model identity during the proof control")
                    _proof(bend, work, env, name, check)
                finally:
                    check["seconds"] = perf_counter() - start
        finally:
            path.write_text(original)
        if any(report["checks"][name]["status"] != expected for name, expected in EXPECTED.items()):
            report["status"] = "ERROR" if any(c["status"] == "ERROR" for c in report["checks"].values()) else "FAIL"
            report["diagnostic"] = "One or more Bend proof controls missed their required result"
            return report, None
        if any(sha256(work / name) != digest for name, digest in SOURCE_PINS.items()):
            raise ValueError("Restored build sources differ from the enrolled loan proof")
        bridge = report["bridge"] = {}
        start = perf_counter()
        try:
            bridge["build"] = capture(bend, ["model.bend", "-o", "compiled-model.mjs"], work, env)
            success(bridge["build"])
        finally:
            report["build_seconds"] = perf_counter() - start
        bridge["module_sha256"] = sha256(work / "compiled-model.mjs")
        oracle = _oracle(node, work, env, bridge["module_sha256"])
        cases = [_case(state, [op]) for op in WITNESSES for state in STATES]
        expected = [[{"state": result}] for outputs in WITNESSES.values() for result in outputs]
        cases.append(_case("AVAILABLE", ["reserve", "checkout", "return"]))
        expected.append([{"state": "HELD"}, {"state": "CHECKED_OUT"}, {"state": "AVAILABLE"}])
        actual = oracle(cases)
        bridge["cases"] = [{"scenario": c, "expected": e, "actual": a, "matched": e == a}
                           for c, e, a in zip(cases, expected, actual, strict=True)]
        if actual != expected:
            raise ValueError("Compiled loan bridge differed from the nine transition witnesses or ordered circulation")
        report["status"] = "VERIFIED"
        return report, oracle
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        report["diagnostic"] = str(error)[:1000]
        return report, None
