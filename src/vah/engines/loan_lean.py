"""Kernel-check the pinned circulation laws and execute ordered loan operations."""

import hashlib
import re
import subprocess
from pathlib import Path
from time import perf_counter

from . import lean

LAW_IDS = ["LOAN-01", "LOAN-02", "LOAN-03"]
SOURCE_PINS = {
    "Audit.lean": "37a696afd878ba051308b03f23073be1ae62188bbeedca43e694912f1b9333e6",
    "Bridge.lean": "724128b8d1ca12d4a6908f654d96a54bf5c6b1eeae2e9fee09caf0b72b057704",
    "Laws.lean": "2826ab54a0522fef55c92776fb4c699180dc773126dacd635ffed35ac4b509d1",
    "Model.lean": "69e91f1ebb414c422453cc1deccd440d98986ef2b74b84dc128e3557f0e757e9",
}
STATES = ("AVAILABLE", "HELD", "CHECKED_OUT")
OPERATIONS = ("reserve", "checkout", "return")
AXIOMS = [f"'Circulation.loan_0{i}' does not depend on any axioms" for i in (1, 2, 3)]
CHECKOUT = """  | .checkout => fun
    | .available => .available
    | .held => .checkedOut
    | .checkedOut => .checkedOut"""
CHECKOUT_HELPER = """private def checkout : State → State
  | .available => .available
  | .held => .checkedOut
  | .checkedOut => .checkedOut
"""


def _check(tool, directory, modules, is_negative):
    directory.mkdir()
    for name, contents in modules.items():
        (directory / name).write_text(contents, encoding="utf-8")
    record = {"commands": [], "status": "ERROR",
              "source_hashes": {name: lean._digest(directory / name) for name in modules}}
    for module in ("Model", "Laws", "Audit"):
        args = ["-DwarningAsError=true", "-o", module + ".olean", module + ".lean"]
        if module == "Audit":
            args.insert(0, "--trust=0")
        result = lean._command(tool, directory, args)
        record["commands"].append(result)
        if result["exit"]:
            if module == "Laws" and result["exit"] == 1:
                if is_negative:
                    text = result["stdout"] + result["stderr"]
                    line = next(i for i, s in enumerate(modules["Laws.lean"].splitlines(), 1)
                                if s.startswith("theorem loan_02 "))
                    locations = re.findall(r"^(\S+\.lean):(\d+):\d+: error:", text, re.MULTILINE)
                    if (set(locations) == {("Laws.lean", str(line))}
                            and "step Op.checkout State.available = State.available" in text):
                        record["status"] = "REJECTED"
                        record["violated_law_ids"] = ["LOAN-02"]
                else:
                    record["status"] = "FAIL"
            break
        if module == "Audit":
            clean = result["stdout"].strip().splitlines() == AXIOMS and not result["stderr"]
            record["status"] = "PASS" if clean else "FAIL"
    record["seconds"] = round(sum(cmd["seconds"] for cmd in record["commands"]), 6)
    return record


def _observe(tool, directory, hashes, scenarios):
    if lean._digest(tool) != lean.BINARY_SHA or any(lean._digest(directory / n) != d for n, d in hashes.items()):
        raise ValueError("Lean circulation runtime differs from its verified build")
    if not 1 <= len(scenarios) <= 1000:
        raise ValueError("Expected 1–1000 loan scenarios")
    lines, lengths = [], []
    for case in scenarios:
        initial, steps = case["initial_state"], case["steps"]
        if set(initial) != {"state"} or initial["state"] not in STATES or not 1 <= len(steps) <= 10:
            raise ValueError("Invalid initial loan state or operation count")
        operations = []
        for step in steps:
            if set(step) != {"operation", "input"} or step["operation"] not in OPERATIONS or step["input"] != {}:
                raise ValueError("Undeclared loan operation or payload")
            operations.append(step["operation"])
        lines.append(" ".join([initial["state"], *operations]))
        lengths.append(len(steps))
    result = lean._command(tool, directory, ["-DwarningAsError=true", "--run", "Bridge.lean"], "\n".join(lines) + "\n")
    if result["exit"] or result["stderr"]:
        raise ValueError("Lean circulation bridge failed")
    output = []
    for row, size in zip(result["stdout"].splitlines(), lengths, strict=True):
        states = row.split(" ")
        if len(states) != size or any(s not in STATES for s in states):
            raise ValueError("Lean circulation bridge returned an invalid sequence")
        output.append([{"state": s} for s in states])
    return output


def prepare(source: Path, work: Path, tools: dict[str, Path]):
    report = {
        "status": "ERROR", "method": "Lean 4 kernel elaboration and zero-axiom theorem audit",
        "versions": {}, "source_hashes": {}, "checks": {}, "build_seconds": 0.0, "effort": {},
        "law_ids": list(LAW_IDS),
        "assumptions": ["Pinned Lean 4.34.0 Darwin arm64 release", "Three states and three loan operations",
                        "The three transition-table theorems must have no axiom dependencies"],
        "integration_notes": "One Lean process per batch, preserving operation order and every observed state.",
        "limitations": ["Bounded synthetic scenarios", "Proof excludes the bridge, network and target implementation"],
    }
    try:
        raw = {name: (source / name).read_bytes() for name in SOURCE_PINS}
        pins = {name: hashlib.sha256(data).hexdigest() for name, data in raw.items()}
        report["source_hashes"] = {**pins, "loan_lean.py": lean._digest(Path(__file__))}
        modules = {name: data.decode("utf-8") for name, data in raw.items()}
        if pins != SOURCE_PINS or any(lean.FORBIDDEN.search(data) for data in modules.values()):
            report.update(status="FAIL", error="Circulation sources differ from the reviewed Lean profile")
            return report, None
        tool = tools.get("lean")
        if not tool or not tool.is_absolute() or not tool.is_file():
            report.update(status="UNAVAILABLE", error="Pinned absolute Lean executable required")
            return report, None
        tool = tool.resolve()
        library = tool.parents[1] / "lib" / "lean" / "libleanshared.dylib"
        if lean._digest(tool) != lean.BINARY_SHA or not library.is_file() or lean._digest(library) != lean.SHARED_SHA:
            report.update(status="UNAVAILABLE", error="Lean binary or shared kernel differs from the pinned release")
            return report, None
        work.mkdir(parents=True, exist_ok=True)
        version = lean._command(tool, work, ["--version"])
        report["versions"] = {"lean": version["stdout"].strip(), "executable_sha256": lean.BINARY_SHA,
                              "shared_kernel_sha256": lean.SHARED_SHA, "release_archive_sha256": lean.ARCHIVE_SHA}
        if version["exit"] or report["versions"]["lean"] != lean.VERSION:
            report.update(status="UNAVAILABLE", error="Incompatible Lean release identity")
            return report, None
        model = modules["Model.lean"]
        broken = model.replace(CHECKOUT, CHECKOUT.replace("| .available => .available", "| .available => .checkedOut"))
        refactor = model.replace("def step :", CHECKOUT_HELPER + "\ndef step :").replace(CHECKOUT, "  | .checkout => checkout")
        if len({model, broken, refactor}) != 3:
            raise ValueError("Circulation proof controls did not modify the model")
        for variant, text in (("valid", model), ("negative", broken), ("restored", model), ("refactor", refactor)):
            report["checks"][variant] = _check(tool, work / variant, {**modules, "Model.lean": text}, variant == "negative")
        for name, check in report["checks"].items():
            if check["status"] != ("REJECTED" if name == "negative" else "PASS"):
                report["status"] = "ERROR" if check["status"] == "ERROR" else "FAIL"
                return report, None
        restored = work / "restored"
        build = lean._command(tool, restored, ["-DwarningAsError=true", "-o", "Bridge.olean", "Bridge.lean"])
        report.update(build=build, build_seconds=build["seconds"])
        if build["exit"] or build["stderr"]:
            raise ValueError("Lean circulation bridge failed to elaborate")
        hashes = {name: lean._digest(restored / name) for name in ("Model.lean", "Model.olean", "Bridge.lean", "Bridge.olean")}
        report["runtime_sha256"] = hashes.copy()

        def oracle(cases):
            return _observe(tool, restored, hashes, cases)

        # Two sequences have the same operation counts, but intentionally different order.
        cases = [
            {"initial_state": {"state": "AVAILABLE"}, "steps": [{"operation": op, "input": {}} for op in ops]}
            for ops in (("reserve", "checkout", "return"), ("checkout", "return", "reserve"))
        ]
        expected = [[{"state": s} for s in row] for row in (("HELD", "CHECKED_OUT", "AVAILABLE"), ("AVAILABLE", "AVAILABLE", "HELD"))]
        start = perf_counter()
        actual = oracle(cases)
        report["bridge_golden"] = {"cases": cases, "expected": expected, "actual": actual,
                                   "seconds": round(perf_counter() - start, 6), "passed": actual == expected}
        if actual != expected:
            report.update(status="FAIL", error="Lean circulation bridge failed its ordered golden controls")
            return report, None
        report["status"] = "VERIFIED"
        return report, oracle
    except (OSError, ValueError, StopIteration, subprocess.TimeoutExpired) as error:
        report["error"] = str(error)
        return report, None
