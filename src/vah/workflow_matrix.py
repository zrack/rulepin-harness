"""Compare registered workflows with one scenario, proof, target and replay protocol."""

import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

from . import matrix as archived
from .contracts import canonical_case
from .engine_registry import ENGINES
from .matrix import predictions
from .matrix_store import MatrixStore, read_matrix
from .replay_compat import (
    canonical_failure, legacy_profile, legacy_proof_ok, legacy_trial,
    prior_identity, prior_profile, same_replay_tools,
)
from .scorecard import render
from .target import TargetError
from .workflow_profiles import get_profile


# Approved writer/orchestration revisions from before the addition of summary
# evidence. All other source hashes and identities still have to match.
_PRE_REDACTION = {
    "matrix_store.py": "a06ffb72a803cc5e5034ecf7829bc903a44bc72a7ca7fe9953a09baf0e50c408",
    "workflow_matrix.py": "16975411e592b0b3a6a51bba153b7028ba0681c0fb4f1e0804ef142d0be1449b",
}


def _trial(profile, variant, cases, outputs, transitions):
    contract = profile.contract
    limits = contract.manifest["limits"]
    result = {"variant": variant, "required": len(cases), "cases": [],
              "integration": "ERROR", "conformance": "INCONCLUSIVE"}
    started = perf_counter()
    try:
        with profile.target(variant, profile=contract.manifest["target_profile"], timeout_ms=limits["timeout_ms"],
                            max_response_bytes=limits["max_response_bytes"]) as target:
            for case, expected in zip(cases, outputs, strict=True):
                row = {"scenario_id": case["scenario_id"], "status": "INCONCLUSIVE", "observations": []}
                result["cases"].append(row)
                profile.compare(contract, target, case, expected, transitions, row)
        if cases and all(row["status"] in ("PASS", "FAIL") for row in result["cases"]):
            result["integration"] = "COMPLETE"
            result["conformance"] = "FAIL" if any(row["status"] == "FAIL" for row in result["cases"]) else "PASS"
        else:
            result["error"] = "incomplete scenario results"
    except TargetError as exc:
        result["error"] = str(exc)
    except OSError:
        result["error"] = "loopback unavailable"
    result["target_seconds"] = perf_counter() - started
    return result


def _replay_case(profile, oracle, case, original, variant, transitions):
    outputs, elapsed = predictions(profile.contract, oracle, [case])
    if outputs != [case["expected_observations"]]:
        raise ValueError("fresh oracle disagrees with the retained case")
    new = _trial(profile, variant, [case], outputs, transitions)
    return {"scenario_id": case["scenario_id"], "variant": variant, "oracle_seconds": elapsed, "trial": new,
            "reproduced": new["conformance"] == "FAIL" and new["cases"] == [original]}


def _first_failure(failed):
    """Use the shortest retained failing case. Never shrink or regenerate it."""
    example = min(failed, key=lambda row: len(row["observations"]))
    for obs in example["observations"]:
        diff = obs["diff"]
        if diff:
            return {"case": example["scenario_id"], "step": obs["step"],
                    "law_ids": diff["law_ids"], "expected": diff["expected"], "actual": diff["actual"]}
    raise ValueError("failure lacks an observed difference")


def _exercise(store, profile, engine, summary, proof, oracle, cases, golden_count):
    contract = profile.contract
    outputs, elapsed = predictions(contract, oracle, cases)
    agrees = [observed == case["expected_observations"] for case, observed in zip(cases, outputs, strict=True)]
    summary.update(oracle_seconds=elapsed, golden_agreement=sum(agrees[:golden_count]),
                   total_agreement=sum(agrees), observations=sum(map(len, outputs)))
    scenario_hash = store.hashes["scenarios.json"]
    store.write(f"{engine}/oracle.json", {"scenario_sha256": scenario_hash, "outputs": outputs})
    if not all(agrees):
        summary["error"] = "oracle disagrees with the independent workflow contract"
        return
    transitions = profile.transitions(contract)
    by_id = {c["scenario_id"]: c for c in cases}
    for variant in ("correct", *profile.counterexamples):
        result = _trial(profile, variant, cases, outputs, transitions)
        result.update(identity=profile.trial_identity(contract, variant, engine, proof),
                      scenario_sha256=scenario_hash, proof_sha256=store.hashes[f"{engine}/proof.json"])
        store.write(f"{engine}/{variant}.json", result)
        failed = [row for row in result["cases"] if row["status"] == "FAIL"]
        summary["target"][variant] = {
            "conformance": result["conformance"], "integration": result["integration"],
            "completed": sum(row["status"] in ("PASS", "FAIL") for row in result["cases"]),
            "mismatched_cases": len(failed), "target_seconds": result["target_seconds"],
        }
        if result["integration"] != "COMPLETE":
            continue
        if variant == "correct":
            if failed and not store.redact_state:
                summary["target"][variant]["first_failure"] = _first_failure(failed)
            continue
        case_id, law = profile.counterexamples[variant]
        original = next((row for row in failed if row["scenario_id"] == case_id and any(
            obs["diff"] and law in obs["diff"]["law_ids"] for obs in row["observations"])), None)
        if original is not None:
            replay = _replay_case(profile, oracle, by_id[case_id], original, variant, transitions)
            store.write(f"{engine}/replay-{variant}.json", replay)
            summary["replays"][variant] = {"case": case_id, "reproduced": replay["reproduced"]}
    targets = summary["target"]
    complete = all(row["integration"] == "COMPLETE" and row["completed"] == len(cases) for row in targets.values())
    summary["integration"] = "COMPLETE" if complete else "ERROR"
    summary["passed"] = complete and targets["correct"]["conformance"] == "PASS" and all(
        targets[variant]["conformance"] == "FAIL" and summary["replays"].get(variant, {}).get("reproduced")
        for variant in profile.counterexamples
    )


def _run_engine(store, profile, engine, scenarios, tools, work):
    row = {"engine": engine, "proof": "ERROR", "integration": "NOT_RUN", "passed": False, "target": {}, "replays": {}}
    try:
        proof, oracle = profile.prepare(engine, work, tools)
        store.write(f"{engine}/proof.json", proof)
        row.update(proof=proof["status"], method=proof["method"], versions=proof.get("versions", {}),
                   checks={name: {"status": check.get("status"), "seconds": check.get("seconds")}
                           for name, check in proof.get("checks", {}).items()},
                   build_seconds=proof.get("build_seconds"), effort=proof.get("effort", {}),
                   assumptions=proof.get("assumptions"), limitations=proof.get("limitations"),
                   integration_notes=proof.get("integration_notes"))
        verified_profile = profile.proof_ok(engine, proof)
        if not verified_profile or oracle is None:
            if not verified_profile and row["proof"] == "VERIFIED":
                row["proof"] = "PROFILE_MISMATCH"
            row["error"] = (proof.get("error") or proof.get("reason") or proof.get("diagnostic")
                            or "proof policy or build incomplete")
            return row
        row["integration"] = "ERROR"
        _exercise(store, profile, engine, row, proof, oracle, scenarios["cases"], scenarios["golden"])
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        row["error"] = str(exc)[:1000]
    return row


def run_matrix(root, tools, selected=ENGINES, count=100, seed=20261127, *, workflow="cancellation"):
    selected = tuple(selected)
    if not selected or len(set(selected)) != len(selected) or any(name not in ENGINES for name in selected):
        raise ValueError("select at least one unique registered engine")
    profile = get_profile(workflow)
    contract = profile.contract
    scenarios = profile.freeze(contract, count, seed)
    cases = scenarios["cases"]
    if (scenarios["golden"] != len(contract.examples) or scenarios["generated"] != count
            or len(cases) != len(contract.examples) + count or len({c["scenario_id"] for c in cases}) != len(cases)):
        raise ValueError("incomplete or duplicate frozen scenarios")
    for case in cases:
        contract.validate_case(case)
    identity = profile.project_identity(contract)
    store = MatrixStore(root)
    store.write("scenarios.json", scenarios)
    store.write("profile.json", identity)
    card = {"format": "vah.scorecard/2", "workflow": profile.name, "run_id": store.run_id,
            "started_at": datetime.now(UTC).isoformat(), "profile": identity.get("profile", identity["format"]),
            "scenario_sha256": store.hashes["scenarios.json"],
            "scenarios": {k: v for k, v in scenarios.items() if k != "cases"}, "engines": {}}
    with tempfile.TemporaryDirectory(prefix="vah-matrix-") as tmp:
        for engine in selected:
            card["engines"][engine] = _run_engine(store, profile, engine, scenarios, tools, Path(tmp) / engine)
    card["selected_passed"] = all(row["passed"] for row in card["engines"].values())
    card["expanded_acceptance"] = card["selected_passed"] and count >= 100 and set(selected) == set(ENGINES)
    card["finished_at"] = datetime.now(UTC).isoformat()
    store.write("scorecard.json", card)
    store.write("scorecard.md", render(card))
    store.finish()
    return card, store.folder


class _RecordedTarget:
    """Check the saved diff against the same comparator before any HTTP call."""

    def __init__(self, observations):
        self.observations = iter(observations)

    def reset(self, state):
        pass

    def execute(self, operation, payload):
        return next(self.observations)["actual"]


def _retained_case(profile, cases, trial, summary, oracle, case_id, spelling_changed):
    rows = trial["cases"]
    ids = [case["scenario_id"] for case in cases]
    if (not isinstance(cases, list) or not isinstance(rows, list)
            or trial["required"] != len(ids) or len(set(ids)) != len(ids)
            or [row["scenario_id"] for row in rows] != ids
            or any(row["status"] not in ("FAIL", "PASS") for row in rows)
            or summary["integration"] != "COMPLETE" or summary["conformance"] != "FAIL"
            or summary["completed"] != len(ids)
            or oracle["scenario_sha256"] != trial["scenario_sha256"]
            or oracle["outputs"] != [case["expected_observations"] for case in cases]):
        raise ValueError("inconsistent retained case, oracle or trial evidence")
    failed = [row for row in rows if row["status"] == "FAIL"]
    if (not failed or len(failed) != summary["mismatched_cases"]
            or ("first_failure" in summary and summary["first_failure"] != _first_failure(failed))):
        raise ValueError("inconsistent retained failure summary")
    if case_id not in ids or rows[ids.index(case_id)]["status"] != "FAIL":
        raise ValueError("expected one retained counterexample with the requested ID")
    index = ids.index(case_id)
    case, failure = cases[index], rows[index]
    contract = profile.contract
    contract.validate_case(case)
    observations = failure["observations"]
    if (not isinstance(observations, list) or len(observations) != len(case["steps"])
            or any(type(obs["step"]) is not int for obs in observations)):
        raise ValueError("incomplete or malformed retained observations")
    if spelling_changed:
        case, failure = canonical_case(case), canonical_failure(failure)
    checked = {"scenario_id": case_id, "observations": []}
    profile.compare(contract, _RecordedTarget(failure["observations"]), case, case["expected_observations"],
                    profile.transitions(contract), checked)
    if checked != failure:
        raise ValueError("retained observations disagree with the recorded failure")
    return case, failure


def replay_matrix(root, run_id, engine, variant, case_id, tools):
    if engine not in ENGINES:
        raise ValueError("select a recorded engine and target variant")
    read, digests = read_matrix(root, run_id)
    identity = read("profile.json")
    if "format" not in identity and identity.get("profile") == "workflow-cancel-engine-comparison/1":
        try:
            return archived.replay_matrix(root, run_id, engine, variant, case_id, tools)
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise ValueError("invalid archived workflow evidence") from exc
    if identity.get("format") != "vah.workflow-profile/2" or not isinstance(identity.get("workflow"), str):
        raise ValueError("unknown retained workflow profile")
    profile = get_profile(identity["workflow"])
    contract = profile.contract
    if variant not in ("correct", *profile.counterexamples):
        raise ValueError("select a recorded engine and target variant")
    current = profile.project_identity(contract)
    prior = prior_profile(current)
    pre_replay = prior_profile(current, early=True)
    cancellation = profile.name == "cancellation"
    legacy = legacy_profile(current, contract, cancellation=cancellation)
    previous = {**legacy, "implementation": {**legacy["implementation"], **_PRE_REDACTION}}
    migrated = identity in (legacy, previous)
    if identity not in (current, prior, pre_replay) and not migrated:
        raise ValueError("contract identity differs from the retained profile")
    spelling_changed = migrated and cancellation
    runner_pin = _PRE_REDACTION["workflow_matrix.py"] if identity == previous else None

    def trial_identity(proof):
        result = profile.trial_identity(contract, variant, engine, proof)
        if identity in (prior, pre_replay):
            return prior_identity(result, early=identity == pre_replay)
        return (legacy_trial(result, contract, engine, cancellation=cancellation, runner_pin=runner_pin)
                if migrated else result)

    try:
        card = read("scorecard.json")
        cases = read("scenarios.json")["cases"]
        trial = read(f"{engine}/{variant}.json")
        retained = read(f"{engine}/proof.json")
        oracle = read(f"{engine}/oracle.json")
        if (card["format"] != "vah.scorecard/2" or card["workflow"] != profile.name or card["run_id"] != run_id
                or card["profile"] != identity["profile"] or card["scenario_sha256"] != digests["scenarios.json"]
                or card["engines"][engine]["engine"] != engine
                or trial["variant"] != variant or trial["scenario_sha256"] != digests["scenarios.json"]
                or trial["proof_sha256"] != digests[f"{engine}/proof.json"] or trial["integration"] != "COMPLETE"
                or trial["conformance"] != "FAIL"
                or not (legacy_proof_ok(engine, retained) if spelling_changed else profile.proof_ok(engine, retained))
                or trial["identity"] != trial_identity(retained)):
            raise ValueError("retained counterexample has inconsistent identity, proof or scenario evidence")
        engine_row = card["engines"][engine]
        if (engine_row["proof"] != retained["status"]
                or engine_row["integration"] not in ("COMPLETE", "ERROR")
                or (variant == "correct" and (engine_row["passed"] is not False
                    or card["selected_passed"] is not False or card["expanded_acceptance"] is not False))):
            raise ValueError("scorecard contradicts the retained failure or proof")
        summary = engine_row["target"][variant]
        case, failure = _retained_case(profile, cases, trial, summary, oracle, case_id, spelling_changed)
    except (KeyError, IndexError, TypeError, AttributeError, TargetError) as exc:
        raise ValueError("invalid retained workflow evidence") from exc
    with tempfile.TemporaryDirectory(prefix="vah-replay-") as tmp:
        proof, oracle = profile.prepare(engine, Path(tmp) / engine, tools)
        if not profile.proof_ok(engine, proof) or oracle is None:
            raise ValueError("engine proof or model identity could not be reproduced")
        fresh = profile.trial_identity(contract, variant, engine, proof) if spelling_changed else trial_identity(proof)
        matches_identity = (same_replay_tools(trial["identity"], fresh) if spelling_changed
                            else trial["identity"] == fresh)
        if not matches_identity:
            raise ValueError("engine proof or model identity could not be reproduced")
        result = _replay_case(profile, oracle, case, failure, variant, profile.transitions(contract))
        if spelling_changed:
            result["migration"] = "CANCELLED-to-CANCELED"
        return result
