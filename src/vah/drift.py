"""Compare enrolled behavioral sources in a Git worktree with an approved commit."""

import ast
import difflib
import hashlib
import json
import stat
import subprocess
from io import BytesIO
from pathlib import Path

WORKFLOWS = ("cancellation", "library-loan", "external")
_MAX_SOURCE_BYTES = 1024 * 1024
_REPLAY_COMPATIBILITY = ("src/vah/replay_compat.py", "src/vah/data/workflow_cancel/legacy-replay.json")

# These modules determine which cases, checks and proofs the shared runner accepts.
_SHARED = {
    "comparison": ("contracts.py", "matrix.py", "workflow_matrix.py", "workflow_profiles.py"),
    "proof-policy": ("engine_registry.py", "engines/_bend_tools.py", "engines/bend.py",
                     "engines/dafny.py", "engines/lean.py"),
}
_FORMAL_FILES = {
    "model": ("model/model.bend", "dafny/Model.dfy", "lean/Model.lean"),
    "laws": ("model/LAWS.bend", "dafny/Laws.dfy", "lean/Laws.lean"),
    "proof": ("model/PROOF.bend", "dafny/Refactor.dfy", "lean/Audit.lean"),
    "bridge": ("model/bridge.mjs", "dafny/Driver.dfy", "lean/Bridge.lean"),
}
_LOAN_TARGET_DEFINITIONS = {"LibraryFixture", "LibraryHandler", "LibraryTarget", "library_target"}


def _external_sources():
    for name in ("refunds", "reservations"):
        yield "goldens", f"examples/{name}/rulepin.json"
    for name in ("external", "external_cli", "enroll", "refunds"):
        yield "comparison", f"src/vah/{name}.py"
    yield "proof-policy", "src/vah/refund_engines.py"
    for folder, names in (
        ("bend", ("model.bend", "LAWS.bend", "PROOF.bend", "bridge.mjs")),
        ("dafny", ("Model.dfy", "Laws.dfy", "Driver.dfy")),
        ("lean", ("Model.lean", "Laws.lean", "Audit.lean", "Bridge.lean")),
    ):
        for name in names:
            yield "refund-reference", f"contracts/refunds/{folder}/{name}"


def _sources(workflow):
    if workflow == "external":
        yield from _external_sources()
        return
    loan = workflow == "library-loan"
    resource = "src/vah/data/" + ("library_loan" if loan else "workflow_cancel")
    formal = "contracts/" + ("library-loan" if loan else "workflow-cancel")
    yield "contract", f"{resource}/contract.json"
    yield "goldens", f"{resource}/examples.json"
    schemas = ("scenario",) if loan else ("contract", "input", "observation", "scenario")
    for name in schemas:
        yield "schema", f"{resource}/{name}.schema.json"
    for scope, paths in _FORMAL_FILES.items():
        for path in paths:
            if loan and path.startswith("model/"):
                path = "bend/" + path.removeprefix("model/")
            yield scope, f"{formal}/{path}"
    if not loan:
        yield "bridge", f"{formal}/model/bridge-cases.json"
    yield "model", "src/vah/" + ("loan_oracle.py" if loan else "oracle.py")
    for scope, names in _SHARED.items():
        for name in names:
            yield scope, f"src/vah/{name}"
    for path in _REPLAY_COMPATIBILITY:
        yield "comparison", path
    if loan:
        yield "comparison", "src/vah/loan_target.py"
        yield "comparison", "src/vah/loan_contract.py"
        for engine in ("bend", "dafny", "lean"):
            yield "proof-policy", f"src/vah/engines/loan_{engine}.py"
    else:
        yield "comparison", "src/vah/runner.py"
        yield "comparison", "src/vah/scenarios.py"


def _git(repo, *args, request=None):
    result = subprocess.run(["git", "--no-replace-objects", "-C", str(repo), *args],
                            input=request, capture_output=True)
    if result.returncode:
        raise ValueError(f"Git {args[0]} failed: {result.stderr.decode(errors='replace').strip()}")
    return result.stdout


def _check_baseline_json(data, path):
    def unique_keys(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate JSON key")
        return result

    def reject_constant(value):
        raise ValueError(f"non-finite value {value}")

    try:
        json.loads(data.decode("utf-8"), object_pairs_hook=unique_keys, parse_constant=reject_constant)
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"invalid JSON in approved baseline: {path}") from exc


def _baseline_sources(repo, commit, paths):
    records = _git(repo, "ls-tree", "-rlz", commit, "--", *paths)
    blobs = {}
    for record in records.split(b"\0"):
        if record:
            header, raw_path = record.split(b"\t", 1)
            mode, kind, oid, size = header.split()
            path = raw_path.decode()
            if (mode not in (b"100644", b"100755") or kind != b"blob"
                    or int(size) > _MAX_SOURCE_BYTES):
                raise ValueError(f"invalid approved baseline source: {path}")
            blobs[path] = (oid, size)
    # The spelling compatibility files may be absent in a pre-migration baseline.
    missing = set(paths) - blobs.keys() - set(_REPLAY_COMPATIBILITY)
    # A pre-0.2 baseline has none of the new profile. A partial profile is invalid.
    external = {path for _, path in _external_sources()}
    if not (external & blobs.keys()):
        missing -= external
    if missing:
        raise ValueError(f"approved baseline lacks required source: {min(missing)}")
    # One Git invocation reads every approved blob, including objects packed together.
    request = b"".join(oid + b"\n" for oid, _ in blobs.values())
    stream = BytesIO(_git(repo, "cat-file", "--batch", request=request))
    sources = {}
    for path, (oid, size) in blobs.items():
        if stream.readline().split() != [oid, b"blob", size]:
            raise ValueError(f"could not read approved baseline blob: {path}")
        data = stream.read(int(size))
        if len(data) != int(size) or stream.read(1) != b"\n":
            raise ValueError(f"truncated baseline blob: {path}")
        if path.endswith(".json"):
            _check_baseline_json(data, path)
        sources[path] = data
    return sources


def _working_source(repo, path):
    source = repo / path
    if any(part.is_symlink() for part in (source, *source.parents)):
        raise ValueError(f"symlink in enrolled source: {path}")
    try:
        mode = source.stat().st_mode
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(mode):
        raise ValueError(f"expected a regular source file: {path}")
    with source.open("rb") as handle:
        data = handle.read(_MAX_SOURCE_BYTES + 1)
    if len(data) > _MAX_SOURCE_BYTES:
        raise ValueError(f"source exceeds 1 MiB limit: {path}")
    return data


def _comparison_source(data, path, *, baseline=False):
    # The library fixture shares a module with its checker. Keep the checker,
    # its imports, and all other top-level bindings, including any rebinding.
    if data is None or path != "src/vah/loan_target.py":
        return data
    try:
        module = ast.parse(data, filename=path)
    except (SyntaxError, ValueError) as exc:
        raise ValueError(f"cannot isolate the library comparator in {path}") from exc
    if baseline and sum(isinstance(item, ast.FunctionDef) and item.name == "compare_loan"
                        for item in module.body) != 1:
        raise ValueError(f"approved baseline requires one compare_loan function in {path}")
    module.body = [item for item in module.body if not (
        isinstance(item, (ast.ClassDef, ast.FunctionDef)) and item.name in _LOAN_TARGET_DEFINITIONS)]
    return (ast.unparse(module) + "\n").encode()


def _diff_text(path, before, after):
    old = "" if before is None else before.decode("utf-8")
    new = "" if after is None else after.decode("utf-8")
    if path.endswith(".json") and before is not None and after is not None:
        # Preserve byte-only edits as well, since the harness pins source bytes.
        try:
            left, right = [json.dumps(json.loads(value), indent=2, ensure_ascii=False, sort_keys=True)
                           for value in (old, new)]
            if left != right:
                old, new = left, right
        except ValueError:
            pass  # A malformed candidate is still a visible change.
    diff = difflib.unified_diff(old.splitlines(), new.splitlines(),
                                fromfile="/dev/null" if before is None else f"baseline/{path}",
                                tofile="/dev/null" if after is None else f"working/{path}", lineterm="")
    return "\n".join(diff) or "Source bytes differ in line endings or the final newline."


def compare_drift(repo: Path, baseline: str, workflows: tuple[str, ...]) -> dict:
    """Read approved Git blobs and the working files without importing candidate code."""
    if not workflows or len(set(workflows)) != len(workflows) or set(workflows) - set(WORKFLOWS):
        raise ValueError("select at least one unique enrolled workflow")
    if not baseline or baseline.startswith("-") or "\x00" in baseline:
        raise ValueError("expected a Git baseline revision")
    repo = Path(_git(repo, "rev-parse", "--show-toplevel").decode().rstrip("\n")).resolve()
    commit = _git(repo, "rev-parse", "--verify", "--end-of-options", baseline + "^{commit}").decode().strip()
    entries = [(workflow, scope, path) for workflow in workflows for scope, path in _sources(workflow)]
    paths = sorted({path for _, _, path in entries})
    sources = _baseline_sources(repo, commit, paths)
    changes = {}
    for path in paths:
        old = _comparison_source(sources.get(path), path, baseline=True)
        new = _comparison_source(_working_source(repo, path), path)
        if old != new:
            changes[path] = {"path": path, "before": None if old is None else hashlib.sha256(old).hexdigest(),
                             "after": None if new is None else hashlib.sha256(new).hexdigest(),
                             "diff": _diff_text(path, old, new)}
    return {"format": "vah.drift/1", "baseline": commit, "workflows": list(workflows),
            "changes": [{"workflow": workflow, "scope": scope, **changes[path]}
                        for workflow, scope, path in entries if path in changes]}


def format_drift(report: dict) -> str:
    lines = [f"Baseline {report['baseline']}", f"Workflows {', '.join(report['workflows'])}"]
    if not report["changes"]:
        lines.append("No drift in the enrolled behavioral sources.")
    for change in report["changes"]:
        lines += ["", f"{change['workflow']} / {change['scope']} / {change['path']}",
                  f"{change['before'] or 'added'} -> {change['after'] or 'deleted'}", change["diff"]]
    return "\n".join(lines)
