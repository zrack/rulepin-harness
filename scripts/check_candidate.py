"""Qualify an installed RulePin wheel from a disposable directory, offline."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
from tempfile import TemporaryDirectory

ENGINES = {"python", "bend", "dafny", "lean"}
CONTROL = {"valid": "PASS", "negative": "REJECTED", "restored": "PASS", "refactor": "PASS"}


def require(condition, message):
    if not condition:
        raise SystemExit(f"FAIL · {message}")


def run(cwd, command, *args, code=0, contains="", binary="rulepin"):
    executable = Path(sysconfig.get_path("scripts")) / binary
    env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "PYTHONHOME"}}
    result = subprocess.run([executable, command, *args], cwd=cwd, env=env, capture_output=True,
                            text=True, timeout=600)
    require(result.returncode == code and contains in result.stdout + result.stderr
            and "Traceback" not in result.stderr, f"{command} expected exit {code}, got {result.returncode}")
    return result.stdout


def artifact(directory, name):
    manifest = json.loads((directory / "manifest.json").read_bytes())
    data = (directory / name).read_bytes()
    require(hashlib.sha256(data).hexdigest() == manifest["artifacts"][name], "receipt digest mismatch")
    require(directory.name == manifest["run_id"], "manifest run ID mismatch")
    return json.loads(data)


def receipt(directory, name):
    files = list(directory.glob(f"*/{name}"))
    require(len(files) == 1, "expected a single new receipt")
    record = artifact(files[0].parent, name)
    require(files[0].parent.name == record["run_id"], "run ID mismatch")
    return record


def compare(cwd, registry, tools, broken):
    folder = "bad-model-check" if broken else "model-check"
    options = ("--all", "--tools", tools) if tools else ("--engine", "python")
    run(cwd, "compare-refunds", "--registry", registry, "--runs-dir", folder, *options, code=int(broken))
    card = receipt(cwd / folder, "scorecard.json")
    require(set(card["engines"]) == (ENGINES if tools else {"python"}), "missing refund engine")
    app = receipt(cwd / folder, "run.json")
    require(app["run_id"] == card["application_run"] and card["cases"] == len(app["cases"]), "refund binding")
    failed = [case["id"] for case in app["cases"] if case["status"] == "FAIL"]
    require(("over-refund" in failed) == broken and bool(failed) == broken, "refund control")
    for engine, row in card["engines"].items():
        require(row["examples"] == "PASS" and row["target"] == ("FAIL" if broken else "PASS"),
                f"{engine} refund verdict")
        require(row["failed"] == failed, f"{engine} refund case disagreement")
        if engine != "python":
            data = artifact(cwd / folder / card["run_id"], f"{engine}/proof.json")
            require(row["proof"] == data["status"] == "VERIFIED" and all(
                data["checks"][k]["status"] == v for k, v in CONTROL.items()), f"{engine} proof controls")
        else:
            require(row["proof"] == "NOT_CONFIGURED", "Python should have no formal proof")


def example(root, tools, name, case, before, after):
    cwd = root / name
    registry = root / "operator" / "registry.json"
    run(root, "init", name, "--example", name)
    app, project = cwd / "app.py", cwd / "rulepin.json"
    original, reviewed = app.read_text(), project.read_bytes()
    flags = ("--registry", registry)
    run(cwd, "verify", *flags, code=2)
    run(cwd, "register", "app.py", *flags)
    run(cwd, "doctor", "--project", project, *flags)
    run(cwd, "verify", *flags, contains="target PASS", binary="vah")
    if name == "refunds":
        compare(cwd, registry, tools, False)

    changed = json.loads(reviewed)
    changed["cases"][0]["expected"] = {"wrong": True}
    project.write_text(json.dumps(changed))
    run(cwd, "verify", *flags, code=2, contains="project differs")
    run(cwd, "register", "app.py", "--replace", *flags, code=2, contains="--approve-rule")
    project.write_bytes(reviewed)

    require(original.count(before) == 1, f"{name} mutation no longer applies")
    app.write_text(original.replace(before, after))
    run(cwd, "verify", *flags, code=2, contains="application differs")
    run(cwd, "register", "app.py", "--replace", *flags)
    run(cwd, "verify", *flags, "--runs-dir", "broken", code=1)
    failed = receipt(cwd / "broken", "run.json")
    require(any(r["id"] == case and r["status"] == "FAIL" for r in failed["cases"]), f"{name} regression")
    replay = ("--project", project, *flags, "--case", case)
    run(cwd, "replay", *replay, "--runs-dir", "broken", "--run", failed["run_id"], code=1,
        contains="Exact observation reproduced.")
    run(cwd, "verify", *flags, "--runs-dir", "hidden", "--redact", code=1)
    summary = receipt(cwd / "hidden", "run.json")
    require(summary["redaction"]["replayable"] is False and not summary.get("cases")
            and case not in json.dumps(summary), f"{name} redaction")
    run(cwd, "replay", *replay, "--runs-dir", "hidden", "--run", summary["run_id"], code=2, contains="redacted")
    if name == "refunds":
        compare(cwd, registry, tools, True)
    app.write_text(original)
    run(cwd, "register", "app.py", "--replace", *flags)
    run(cwd, "verify", *flags, contains="target PASS")
    run(cwd, "replay", *replay, "--runs-dir", "broken", "--run", failed["run_id"], code=2, contains="identity")
    print(f"PASS · {name} · pins, regression, replay, redaction and repair", flush=True)


def matrix(root, tools, workflow, case, total):
    run(root, "matrix", "--workflow", workflow, "--count", "100", "--runs-dir", workflow, "--tools", tools)
    card = receipt(root / workflow, "scorecard.json")
    require(card["expanded_acceptance"] and set(card["engines"]) == ENGINES, f"{workflow} acceptance")
    for engine, row in card["engines"].items():
        require(row["passed"] and row["target"]["correct"]["completed"] == total
                and row["target"]["correct"]["conformance"] == "PASS", f"{workflow} {engine} coverage")
        run(root, "matrix-replay", "--run", card["run_id"], "--engine", engine, "--variant", "M2",
            "--case", case, "--runs-dir", workflow, "--tools", tools, contains="Observed target conformance: FAIL")
    print(f"PASS · {workflow} · {total} cases per engine and four independent M2 replays", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tools", type=Path, help="Require pinned formal tools plus both loopback matrices")
    args = parser.parse_args()
    tools = args.tools.resolve() if args.tools else None
    require(sys.prefix != sys.base_prefix, "run with the virtual environment containing the wheel")
    with TemporaryDirectory(prefix="rulepin candidate ") as directory:
        root = Path(directory)
        example(root, tools, "refunds", "over-refund", "elif cents > remaining:", "elif cents > paid:")
        example(root, tools, "reservations", "wrong-owner", "elif owner != user:", "elif owner is None:")
        print("PASS · refund comparison · " + ("four engines and proof controls" if tools else "Python only"))
        if tools:
            matrix(root, tools, "cancellation", "cancel-completed", 104)
            matrix(root, tools, "library-loan", "checkout-then-reserve", 106)
        else:
            print("SKIP · formal verification and loopback matrices (supply --tools)")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        raise SystemExit(f"FAIL · unable to check installed candidate ({type(error).__name__})") from None
