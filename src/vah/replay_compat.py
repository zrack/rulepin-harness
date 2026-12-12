"""Recognize pinned earlier writers without changing their retained bytes."""

import json
from importlib.resources import files

from .contracts import bundle_digest, canonical_observation, canonical_state
from .engine_registry import proof_satisfied


# These pins were taken from the public v0.1.0 tag. Retained evidence never
# supplies the replacement digests used to recognize that release.
_LEGACY = json.loads(
    files("vah").joinpath("data", "workflow_cancel", "legacy-replay.json").read_bytes()
)
SOURCE_PINS = _LEGACY["sources"]

# Public f74b018 stored complete normal-target failures but exposed only
# mutant replay. Match the pair together, preserving all other source pins.
PRE_REPLAY = {
    "workflow_matrix.py": "d54da0eeda6b72aa33a3d03f8408f1f93e61bf10f71e4892e8b08069e6d47c0e",
    "matrix_store.py": "52e509f7cc761dc2910e0acb3bc11d83b152aa7b675caef2218198805006293e",
}


def pre_replay_trial(current):
    """Only the library profile also hashes the matrix runner in its trial."""
    runner = PRE_REPLAY["workflow_matrix.py"]
    return {**current, "runner_sha256": runner,
            "components": {**current["components"], "workflow_matrix.py": runner}}


def legacy_artifacts(contract):
    return {**contract.artifact_hashes, **_LEGACY["artifacts"]}


def legacy_run_identity(current, contract):
    return {
        **current,
        "harness_version": _LEGACY["release"],
        "contract_sha256": bundle_digest(legacy_artifacts(contract)),
        "target_sha256": SOURCE_PINS["fixture.py"],
        "adapter_sha256": SOURCE_PINS["target.py"],
        "oracle_sha256": SOURCE_PINS["oracle.py"],
        "runner_sha256": SOURCE_PINS["runner.py"],
    }


def legacy_profile(current, contract, *, cancellation):
    implementation = {name: SOURCE_PINS.get(name, digest) for name, digest in current["implementation"].items()}
    identity = {**current, "implementation": implementation}
    if cancellation:
        artifacts = legacy_artifacts(contract)
        identity.update(artifacts=artifacts, contract_bundle_sha256=bundle_digest(artifacts))
    return identity


def legacy_trial(current, contract, engine, *, cancellation, runner_pin=None):
    """Rebuild the released trial identity from checked proof metadata."""
    identity = {**current, "harness_version": _LEGACY["release"],
                "adapter_sha256": SOURCE_PINS["target.py"]}
    role = dict(current["oracle"])
    if engine != "python":
        role["adapter"] = {
            name: SOURCE_PINS.get(name if name.startswith("engines/") else f"engines/{name}", digest)
            for name, digest in role["adapter"].items()
        }
    if cancellation:
        identity.update(contract_sha256=bundle_digest(legacy_artifacts(contract)),
                        target_sha256=SOURCE_PINS["fixture.py"], runner_sha256=SOURCE_PINS["runner.py"])
        if engine == "python":
            role["sources"] = {"oracle.py": SOURCE_PINS["oracle.py"]}
    else:
        runner = runner_pin or SOURCE_PINS["workflow_matrix.py"]
        identity.update(runner_sha256=runner,
                        components={**current["components"], "target.py": SOURCE_PINS["target.py"],
                                    "fixture.py": SOURCE_PINS["fixture.py"], "workflow_matrix.py": runner})
    return {**identity, "oracle": role}


def legacy_proof_ok(engine, proof, *, archived=False):
    if not proof_satisfied(engine, proof):
        return False
    if engine == "python":
        expected = {} if archived else {"oracle.py": SOURCE_PINS["oracle.py"]}
    else:
        expected = _LEGACY["engines"][engine]
    return proof["source_hashes"] == expected


def same_replay_tools(recorded, fresh):
    """Compare tools rather than binaries produced from the renamed sources."""
    fields = ("engine", "method", "versions", "tools", "distribution")
    return all(recorded["oracle"].get(name) == fresh["oracle"].get(name) for name in fields)


def canonical_failure(case):
    rows = []
    for row in case["observations"]:
        diff = row["diff"]
        if diff is not None:
            diff = {**diff, "expected": canonical_state(diff["expected"]),
                    "actual": canonical_state(diff["actual"])}
        rows.append({**row, "expected": canonical_observation(row["expected"]),
                     "actual": canonical_observation(row["actual"]), "diff": diff})
    return {**case, "observations": rows}
