import argparse
import json
import shlex
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path


def _add_workflow_commands(commands):
    from .engine_registry import ENGINES
    from .target import VARIANTS
    from .workflow_profiles import NAMES

    doctor = commands.add_parser("doctor", help="Check the active RulePin install, contract, tools and loopback")
    doctor.add_argument("--engine", choices=ENGINES, action="append", help="Require an engine (repeatable, default: python)")
    validate = commands.add_parser("validate", help="Validate the contract and its golden cases")
    run = commands.add_parser("run", help="Compare the enrolled local fixture with the Python oracle")
    repeat = commands.add_parser("replay", help="Repeat a saved case on its pinned local fixture")
    for command in (doctor, validate, run, repeat):
        command.add_argument("--contract", type=Path, help="Use a local manifest for the workflow.cancel profile")
    for command in (run, repeat):
        command.add_argument("--runs-dir", type=Path, default=Path("runs"), help="Local evidence directory")
    run.add_argument("--target", choices=["local-demo"], default="local-demo")
    run.add_argument("--variant", choices=VARIANTS, default="correct", help="Bundled synthetic fixture variant")
    repeat.add_argument("--run", required=True, dest="run_id")
    repeat.add_argument("--case", required=True, dest="case_id")
    from .external_cli import add_commands
    add_commands(commands, repeat, doctor)
    matrix = commands.add_parser("matrix", help="Verify model proofs and compare engines on identical cases")
    rerun = commands.add_parser("matrix-replay", help="Recheck an engine and replay a saved failure on the normal target or a mutant")
    for command in (run, repeat, matrix):
        command.add_argument("--redact-field", choices=["state"],
                             help="Protect state by retaining only a summary, without replay inputs")
    for command in (doctor, matrix):
        command.add_argument("--workflow", choices=NAMES, default="cancellation", help="Enrolled behavioral workflow")
    for command in (doctor, matrix, rerun):
        command.add_argument("--tools", type=Path, help="JSON map of trusted local tool names to absolute paths")
    for command in (matrix, rerun):
        command.add_argument("--runs-dir", type=Path, default=Path("runs"))
    matrix.add_argument("--engine", choices=ENGINES, action="append", help="Select an engine (repeatable)")
    matrix.add_argument("--count", type=int, default=100, help="Generated cases in addition to the workflow goldens")
    matrix.add_argument("--seed", type=int, default=20261127)
    rerun.add_argument("--engine", choices=ENGINES, required=True)
    rerun.add_argument("--variant", choices=VARIANTS, required=True)
    rerun.add_argument("--run", required=True, dest="run_id")
    rerun.add_argument("--case", required=True, dest="case_id")


def _print_matrix_row(prog, args, directory, engine, row):
    normal = row.get("target", {}).get("correct", {})
    experiment = "PASS" if row["passed"] else "FAIL" if row["integration"] == "COMPLETE" else "INCOMPLETE"
    print(f"{engine}: proof {row['proof']} · experiment {experiment} · execution {row['integration']} · "
          f"normal target {normal.get('conformance', 'NOT_RUN')}")
    failure = normal.get("first_failure")
    if args.redact_field or not failure:
        return
    laws = ", ".join(failure["law_ids"]) or "model mismatch"
    print(f"  {failure['case']} · step {failure['step']} · {laws} · "
          f"expected {failure['expected']}, observed {failure['actual']}")
    print(f"  Evidence: {directory / engine / 'correct.json'}")
    command = [prog, "matrix-replay", "--engine", engine, "--variant", "correct", "--run",
               directory.name, "--case", failure["case"], "--runs-dir", str(args.runs_dir)]
    if args.tools:
        command.extend(["--tools", str(args.tools)])
    print(f"  {shlex.join(command)}")


def main() -> int:
    from .drift import WORKFLOWS

    prog = "rulepin" if Path(sys.argv[0]).stem == "rulepin" else "vah"
    parser = argparse.ArgumentParser(prog=prog, description="RulePin Harness (Verified Application Harness)",
                                     epilog="External app: init, review files, register, verify, replay. "
                                            "Place --registry FILE after the command on register, verify, "
                                            "compare-refunds, doctor or replay. Use run for the built-in fixture.")
    parser.add_argument("--version", action="version",
                        version=f"%(prog)s {version('verified-application-harness')}")
    commands = parser.add_subparsers(dest="command")
    # A working-tree repair may have broken the runner or removed an oracle.
    # The source comparison must still run without importing those modules.
    if sys.argv[1:2] != ["drift"]:
        _add_workflow_commands(commands)
    drift = commands.add_parser("drift", help="Compare approved behavioral sources with a local Git checkout")
    drift.add_argument("--repo", type=Path, default=Path("."), help="Harness repository (default: current directory)")
    drift.add_argument("--baseline", required=True, help="Reviewed Git commit or ref to compare against")
    drift.add_argument("--workflow", choices=WORKFLOWS, action="append", help="Limit the diff to a workflow (repeatable)")
    drift.add_argument("--json", action="store_true", help="Print the machine-readable change report")
    args = parser.parse_args()
    if args.command is None:
        parser.print_help()
        return 0
    try:
        if args.command == "drift":
            from .drift import compare_drift, format_drift
            report = compare_drift(args.repo, args.baseline, tuple(dict.fromkeys(args.workflow or WORKFLOWS)))
            print(json.dumps(report, indent=2) if args.json else format_drift(report))
            return 1 if report["changes"] else 0
        from .doctor import cancellation_contract, check_install, diagnose
        if args.command == "init":
            from .enroll import initialize
            check_install()
            initialize(args.directory, args.example)
            print(f"Created {args.example} in {args.directory}. Review app.py and rulepin.json in that directory.")
            print("These commands use ~/.config/rulepin/registry.json. To use your own file, "
                  "append --registry PATH to both register and verify.")
            print(f"cd {shlex.quote(str(args.directory.resolve()))}\n{prog} register app.py\n{prog} verify")
            return 0
        if args.command in ("verify", "register", "compare-refunds") or getattr(args, "project", None):
            from .external_cli import dispatch
            return dispatch(args, prog)
        if getattr(args, "registry", None):
            raise ValueError("supply --project rulepin.json when using --registry")
        if args.command == "doctor":
            diagnose(args.workflow, args.contract, args.tools, tuple(dict.fromkeys(args.engine or ["python"])))
            return 0
        if args.command in ("validate", "run", "matrix", "replay", "matrix-replay"):
            check_install(getattr(args, "contract", None))
        if args.command in ("matrix", "matrix-replay"):
            from .engine_registry import ENGINES, read_tools
            from .redaction import evidence_policy
            from .workflow_matrix import replay_matrix, run_matrix
            tools = read_tools(args.tools)
            if args.command == "matrix":
                selected = tuple(dict.fromkeys(args.engine or ENGINES))
                with evidence_policy(args.redact_field):
                    card, directory = run_matrix(args.runs_dir, tools, selected, args.count, args.seed, workflow=args.workflow)
                for engine, row in card["engines"].items():
                    _print_matrix_row(prog, args, directory, engine, row)
                if args.redact_field:
                    print(f"Redacted summary: {directory / 'scorecard.json'}")
                else:
                    print(f"Scorecard: {directory / 'scorecard.md'}")
                return 0 if card["selected_passed"] else 2
            result = replay_matrix(args.runs_dir, args.run_id, args.engine, args.variant, args.case_id, tools)
            print(f"{args.engine} {args.variant} {args.case_id}: "
                  f"{'reproduced' if result['reproduced'] else 'did not reproduce'}")
            print(f"Observed target conformance: {result['trial']['conformance']}")
            trial = result["trial"]
            if trial.get("integration") == "ERROR":
                print(f"Execution ERROR: {trial.get('error', 'incomplete target execution')}", file=sys.stderr)
            if result.get("migration"):
                print("Replayed v0.1.0 evidence using the CANCELED state spelling.")
            return 0 if result["reproduced"] else 2
        from .redaction import evidence_policy
        from .runner import execute, replay
        contract = cancellation_contract(args.contract)
        if args.command == "validate":
            print(f"Valid {contract.manifest['id']} {contract.manifest['version']} · "
                  f"{len(contract.examples)} golden cases · {contract.digest}")
            return 0
        with evidence_policy(args.redact_field):
            if args.command == "run":
                report, path = execute(contract, args.variant, args.runs_dir)
            else:
                report, path = replay(contract, args.runs_dir, args.run_id, args.case_id)
    except subprocess.SubprocessError:
        print("INCONCLUSIVE: verifier failed or timed out. Check tool availability and retry.", file=sys.stderr)
        return 2
    except (ValueError, OSError, RuntimeError) as exc:
        detail = "details withheld by the evidence policy" if (getattr(args, "redact_field", None) or getattr(args, "redact", False)) else str(exc)
        print(f"INCONCLUSIVE: {detail}", file=sys.stderr)
        return 2

    counts = report["counts"]
    print(f"{report['run_id']} · target {report['conformance']} · proof {report['proof']['status']} · "
          f"execution {report['integration']} · {counts['completed']}/{counts['required']} cases · "
          f"{counts['mismatched_cases']} mismatched")
    if args.redact_field:
        print(f"Redacted summary: {path}")
        return report["exit_code"]
    if (report["replay_of"] or {}).get("migration"):
        print("Replayed v0.1.0 evidence using the CANCELED state spelling.")
    for case in report["cases"]:
        for row in case["observations"]:
            diff = row["diff"]
            if diff:
                label = ",".join(diff["law_ids"]) or "state drift"
                print(f"{case['scenario']['scenario_id']} step {row['step']} {label}: "
                      f"expected {diff['expected']}, observed {diff['actual']}")
    if "error" in report:
        print(report["error"], file=sys.stderr)
    if report["exit_code"] == 3:
        print("The conventional run cannot satisfy the required model verdict.", file=sys.stderr)
    print(f"Evidence: {path}")
    return report["exit_code"]
