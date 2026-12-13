"""Recognize pinned earlier writers without changing their retained bytes."""

import json
from dataclasses import dataclass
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


# Bind the version and all changed writers together. Updating the package
# version alone must not make a different target, oracle or tool acceptable.
_PRIOR = {
    "runner.py": "c159b0cec5f26081161aac2227f52441563a25c9d181de1f94fc0863901d5bfa",
    "matrix.py": "0452bb3716ec6e31f910d8c06f9b9476a750469c58bb21fb67103a1aa4aa11dd",
    "workflow_matrix.py": "78b0b6f17e907f1cd4ab1d429d4852faf5250603001b08df8dfa3e7855ed474a",
    "matrix_store.py": "656861bfc04062817b11254ed1d78abf443ce7466831e4bb30c1b3749e8ef9d3",
}


@dataclass(frozen=True)
class ReplayWriter:
    """Match a known package and its writer files as one unit."""

    version: str
    pins: dict[str, str]

    def profile(self, current):
        implementation = {name: self.pins.get(name, digest)
                          for name, digest in current["implementation"].items()}
        return {**current, "implementation": implementation}

    def identity(self, current):
        result = {**current, "harness_version": self.version, "runner_sha256": self.pins["runner.py"]}
        if "components" in current:  # Library trials also pin the matrix dispatcher.
            runner = self.pins["workflow_matrix.py"]
            result.update(runner_sha256=runner, components={**current["components"], "workflow_matrix.py": runner})
        return result


PRIOR = ReplayWriter(_LEGACY["release"], _PRIOR)
EARLY = ReplayWriter(_LEGACY["release"], {**_PRIOR, **PRE_REPLAY})
# Measured from the installed 0.2.0rc1 wheel. Preserve the current contract,
# application, model, runtime and tool identities during both replay checks.
RC1 = ReplayWriter("0.2.0rc1", {
    "runner.py": "e38e5ce18365570176cf3517bdbc561deca0191272e61416f7009f8b362c7a91",
    "matrix.py": "93661f80489d1ec462308928e2b4dcb5226a3cb5e2cd5e1bc2ad5121501dc622",
    "workflow_matrix.py": "86fcb81adc18649e23346d20ff77197393f3b3b061af85a3bde1e7f4c66ddd38",
    "matrix_store.py": "656861bfc04062817b11254ed1d78abf443ce7466831e4bb30c1b3749e8ef9d3",
})


def matching_writer(recorded, current):
    """Select the trial identity from the independently checked full profile."""
    return next((writer for writer in (RC1, PRIOR, EARLY) if recorded == writer.profile(current)), None)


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
