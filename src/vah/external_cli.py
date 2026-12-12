"""Command interface for explicitly trusted, local JSON applications."""

import json
import shlex
from pathlib import Path

from . import enroll, external


def add_commands(commands, repeat, doctor):
    init = commands.add_parser("init", help="Copy a standalone app and reviewed cases into an empty folder",
                               description="Copy app.py and rulepin.json. No registry access or code execution.",
                               epilog="For a new rule, choose your own rule and adapter IDs. Review both files, "
                                      "then use register and verify with --registry outside the app.")
    init.add_argument("directory", type=Path, nargs="?", default=Path("."))
    init.add_argument("--example", choices=enroll.EXAMPLES, default="refunds")
    register = commands.add_parser("register", help="Pin reviewed project and Python file in an operator registry")
    register.add_argument("script", type=Path, help="Self-contained local Python file you trust")
    update = register.add_mutually_exclusive_group()
    update.add_argument("--replace", action="store_true", help="Update the script only, keeping the rule pinned")
    update.add_argument("--approve-rule", action="store_true", help="Update the rule only, keeping the script pinned")
    verify = commands.add_parser("verify", help="Check an external JSON application against its reviewed cases",
                                 description="Use verify for enrolled apps. Use run for the cancellation fixture.",
                                 epilog="Exit 0 means all matched. Exit 1 means a mismatch, including an exact "
                                        "replay of a failure. Exit 2 means the check could not establish a result.")
    verify.add_argument("--redact", action="store_true", help="Keep counts only and disable exact replay")
    compare = commands.add_parser("compare-refunds", help="Compare selected references with the enrolled refund app")
    compare.add_argument("--tools", type=Path, help="Pinned local verifier paths")
    from .engine_registry import ENGINES
    engines = compare.add_mutually_exclusive_group()
    engines.add_argument("--engine", action="append", choices=ENGINES, help="Repeat to select engines (default python)")
    engines.add_argument("--all", action="store_true", help="Require all four engines")
    for command in (verify, compare):
        command.add_argument("--runs-dir", type=Path, default=Path("runs"))
    for command in (register, verify, compare, repeat, doctor):
        command.add_argument("--project", type=Path, help="External manifest file (default rulepin.json for register, verify and compare-refunds)")
        command.add_argument("--registry", type=Path, help="Trusted file outside the candidate checkout")


def _preview(value, pointer):
    """Show one bounded JSON value at the first difference, escaping terminal controls."""
    for token in pointer.split("/")[1:]:
        key = token.replace("~1", "/").replace("~0", "~")
        try:
            value = value[int(key)] if isinstance(value, list) else value[key]
        except (KeyError, IndexError):
            return "<missing>"
    return _short(value)


def _short(value):
    text = json.dumps(value, ensure_ascii=True, sort_keys=True)
    return text if len(text) <= 100 else text[:97] + "..."


def dispatch(args, prog):
    from .doctor import check_install
    project = args.project or enroll.DEFAULT_PROJECT
    registry = args.registry or enroll.default_registry()
    if getattr(args, "contract", None) or getattr(args, "redact_field", None):
        raise ValueError("use --project alone for external replay or preflight. Use verify --redact for summaries.")
    check_install(project, describe=args.command == "doctor")
    if args.command == "register":
        key, pins = enroll.register(project, registry, args.script, replace=args.replace, approve_rule=args.approve_rule)
        print(f"Registered {key} in {registry}\nProject SHA-256 {pins['project_sha256']}\nApp SHA-256 {pins['sha256']}")
        return 0
    if args.command == "doctor":
        if args.tools or args.engine or args.workflow != "cancellation":
            raise ValueError("run tool preflight separately from doctor --project")
        pack = external.inspect_project(project, registry)
        pins = external.load_registry(registry)["adapters"][pack["adapter"]]
        print(f"Registered application {pins['script']} · SHA-256 {pins['sha256']}")
        print(f"Reviewed project SHA-256 {pins['project_sha256']}")
        print(f"External project {pack['rule']} · {len(pack['cases'])} cases · project and app pins match. No code ran.")
        return 0
    if args.command == "compare-refunds":
        from .refunds import compare
        from .engine_registry import ENGINES, read_tools
        engines = ENGINES if args.all else tuple(dict.fromkeys(args.engine or ["python"]))
        card, path = compare(project, registry, args.runs_dir, engines, read_tools(args.tools))
        for engine, row in card["engines"].items():
            print(f"{engine} · proof {row['proof']} · reviewed cases {row['examples']} · target {row['target']}")
        print(f"External verification run: {card['application_run']}")
        print(f"Scorecard: {path}")
        return card["exit_code"]
    if args.command == "replay":
        report, path = external.replay(project, registry, args.runs_dir, args.run_id, args.case_id)
        print("Exact observation reproduced." if report["reproduced"] else "Observation changed.")
    else:
        report, path = external.verify(project, registry, args.runs_dir, redact=args.redact)
    counts = report["counts"]
    print(f"{report['run_id']} · {report['rule']} · target {report['conformance']} · "
          f"{counts['completed']}/{counts['required']} cases completed · {counts['mismatched_cases']} mismatched")
    if report.get("redaction"):
        print("Redacted summary only. Replay disabled.")
    else:
        for case in report["cases"]:
            if case["status"] == "FAIL":
                command = [prog, "replay", "--project", str(project), "--registry", str(registry),
                           "--runs-dir", str(args.runs_dir), "--run", report["run_id"], "--case", case["id"]]
                pointer = case["difference"]
                print(f"First mismatch: {case['id']} at {_short(pointer)} · "
                      f"expected {_preview(case['expected'], pointer)}, observed {_preview(case['actual'], pointer)}")
                if args.command == "verify":
                    print(shlex.join(command))
                break
    print(f"Evidence: {path}")
    return report["exit_code"]
