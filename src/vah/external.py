"""Compare explicitly enrolled local Python applications with reviewed JSON examples."""

from datetime import UTC, datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import UUID, uuid4

from .contracts import _parse
from .evidence import save_run
from .redaction import protects_state

MAX_FILE = 1024 * 1024
MAX_OBJECT = 65536
MAX_EVIDENCE = 4 * MAX_FILE
CASE_SECONDS = 5
RUN_SECONDS = 60
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}")
HASH = re.compile(r"[0-9a-f]{64}")


def _read(path, label, limit=MAX_FILE):
    try:
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"{label} must be a local regular file")
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
    except OSError:
        raise ValueError(f"cannot read {label}") from None
    if len(data) > limit:
        raise ValueError(f"{label} exceeds its byte limit")
    return data


def _id(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError("expected an alphanumeric ID with optional dots, hyphens or underscores (1–96 characters)")
    return value


def _fields(obj, keys, label):
    if not isinstance(obj, dict) or set(obj) != set(keys):
        raise ValueError(f"{label} requires exactly {', '.join(keys)}")


def _encode(obj):
    try:
        return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    except (ValueError, RecursionError):
        raise ValueError("expected finite UTF-8 JSON") from None


def _object(value):
    if not isinstance(value, dict):
        raise ValueError("case input, expected result and application output must each be one JSON object")
    # Bound nesting before recursive comparison and indentation for evidence.
    pending = [(value, 1)]
    while pending:
        obj, depth = pending.pop()
        if depth > 32:
            raise ValueError("case object nesting exceeds 32 levels")
        if isinstance(obj, (dict, list)):
            children = obj.values() if isinstance(obj, dict) else obj
            pending.extend((child, depth + 1) for child in children if isinstance(child, (dict, list)))
    data = _encode(value) + b"\n"
    if len(data) > MAX_OBJECT:
        raise ValueError("case object exceeds 64 KiB")
    return data


def _project(data):
    manifest = _parse(data, "external project")
    _fields(manifest, ("format", "rule", "adapter", "cases"), "external project")
    if manifest["format"] != "rulepin.external/1":
        raise ValueError("expected rulepin.external/1 project")
    _id(manifest["rule"])
    _id(manifest["adapter"])
    cases = manifest["cases"]
    if not isinstance(cases, list) or not 1 <= len(cases) <= 100:
        raise ValueError("supply between 1 and 100 reviewed cases")
    seen = set()
    for case in cases:
        _fields(case, ("id", "input", "expected"), "external case")
        if _id(case["id"]) in seen:
            raise ValueError("duplicate external case ID")
        seen.add(case["id"])
        _object(case["input"])
        _object(case["expected"])
    return manifest


def load_project(project: Path) -> dict:
    """Check the reviewed data format without opening the registry or adapter."""
    return _project(_read(project, "external project"))


def load_registry(registry: Path) -> dict:
    """Validate registry structure without opening any applications."""
    catalog = _parse(_read(registry, "trusted registry"), "trusted registry")
    _fields(catalog, ("format", "adapters"), "trusted registry")
    if catalog["format"] != "rulepin.registry/1" or not isinstance(catalog["adapters"], dict):
        raise ValueError("expected rulepin.registry/1 with an adapters object")
    for name, entry in catalog["adapters"].items():
        _id(name)
        _fields(entry, ("script", "sha256", "project_sha256"), "trusted adapter registration")
        for key in ("sha256", "project_sha256"):
            if not isinstance(entry[key], str) or not HASH.fullmatch(entry[key]):
                raise ValueError("registry requires lowercase SHA-256 pins")
        script = entry["script"]
        if (not isinstance(script, str) or "\0" in script or not Path(script).is_absolute()
                or Path(script).suffix != ".py"):
            raise ValueError("registry requires an absolute Python .py script path")
    return catalog


def separate_registry(registry, *inputs):
    """A candidate Git checkout cannot also own its operator registry."""
    destination = registry.resolve()
    for path in inputs:
        for root in path.resolve().parents:
            if (root / ".git").exists() and destination.is_relative_to(root):
                raise ValueError("keep the trusted registry outside the application repository")


def _resolve(project, registry):
    data = _read(project, "external project")
    manifest = _project(data)
    catalog = load_registry(registry)
    adapter = manifest["adapter"]
    if adapter not in catalog["adapters"]:
        raise ValueError("adapter is not enrolled in the trusted registry")
    entry = catalog["adapters"][adapter]
    if sha256(data).hexdigest() != entry["project_sha256"]:
        raise ValueError("project differs from the registered SHA-256 pin. Review the rule and examples.")
    separate_registry(registry, project, Path(entry["script"]))
    source = _read(Path(entry["script"]), "registered application")
    if sha256(source).hexdigest() != entry["sha256"]:
        raise ValueError("application differs from the registered SHA-256 pin. Review the adapter.")
    identity = {"rule": manifest["rule"], "adapter": adapter, "project_sha256": entry["project_sha256"],
                "script_sha256": entry["sha256"], "python": sys.version.split()[0],
                "runner_sha256": sha256(Path(__file__).read_bytes()).hexdigest()}
    return manifest, source, identity


def inspect_project(project: Path, registry: Path) -> dict:
    """Check the project and both trusted pins without executing application code."""
    return _resolve(project, registry)[0]


# These guardrails catch accidental I/O in trusted adapters. They cannot isolate
# hostile code. No executable, arguments or working directory come from a case.
_BOOTSTRAP = """
import resource, runpy, sys
limit = int(sys.argv.pop())
resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
def local_only(event, args):
    if event.startswith(("socket.", "subprocess.", "os.exec", "os.fork", "os.spawn",
                         "os.posix_spawn", "os.system")):
        raise PermissionError("local adapters cannot use network or child processes")
sys.addaudithook(local_only)
sys.argv = ["app.py"]
runpy.run_path("app.py", run_name="__main__")
"""


def _invoke(source, inputs, deadline):
    if os.name != "posix":
        raise ValueError("local Python adapters require a POSIX host with resource limits")
    with TemporaryDirectory(prefix="rulepin-") as directory:
        # Execute only bytes already checked against the trusted registry.
        root = Path(directory)
        (root / "app.py").write_bytes(source)
        with (root / "output").open("w+b") as output:
            timeout = min(CASE_SECONDS, deadline - monotonic())
            if timeout <= 0:
                raise ValueError("external verification exceeded the run time limit")
            try:
                result = subprocess.run(
                    [sys.executable, "-I", "-S", "-B", "-X", "utf8", "-c", _BOOTSTRAP, str(MAX_OBJECT + 1)],
                    cwd=root, env={}, input=_object(inputs), stdout=output, stderr=subprocess.DEVNULL,
                    timeout=timeout,
                )
            except subprocess.TimeoutExpired:
                raise ValueError("external application timed out") from None
            except OSError:
                raise ValueError("could not start the local Python adapter") from None
            output.seek(0)
            data = output.read(MAX_OBJECT + 1)
            if len(data) > MAX_OBJECT:
                raise ValueError("external application output exceeds 64 KiB")
            if result.returncode != 0:
                raise ValueError("external application exited unsuccessfully. Check the trusted adapter locally.")
    actual = _parse(data, "external application output")
    _object(actual)
    return actual


def _difference(expected, actual, pointer=""):
    """Return the first RFC 6901 JSON pointer, preserving type distinctions."""
    if type(expected) is not type(actual):
        return pointer
    if isinstance(expected, dict):
        for key in sorted(expected.keys() | actual.keys()):
            child = pointer + "/" + key.replace("~", "~0").replace("/", "~1")
            if key not in expected or key not in actual:
                return child
            diff = _difference(expected[key], actual[key], child)
            if diff is not None:
                return diff
    elif isinstance(expected, list):
        for i, (left, right) in enumerate(zip(expected, actual)):
            diff = _difference(left, right, f"{pointer}/{i}")
            if diff is not None:
                return diff
        if len(expected) != len(actual):
            return f"{pointer}/{min(len(expected), len(actual))}"
    elif expected != actual:
        return pointer
    return None


def _row(case, actual):
    diff = _difference(case["expected"], actual)
    return {**case, "actual": actual, "status": "FAIL" if diff is not None else "PASS", "difference": diff}


def _outcome(rows):
    failed = sum(row["status"] == "FAIL" for row in rows)
    return {"conformance": "FAIL" if failed else "PASS", "exit_code": int(bool(failed)),
            "counts": {"required": len(rows), "completed": len(rows), "mismatched_cases": failed}}


def _execute(cases, source, identity, runs_dir, *, redact=False, previous=None, original=None):
    start = datetime.now(UTC).isoformat()
    deadline = monotonic() + RUN_SECONDS
    try:
        rows = [_row(case, _invoke(source, case["input"], deadline)) for case in cases]
    except (OSError, RecursionError):
        raise ValueError("external execution failed. Check local storage and JSON depth.") from None
    report = {"format": 1, "kind": "rulepin.external-run/1", "run_id": str(uuid4()),
              "rule": identity["rule"], "identity": identity, "started_at": start,
              "finished_at": datetime.now(UTC).isoformat(), "proof": {"status": "NOT_CONFIGURED"},
              "integration": "COMPLETE", "replay_of": previous, "cases": rows, **_outcome(rows)}
    if original is not None:
        report["reproduced"] = _encode(original) == _encode(rows[0])
        if not report["reproduced"]:
            report["exit_code"] = 2
    if redact or protects_state():
        report["cases"] = []
        report["rule"] = "redacted"
        report["identity"] = {}
        report["replay_of"] = None
        report["redaction"] = {"fields": ["cases"], "replayable": False}
    try:
        if len(json.dumps(report, indent=2, allow_nan=False)) + 1 > MAX_EVIDENCE:
            raise ValueError("external evidence exceeds 4 MiB. Split the reviewed cases into smaller groups.")
        # Already summarized using the external schema. The conventional
        # cancellation summary does not know about external record types.
        if protects_state():
            from .redaction import evidence_policy
            with evidence_policy(None):
                return report, save_run(runs_dir, report)
        return report, save_run(runs_dir, report)
    except OSError:
        raise ValueError("could not save external evidence. Check the runs directory.") from None


def verify(project: Path, registry: Path, runs_dir: Path, *, redact=False) -> tuple[dict, Path]:
    """Verify one immutable application snapshot with fresh processes per example."""
    manifest, source, identity = _resolve(project, registry)
    return _execute(manifest["cases"], source, identity, runs_dir, redact=redact)


def _retained(root, run_id):
    try:
        if str(UUID(run_id)) != run_id:
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        raise ValueError("invalid external run ID") from None
    folder = root / run_id
    if folder.is_symlink():
        raise ValueError("expected a local external run directory")
    manifest = _parse(_read(folder / "manifest.json", "saved manifest", 4096), "saved manifest")
    data = _read(folder / "run.json", "saved run", MAX_EVIDENCE)
    expected = {"format": 1, "run_id": run_id, "artifacts": {"run.json": sha256(data).hexdigest()}}
    if _encode(manifest) != _encode(expected):
        raise ValueError("external evidence failed its integrity check")
    report = _parse(data, "saved run")
    if not isinstance(report, dict) or report.get("kind") != "rulepin.external-run/1":
        raise ValueError("expected external verification evidence")
    if "redaction" in report:
        raise ValueError("redacted external evidence cannot be replayed")
    return report


def replay(project: Path, registry: Path, runs_dir: Path, run_id: str, case_id: str) -> tuple[dict, Path]:
    """Repeat one retained case against its original reviewed application and inputs."""
    manifest, source, identity = _resolve(project, registry)
    record = _retained(runs_dir, run_id)
    try:
        if (record["run_id"] != run_id or _encode(record["format"]) != b"1" or record["rule"] != identity["rule"]
                or record["identity"] != identity or record["integration"] != "COMPLETE"
                or record["proof"] != {"status": "NOT_CONFIGURED"}):
            raise ValueError("external replay identity differs from the retained run")
        if record["replay_of"] is not None:
            raise ValueError("select the original external verification run for exact replay")
        if not isinstance(record["cases"], list) or len(record["cases"]) != len(manifest["cases"]):
            raise ValueError("incomplete external evidence")
        for case, row in zip(manifest["cases"], record["cases"], strict=True):
            _object(row["actual"])
            if _encode(row) != _encode(_row(case, row["actual"])):
                raise ValueError("saved external case differs from the reviewed example or comparator")
        outcome = _outcome(record["cases"])
        if _encode({key: record[key] for key in outcome}) != _encode(outcome):
            raise ValueError("external evidence contradicts the observed application result")
        original = next(row for row in record["cases"] if row["id"] == case_id)
    except StopIteration:
        raise ValueError("unknown external case ID") from None
    except (TypeError, KeyError, RecursionError):
        raise ValueError("invalid external evidence") from None
    retained = {key: original[key] for key in ("id", "input", "expected")}
    parent = {"run_id": run_id, "case_id": case_id}
    return _execute([retained], source, identity, runs_dir, previous=parent, original=original)
