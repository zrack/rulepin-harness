"""Diagnose the active RulePin installation without running a verifier or a case."""

import os
import platform
import shutil
import socket
import subprocess
import sys
import sysconfig
import tomllib
from importlib.metadata import version
from pathlib import Path

from .contracts import ContractError, load_contract
from .engine_registry import read_tools

DISTRIBUTION = "verified-application-harness"
PACKAGE = Path(__file__).resolve().parent
SOURCE = PACKAGE.parent.name == "src"
SCOPE = ("--contract accepts only a workflow.cancel manifest with bundled schemas and examples. "
         "For library.loan use 'rulepin matrix --workflow library-loan --engine python'.")


def cancellation_contract(path):
    try:
        return load_contract(path)
    except ContractError as error:
        if path is None:
            raise
        raise ContractError(f"{error}. {SCOPE}") from error


def _checkout(start):
    for root in (start, *start.parents):
        metadata = root / "pyproject.toml"
        if (root / "src/vah").is_dir() and metadata.is_file():
            with metadata.open("rb") as file:
                data = file.read(65537)
            if len(data) > 65536:
                raise ValueError("cannot identify RulePin checkout: pyproject.toml exceeds 64 KiB")
            project = tomllib.loads(data.decode()).get("project", {})
            if isinstance(project, dict) and project.get("name") == DISTRIBUTION:
                return root, project.get("version")
    return None


def _revision(root):
    git = shutil.which("git", path=os.defpath)
    if git and (root / ".git").exists():
        try:
            result = subprocess.run([git, "--no-replace-objects", "-C", root, "rev-parse", "--verify", "HEAD"],
                                    capture_output=True, text=True, timeout=3, check=True)
            return result.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return "unknown"


def _different_files(root):
    """Compare only bundled code, contracts and proof inputs. Never import the other tree."""
    installed = Path(sysconfig.get_path("data")) / "share" / DISTRIBUTION
    for relative, loaded, patterns in (
        ("src/vah", PACKAGE, ("*.py", "engines/*.py", "data/*/*.json")),
        ("contracts/workflow-cancel", installed, ("*/*.bend", "*/*.dfy", "*/*.lean", "*/*.mjs", "*/*.json")),
        ("examples", installed / "examples", ("*/app.py", "*/rulepin.json")),
        ("contracts/refunds", installed / "refunds", ("*/*.bend", "*/*.dfy", "*/*.lean", "*/*.mjs")),
        ("contracts/library-loan", installed / "library-loan", ("*/*.bend", "*/*.dfy", "*/*.lean", "*/*.mjs")),
    ):
        if SOURCE:
            loaded = PACKAGE.parents[1] / relative
        checkout = root / relative
        if checkout == loaded:
            continue
        paths = {p.relative_to(base) for base in (loaded, checkout) for pattern in patterns for p in base.glob(pattern)}
        for path in sorted(paths):
            left, right = loaded / path, checkout / path
            if (not left.is_file() or not right.is_file() or right.is_symlink()
                    or left.stat().st_size != right.stat().st_size or left.read_bytes() != right.read_bytes()):
                yield Path(relative) / path


def check_install(manifest=None, *, describe=False):
    starts = [Path.cwd()]
    if manifest:
        starts.append(manifest.resolve().parent)
    if SOURCE:
        starts.append(PACKAGE.parents[1])
    checkouts = dict(found for start in starts if (found := _checkout(start)))
    if describe and not checkouts:
        print("RulePin checkout: none detected · revision unknown")
    for root, checkout_version in checkouts.items():
        if describe:
            print(f"RulePin checkout: {root} · HEAD {_revision(root)} (local edits possible)")
        changed = ("pyproject.toml version" if checkout_version != version(DISTRIBUTION)
                   else next(_different_files(root), None))
        if changed:
            raise ValueError(f"stale installation: {PACKAGE} differs from {root} at {changed}. "
                             "From a trusted checkout, reinstall with 'python -m pip install -e .', "
                             "then run 'rulepin doctor'.")
        if describe:
            print("Loaded files: " + ("using checkout directly" if root / "src/vah" == PACKAGE else "match checkout"))


def _missing_tools(tools):
    from .engines.dafny import ASSETS

    paths = {"python": Path(sys.executable), **tools}
    asset = ASSETS.get((platform.system(), platform.machine()))
    if "dafny" in paths and asset:
        paths.setdefault("dafny_archive", paths["dafny"].resolve().parent.parent / asset[0])
    required = {"bend": ("bend", "kernel", "node"), "lean": ("lean",),
                "dafny": ("dafny", "z3", "python", "dafny_archive")}
    for engine, names in required.items():
        missing = [name for name in names if name not in paths or not paths[name].is_file()
                   or not os.access(paths[name], os.R_OK if name == "dafny_archive" else os.X_OK)]
        if engine == "dafny" and not asset:
            missing.append("supported host")
        yield engine, missing


def _loopback():
    try:
        with socket.create_server(("127.0.0.1", 0)) as server:
            server.settimeout(1)
            with socket.create_connection(server.getsockname(), timeout=1):
                server.accept()[0].close()
    except OSError as error:
        raise ValueError("cannot bind and connect to 127.0.0.1. Allow local loopback for the demo fixtures.") from error


def diagnose(workflow, manifest, profile, engines):
    from .workflow_profiles import get_profile

    print(f"RulePin Harness {version(DISTRIBUTION)} · Python {platform.python_version()} · {sys.executable}")
    print(f"Loaded {'source' if SOURCE else 'package'}: {PACKAGE}")
    if manifest is not None and workflow != "cancellation":
        raise ValueError(SCOPE)
    try:
        contract = cancellation_contract(manifest) if manifest else get_profile(workflow).contract
        identity = f"{contract.manifest['id']} {contract.manifest['version']}"
    except (KeyError, IndexError, TypeError, AttributeError) as error:
        raise ValueError(f"invalid {workflow} contract or examples") from error
    print(f"Loaded contract: {identity} · SHA-256 {contract.digest}")
    print("Built-in fixtures: validate, run and replay use cancellation by default. "
          "Matrix supports cancellation and library-loan.")
    print("External apps: use verify and replay --project rulepin.json. "
          "Use compare-refunds for the refund references.")
    check_install(manifest, describe=True)
    print("python: in-process reference. Optional tools below check paths only. Matrix verifies pins and proofs.")
    unavailable = []
    for engine, missing in _missing_tools(read_tools(profile)):
        print(f"{engine}: " + ("missing " + ", ".join(missing) if missing else "paths available"))
        if missing and engine in engines:
            unavailable.append(engine)
    _loopback()
    print("Fixture loopback: bind and connect succeeded on 127.0.0.1")
    if unavailable:
        raise ValueError(f"unavailable engines: {', '.join(unavailable)}. Supply --tools with trusted local paths.")
    print(f"Preflight passed for {workflow} ({', '.join(engines)}). No cases or proofs ran.")
