"""Verify and execute the three operations of the library-loan Dafny profile."""

import os
from pathlib import Path
import re
import sys

from . import dafny


PINS = {
    "Model.dfy": "5623601dfab708898aaef3ebea6564bba9d8e6405e83236de3249c5a8a942e8f",
    "Laws.dfy": "acbb27f8f810d96d478ae041e933bb404815afd65ba474f4a036898eb37aeec4",
    "Driver.dfy": "a26fa76db9a97bb2aab95577ffe468957548ef1b997eb3cd0b48332688718f37",
    "Refactor.dfy": "38e17fe1340df8b0094c3200d2d4bbe1e0448d7f968cdd72fc029bed652aafc0",
}
SYMBOLS = {"Loan01", "Loan02", "Loan03", "Main"}
STATES = {"AVAILABLE": "A", "HELD": "H", "CHECKED_OUT": "O"}
NAMES = {code: state for state, code in STATES.items()}
OPERATIONS = {"reserve": "r", "checkout": "c", "return": "t"}
ILLEGAL_FROM = b"case Available => if op == Reserve then Held else Available"
ILLEGAL_TO = b"case Available => if op == Reserve then Held else if op == Checkout then CheckedOut else Available"


def _outcome(record, negative):
    output = record["output"]
    if record["timed_out"] or record["truncated"]:
        return "ERROR"
    summary = re.findall(r"^Dafny program verifier finished with (\d+) verified, (\d+) errors?$",
                         output, re.MULTILINE)
    groups = re.findall(r"^Results for (\w+) \(correctness\)\n  Overall outcome: (\w+)$",
                        output, re.MULTILINE)
    outcomes = dict(groups)
    if len(groups) != len(SYMBOLS) or outcomes.keys() != SYMBOLS:
        return "ERROR"
    if record["exit"] == 0 and summary == [("4", "0")] and set(outcomes.values()) == {"Correct"}:
        return "FAIL" if negative else "PASS"
    if (record["exit"] == 4 and summary == [("3", "1")] and outcomes["Loan02"] == "Errors"
            and all(outcomes[name] == "Correct" for name in SYMBOLS - {"Loan02"})
            and "this is the postcondition that could not be proved" in output
            and "ensures Step(Available, Checkout) == Available" in output):
        return "REJECTED" if negative else "FAIL"
    return "FAIL" if "a postcondition could not be proved" in output else "ERROR"


def _bundled_tools(work, configured, report):
    binaries = {}
    tool_versions = {"dafny": ("--version", dafny.DAFNY_VERSION), "z3": ("-version", dafny.Z3_VERSION),
                     "python": ("--version", dafny.PYTHON_VERSION)}
    for name in tool_versions:
        location = configured.get(name, sys.executable if name == "python" else None)
        if not location or not os.access(location, os.X_OK) or not Path(location).is_file():
            raise FileNotFoundError(f"missing configured executable: {name}")
        binaries[name] = Path(location).resolve()
    compiler, solver, python = (binaries[name] for name in ("dafny", "z3", "python"))
    report["toolchain_package"] = dafny._check_distribution(compiler, solver, configured.get("dafny_archive"))
    bin_dir = work / "bin"
    bin_dir.mkdir()
    (bin_dir / "python3").symlink_to(python)
    env = {"LANG": "C", "LC_ALL": "C", "PATH": f"{bin_dir}{os.pathsep}{os.defpath}",
           "PYTHONNOUSERSITE": "1", "PYTHONPYCACHEPREFIX": str(work / "pycache")}
    for name, (flag, pin) in tool_versions.items():
        executable = binaries[name]
        info = dafny._run([executable, flag], work, env, timeout=10)
        actual = info["output"].strip()
        report["versions"][name] = actual
        report["tool_identities"][name] = {"command": info["command"], "exit": info["exit"],
                                          "sha256": dafny._file_hash(executable)}
        if info["exit"] or actual != pin:
            raise FileNotFoundError(f"{name} requires {pin}, observed {actual}")
    return compiler, solver, python, env


def _encode(case):
    initial = case.get("initial_state")
    steps = case.get("steps")
    if (not isinstance(initial, dict) or set(initial) != {"state"}
            or not isinstance(initial["state"], str) or initial["state"] not in STATES
            or not isinstance(steps, list) or not 1 <= len(steps) <= 10):
        raise ValueError("invalid library-loan state or sequence bound")
    token = [STATES[initial["state"]]]
    for step in steps:
        if (not isinstance(step, dict) or set(step) != {"operation", "input"} or step["input"] != {}
                or not isinstance(step["operation"], str) or step["operation"] not in OPERATIONS):
            raise ValueError("unknown loan operation or undeclared input")
        token.append(OPERATIONS[step["operation"]])
    return "".join(token)


def _invoke(python, program, work, env, tokens):
    record = dafny._run([python, "-I", "-B", program.name, *tokens], work, env)
    lines = record["output"].splitlines()
    if (record["exit"] or record["timed_out"] or record["truncated"] or len(lines) != len(tokens)
            or any(len(line) != len(token) - 1 or any(letter not in NAMES for letter in line)
                   for line, token in zip(lines, tokens, strict=True))):
        raise ValueError("Dafny library-loan executable returned an incomplete observation sequence")
    return lines, record


def prepare(source: Path, work: Path, tools: dict[str, Path]):
    report = {
        "status": "ERROR", "method": "Dafny deductive verification via Boogie and Z3",
        "law_ids": ["LOAN-01", "LOAN-02", "LOAN-03"], "versions": {}, "checks": {},
        "tool_identities": {}, "build_seconds": None, "source_hashes": {},
        "assumptions": ["One synthetic copy, three states and three deterministic operations."],
        "limitations": ["The source proofs rely on the pinned compiler and solver. The bridge is tested separately."],
        "integration_notes": ["The compiled Dafny driver reports one state after every ordered operation."],
        "effort": {},
    }
    try:
        work = Path(work).resolve()
        work.mkdir(parents=True, exist_ok=True)
        if any(work.iterdir()):
            raise ValueError("library-loan verification requires an empty work directory")
        sources = {}
        for name, pin in PINS.items():
            path = Path(source) / name
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 8192:
                raise ValueError(f"missing or unsupported Dafny loan source: {name}")
            sources[name] = path.read_bytes()
            report["source_hashes"][name] = dafny._sha(sources[name])
            if report["source_hashes"][name] != pin:
                raise ValueError(f"unapproved Dafny loan source: {name}")
        compiler, solver, python, env = _bundled_tools(work, tools, report)
        model, laws, driver = (sources[k] for k in ("Model.dfy", "Laws.dfy", "Driver.dfy"))
        if model.count(ILLEGAL_FROM) != 1:
            raise ValueError("illegal checkout control must identify exactly one branch")
        flags = ["--cores", "1", "--solver-path", solver, "--verification-time-limit", "10", "--log-format", "text"]
        path = work / "LibraryLoan.dfy"
        for name, variant in (("valid", model), ("negative", model.replace(ILLEGAL_FROM, ILLEGAL_TO)),
                              ("restored", model), ("refactor", sources["Refactor.dfy"])):
            combined = b"\n".join((variant, laws, driver))
            path.write_bytes(combined)
            check = dafny._run([compiler, "verify", *flags, path.name], work, env)
            check.update(status=_outcome(check, name == "negative"), model_sha256=dafny._sha(variant),
                         laws_sha256=dafny._sha(laws), driver_sha256=dafny._sha(driver),
                         source_sha256=dafny._sha(combined))
            report["checks"][name] = check
            if check["status"] != ("REJECTED" if name == "negative" else "PASS"):
                report.update(status="FAIL" if check["status"] == "FAIL" else "ERROR",
                              reason=f"Dafny library-loan {name} check did not meet its expected outcome")
                return report, None
        path.write_bytes(b"\n".join((model, laws, driver)))
        build = dafny._run([compiler, "build", "--target", "py", *flags, path.name], work, env)
        report["build"], report["build_seconds"] = build, build["seconds"]
        program = work / "LibraryLoan-py"
        if _outcome(build, False) != "PASS" or not (program / "__main__.py").is_file():
            raise ValueError("Dafny failed to verify and build the library-loan executable")
        built = dafny._artifact_hashes(program)
        build.update(artifact_hashes=dict(built), source_sha256=dafny._file_hash(path))
        probes = ["Ar", "Ac", "At", "Hr", "Hc", "Ht", "Or", "Oc", "Ot", "Arct", "Acrt", "Otcr"]
        wanted = ["H", "A", "A", "H", "O", "H", "O", "O", "A", "HOA", "AHH", "AAH"]
        observed, report["bridge_check"] = _invoke(python, program, work, env, probes)
        if observed != wanted:
            raise ValueError("Dafny loan bridge disagrees with the nine transition goldens or mixed sequences")

        def oracle(cases):
            if not 1 <= len(cases) <= 1000:
                raise ValueError("Dafny loan bridge accepts 1–1000 scenarios per batch")
            if dafny._artifact_hashes(program) != built:
                raise ValueError("Dafny loan executable differs from the verified build")
            lines, _ = _invoke(python, program, work, env, [_encode(case) for case in cases])
            return [[{"state": NAMES[code]} for code in line] for line in lines]

        report["status"] = "VERIFIED"
        return report, oracle
    except FileNotFoundError as error:
        report.update(status="UNAVAILABLE", reason=str(error))
    except (OSError, ValueError) as error:
        report["reason"] = str(error)
    return report, None
