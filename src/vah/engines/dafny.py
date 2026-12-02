"""Dafny 4.11.0 profile for the four approved workflow.cancel laws."""

import hashlib
import os
from pathlib import Path
import platform
import re
import signal
import subprocess
import sys
import time
import zipfile

from ..contracts import canonical_state

DAFNY_VERSION = "4.11.0+fcb2042d6d043a2634f0854338c08feeaaaf4ae2"
Z3_VERSION = "Z3 version 4.12.1 - 64 bit"
PYTHON_VERSION = "Python 3.12.16"
RELEASE_URL = "https://github.com/dafny-lang/dafny/releases/download/v4.11.0/"
ASSETS = {
    ("Darwin", "arm64"): ("dafny-4.11.0-arm64-macos-13.zip",
                         "c90c75e7d5db9c6ccbb7127840dfe43f0ac938b039a7ebed146d8ead383a572f"),
    ("Darwin", "x86_64"): ("dafny-4.11.0-x64-macos-13.zip",
                          "5fc0de946c5b2fad33f16bd22a5b06f4fd0dfa7f6d770284237e3f1f3ca9f73d"),
    ("Linux", "x86_64"): ("dafny-4.11.0-x64-ubuntu-22.04.zip",
                         "a46a9ff7cdd720f7955854c78e95df13f4cfe6b80691b05f8654fe19e8267179"),
}
# This finite profile accepts only the independently inspected source bytes.
# Even a new attribute, assumption, include, or compiler option needs a new profile.
PINS = {
    "Model.dfy": "e225bc4125619681887a13bf439d0e0875cdec9e7a937ca1653cefd3ce1b305a",
    "Laws.dfy": "602a91dc2022a065f60bf874004ac373b40449dcd645e5f1380c995e814e00b0",
    "Driver.dfy": "4b22c85c62d9c619fb1589e5b3336166c48aafec3f91f34a5476d114b27b7d94",
    "Refactor.dfy": "fde95858f3f61c4b9e5d2b09f1c724c634382135200586b45ff4b6c71994bdfb",
}
SYMBOLS = {"Cancel01", "Cancel02", "Cancel03", "Cancel04", "Main"}
STATE_CODES = {"QUEUED": "Q", "RUNNING": "R", "CANCELED": "X", "COMPLETED": "D"}
STATES = {code: state for state, code in STATE_CODES.items()}


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _artifact_hashes(root):
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Dafny artifact directory is absent or replaced")
    hashes = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError("Dafny artifact contains an unexpected file type")
        if path.is_file():
            hashes[path.relative_to(root).as_posix()] = _file_hash(path)
    return hashes


def _check_distribution(dafny, z3, archive_path):
    asset = ASSETS.get((platform.system(), platform.machine()))
    if asset is None:
        raise FileNotFoundError("no pinned Dafny release asset for this platform")
    filename, digest = asset
    archive_path = Path(archive_path) if archive_path else dafny.parent.parent / filename
    if not archive_path.is_file():
        raise FileNotFoundError(f"keep {filename} beside the extracted dafny directory or supply dafny_archive")
    if _file_hash(archive_path) != digest:
        raise ValueError("Dafny release archive differs from its pinned GitHub digest")
    if z3 != dafny.parent / "z3" / "bin" / "z3-4.12.1" or dafny.name != "dafny":
        raise ValueError("this profile requires the archive's Dafny executable and bundled Z3 4.12.1")
    with zipfile.ZipFile(archive_path) as archive:
        expected = {
            entry.filename.removeprefix("dafny/"): _sha(archive.read(entry))
            for entry in archive.infolist() if not entry.is_dir()
        }
    actual = _artifact_hashes(dafny.parent)
    if actual != expected:
        raise ValueError("Dafny distribution differs from its pinned release archive")
    return {"file": filename, "sha256": digest, "official_url": RELEASE_URL + filename,
            "verified_files": len(expected), "compiler_target": "py",
            "solver": {"version": "4.12.1", "sha256": actual["z3/bin/z3-4.12.1"]},
            "compiler_sha256": actual["DafnyCore.dll"], "boogie_sha256": actual["Boogie.ExecutionEngine.dll"]}


def _run(argv, cwd, env, timeout=40):
    argv = [str(word) for word in argv]
    start = time.monotonic()
    proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        output, _ = proc.communicate(timeout=timeout)
        timed_out = False
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        output, _ = proc.communicate()
        timed_out = True
    return {
        "command": argv, "exit": proc.returncode, "seconds": round(time.monotonic() - start, 4),
        "output": output[:32768].decode("utf-8", "replace"), "output_sha256": _sha(output),
        "timed_out": timed_out, "truncated": len(output) > 32768,
    }


def _proof_status(record, negative):
    if record["timed_out"] or record["truncated"]:
        return "ERROR"
    output = record["output"]
    summaries = re.findall(r"^Dafny program verifier finished with (\d+) verified, (\d+) errors?$",
                           output, re.MULTILINE)
    matches = re.findall(r"^Results for (\w+) \(correctness\)\n  Overall outcome: (\w+)$",
                         output, re.MULTILINE)
    if len(matches) != len(SYMBOLS) or set(dict(matches)) != SYMBOLS:
        return "ERROR"
    outcomes = dict(matches)
    if record["exit"] == 0 and summaries == [("5", "0")] and set(outcomes.values()) == {"Correct"}:
        return "FAIL" if negative else "PASS"
    if (record["exit"] == 4 and summaries == [("4", "1")] and outcomes["Cancel03"] == "Errors"
            and all(outcomes[name] == "Correct" for name in SYMBOLS - {"Cancel03"})
            and "this is the postcondition that could not be proved" in output):
        return "REJECTED" if negative else "FAIL"
    return "FAIL" if "a postcondition could not be proved" in output else "ERROR"


def _model_input(case):
    initial = case["initial_state"]
    state = canonical_state(initial["state"]) if set(initial) == {"state"} else None
    steps = case["steps"]
    if (state not in STATE_CODES
            or not isinstance(steps, list) or not 1 <= len(steps) <= 10
            or any(step != {"operation": "cancel", "input": {}} for step in steps)):
        raise ValueError("unsupported Dafny oracle scenario")
    return STATE_CODES[state] + "+" * len(steps)


def _invoke(python, program, work, env, cases):
    if not 1 <= len(cases) <= 1000:
        raise ValueError("Dafny bridge expects between 1 and 1000 scenarios")
    tokens = [_model_input(case) for case in cases]
    execution = _run([python, "-I", "-B", program.name, *tokens], work, env)
    lines = execution["output"].splitlines()
    if (execution["exit"] != 0 or execution["truncated"] or execution["timed_out"]
            or len(lines) != len(tokens)
            or any(len(line) != len(token) - 1 or any(code not in STATES for code in line)
                   for line, token in zip(lines, tokens, strict=True))):
        raise ValueError("Dafny executable returned incomplete or malformed model observations")
    return [[{"state": STATES[letter]} for letter in line] for line in lines], execution


def prepare(source: Path, work: Path, tools: dict[str, Path]):
    """Verify the fixed model, reject its mutant, build, and return its batch oracle."""
    report = {
        "status": "ERROR", "method": "Dafny deductive verification via Boogie and Z3",
        "versions": {}, "checks": {}, "build_seconds": None, "source_hashes": {},
        "effort": {},
        "assumptions": ["Trusted official Dafny/Boogie toolchain, Z3 solver and CPython interpreter.",
                        "Pure four-state model with a single cancel operation."],
        "integration_notes": ["Dafny 4.11.0 Python backend; one subprocess for the scenario batch.",
                              "Proof counts identify four laws and the bounds-checked wire driver."],
        "limitations": ["Proof covers the source model. Compiler, solver and protocol translation remain trusted.",
                        "Source pins require review for any change to this fixed profile."],
    }
    try:
        source, work = Path(source), Path(work).resolve()
        work.mkdir(parents=True, exist_ok=True)
        if any(work.iterdir()):
            raise ValueError("Dafny needs an empty per-engine work directory")
        sources = {}
        for name, expected in PINS.items():
            path = source / name
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 8192:
                raise ValueError(f"missing or unsupported Dafny source: {name}")
            content = path.read_bytes()
            report["source_hashes"][name] = _sha(content)
            if report["source_hashes"][name] != expected:
                raise ValueError(f"unapproved Dafny source or proof obligation: {name}")
            sources[name] = content

        configured = {"dafny": tools.get("dafny"), "z3": tools.get("z3"),
                      "python": tools.get("python", sys.executable)}
        for name, path in configured.items():
            if not path or not Path(path).is_file() or not os.access(path, os.X_OK):
                report.update(status="UNAVAILABLE", reason=f"missing configured executable: {name}")
                return report, None
        dafny, z3, python = (Path(configured[name]).resolve() for name in ("dafny", "z3", "python"))
        try:
            report["toolchain_package"] = _check_distribution(dafny, z3, tools.get("dafny_archive"))
        except FileNotFoundError as error:
            report.update(status="UNAVAILABLE", reason=str(error))
            return report, None
        bin_dir = work / "bin"
        bin_dir.mkdir()
        (bin_dir / "python3").symlink_to(python)
        env = {"PATH": f"{bin_dir}{os.pathsep}{os.defpath}", "LANG": "C", "LC_ALL": "C",
               "PYTHONNOUSERSITE": "1", "PYTHONPYCACHEPREFIX": str(work / "pycache")}
        for name, exe, flag, pin in (("dafny", dafny, "--version", DAFNY_VERSION),
                                     ("z3", z3, "-version", Z3_VERSION),
                                     ("python", python, "--version", PYTHON_VERSION)):
            info = _run([exe, flag], work, env, timeout=10)
            actual = info["output"].strip()
            report["versions"][name] = actual
            report.setdefault("tool_identities", {})[name] = {
                "command": info["command"], "exit": info["exit"], "sha256": _file_hash(exe)
            }
            if info["exit"] or actual != pin:
                report.update(status="UNAVAILABLE", reason=f"{name} requires {pin}, observed {actual}")
                return report, None

        model, laws, driver = (sources[name] for name in ("Model.dfy", "Laws.dfy", "Driver.dfy"))
        before, after = b"case Completed => Completed", b"case Completed => Canceled"
        if model.count(before) != 1:
            raise ValueError("Dafny negative control no longer identifies one transition")
        variants = (("valid", model), ("negative", model.replace(before, after)),
                    ("restored", model), ("refactor", sources["Refactor.dfy"]))
        flags = ["--cores", "1", "--solver-path", z3, "--verification-time-limit", "10", "--log-format", "text"]
        path = work / "Workflow.dfy"
        for name, variant in variants:
            combined = b"\n".join([variant, laws, driver])
            path.write_bytes(combined)
            checked = _run([dafny, "verify", *flags, path.name], work, env)
            checked.update(status=_proof_status(checked, name == "negative"), source_sha256=_sha(combined),
                           model_sha256=_sha(variant), laws_sha256=_sha(laws), driver_sha256=_sha(driver))
            report["checks"][name] = checked
            if checked["status"] != ("REJECTED" if name == "negative" else "PASS"):
                report.update(status="FAIL" if checked["status"] == "FAIL" else "ERROR",
                              reason=f"Dafny {name} check did not meet its expected outcome")
                return report, None
        path.write_bytes(b"\n".join([model, laws, driver]))
        build = _run([dafny, "build", "--target", "py", *flags, path.name], work, env)
        report["build_seconds"] = build["seconds"]
        report["build"] = build
        program = work / "Workflow-py"
        if _proof_status(build, False) != "PASS" or not (program / "__main__.py").is_file():
            raise ValueError("Dafny build did not verify and produce the expected Python program")
        report["build"]["source_sha256"] = _sha(path.read_bytes())
        built_hashes = _artifact_hashes(program)
        report["build"]["artifact_hashes"] = dict(built_hashes)
        goldens = [{"initial_state": {"state": state},
                    "steps": [{"operation": "cancel", "input": {}}] * 2}
                   for state in ("QUEUED", "RUNNING", "CANCELED", "COMPLETED")]
        observed, bridge = _invoke(python, program, work, env, goldens)
        expected = ("CANCELED", "CANCELED", "CANCELED", "COMPLETED")
        if observed != [[{"state": value}] * 2 for value in expected]:
            raise ValueError("compiled Dafny bridge disagrees with the four-state golden table")
        report["bridge_check"] = bridge
        report["status"] = "VERIFIED"

        def oracle(cases):
            if _artifact_hashes(program) != built_hashes:
                raise ValueError("compiled Dafny oracle differs from its verified build")
            observations, _ = _invoke(python, program, work, env, cases)
            return observations

        return report, oracle
    except (OSError, ValueError) as error:
        report["reason"] = str(error)
        return report, None
