"""Explicit local enrollment. Only the operator selects executable files."""

import json
import os
import sysconfig
import tempfile
from hashlib import sha256
from pathlib import Path

from . import external

EXAMPLES = ("refunds", "reservations")
DEFAULT_PROJECT = Path("rulepin.json")


def default_registry():
    return Path.home() / ".config" / "rulepin" / "registry.json"


def initialize(directory, example):
    """Write an inert starter. Never register it or replace existing files."""
    if example not in EXAMPLES:
        raise ValueError("unknown starter")
    root = Path(__file__).resolve().parent
    base = (root.parents[1] if root.parent.name == "src" else
            Path(sysconfig.get_path("data")) / "share" / "verified-application-harness")
    template = base / "examples" / example
    payload = {name: (template / name).read_bytes() for name in ("app.py", "rulepin.json")}
    if directory.is_symlink() or (directory.exists() and (not directory.is_dir() or any(directory.iterdir()))):
        raise ValueError("choose a new or empty starter directory")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, data in payload.items():
        with (directory / name).open("xb") as output:
            output.write(data)


def register(project, registry, script, *, replace=False, approve_rule=False):
    """Review pins independently. Registration never executes the script."""
    if script.suffix != ".py" or script.is_symlink():
        raise ValueError("choose an ordinary .py file you reviewed")
    if registry.is_symlink() or registry.resolve() in (project.resolve(), script.resolve()):
        raise ValueError("choose a separate trusted registry file")
    external.separate_registry(registry, project, script)
    data = external._read(project, "external project")
    manifest = external._project(data)
    source = external._read(script, "application")
    if not source.strip():
        raise ValueError("empty application")
    key = manifest["adapter"]
    entry = {"script": str(script.resolve()), "sha256": sha256(source).hexdigest(),
             "project_sha256": sha256(data).hexdigest()}
    registry.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = registry.with_name(registry.name + ".lock")
    try:
        lock.mkdir(mode=0o700)
    except FileExistsError:
        raise ValueError("registry is locked. Check for another enrollment in progress.") from None
    try:
        catalog = (external.load_registry(registry) if registry.exists() else
                   {"format": "rulepin.registry/1", "adapters": {}})
        old = catalog["adapters"].get(key)
        if old is None:
            if replace or approve_rule:
                raise ValueError("first enrollment requires an explicit registration without update flags")
        else:
            if old["project_sha256"] != entry["project_sha256"] and not approve_rule:
                raise ValueError("rule or cases changed. Review separately before using --approve-rule.")
            if old["script"] != entry["script"] or old["sha256"] != entry["sha256"]:
                if not replace or approve_rule:
                    raise ValueError("application changed. After code review, use --replace with the original rule.")
        catalog["adapters"][key] = entry
        content = json.dumps(catalog, indent=2, sort_keys=True).encode() + b"\n"
        if len(content) > external.MAX_FILE:
            raise ValueError("registry would exceed 1 MiB")
        with tempfile.TemporaryDirectory(dir=registry.parent) as temp:
            draft = Path(temp) / "registry.json"
            draft.write_bytes(content)
            draft.chmod(0o600)
            external.inspect_project(project, draft)
            os.replace(draft, registry)
    finally:
        lock.rmdir()
    return key, entry
