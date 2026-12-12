"""Run the same scenarios and comparator against independently verified oracles."""

import hashlib
import json
import subprocess
import tempfile
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

from .contracts import canonical_case, canonical_observation, load_contract
from .engine_registry import ENGINES, prepare_engine, proof_satisfied
from .matrix_store import MatrixStore, read_matrix
from .replay_compat import canonical_failure, legacy_profile, legacy_proof_ok, legacy_trial, prior_identity, prior_profile, same_replay_tools
from .runner import compare_case, identities
from .scenarios import freeze_scenarios
from .target import VARIANTS, TargetError, local_target

COUNTEREXAMPLES = {"M1": ("cancel-queued", "CANCEL-01"), "M2": ("cancel-completed", "CANCEL-03"),
                   "M3": ("cancel-running", "CANCEL-04")}


def project_identity(contract):
    behaviors = {key: value for key, value in contract.manifest.items() if key != "reference_model"}
    package = Path(__file__).parent
    paths = [package / name for name in ("matrix.py", "runner.py", "contracts.py", "engine_registry.py")]
    return {"profile": "workflow-cancel-engine-comparison/1", "behavior": behaviors,
            "contract_bundle_sha256": contract.digest, "artifacts": contract.artifact_hashes,
            "matrix_budget": {"max_generated": contract.manifest["limits"]["max_examples"],
                              "required_golden": len(contract.examples),
                              "max_total_per_variant": contract.manifest["limits"]["max_examples"] + len(contract.examples)},
            "implementation": {p.relative_to(package).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                               for p in paths},
            "policies": {"bend": "BendTT verdict", "dafny": "Dafny verified obligations",
                         "lean": "Lean kernel theorems with audited assumptions", "python": "unproved"}}


def model_inputs(cases):
    # An adapter cannot consult the golden answer or a prior target observation.
    return [deepcopy({key: value for key, value in case.items() if key != "expected_observations"}) for case in cases]


def predictions(contract, oracle, cases):
    started = perf_counter()
    inputs = model_inputs(cases)
    result = oracle(inputs)
    elapsed = perf_counter() - started
    if not isinstance(result, list) or len(result) != len(cases):
        raise ValueError("oracle did not return one sequence per scenario")
    for case, outputs in zip(cases, result, strict=True):
        if not isinstance(outputs, list) or len(outputs) != len(case["steps"]):
            raise ValueError("oracle returned an incomplete observation sequence")
        for item in outputs:
            contract.validate_observation(item)
    if contract.manifest["id"] == "workflow.cancel":
        result = [[canonical_observation(item) for item in outputs] for outputs in result]
    return result, elapsed


def trial(contract, cases, outputs, variant, transitions):
    limits = contract.manifest["limits"]
    result = {"variant": variant, "integration": "ERROR", "conformance": "INCONCLUSIVE",
              "required": len(cases), "cases": []}
    started = perf_counter()
    try:
        with local_target(variant, profile=contract.manifest["target_profile"], timeout_ms=limits["timeout_ms"],
                          max_response_bytes=limits["max_response_bytes"]) as target:
            for case, expected in zip(cases, outputs, strict=True):
                row = {"scenario_id": case["scenario_id"], "status": "INCONCLUSIVE", "observations": []}
                result["cases"].append(row)
                compare_case(contract, target, case, expected, transitions, row)
        result["integration"] = "COMPLETE"
        result["conformance"] = "FAIL" if any(row["status"] == "FAIL" for row in result["cases"]) else "PASS"
    except (TargetError, OSError) as exc:
        result["error"] = str(exc) if isinstance(exc, TargetError) else "loopback unavailable"
    result["target_seconds"] = perf_counter() - started
    return result


def transition_table(contract):
    return {c["initial_state"]["state"]: c["expected_observations"][0]["state"] for c in contract.examples}


def trial_identity(contract, variant, engine, proof):
    identity = identities(contract, variant)
    python_digest = identity.pop("oracle_sha256")
    identity.pop("oracle")
    role = {"engine": engine, "method": proof["method"], "versions": proof["versions"],
            "sources": proof["source_hashes"]}
    if engine in ("bend", "dafny", "lean"):
        adapter_files = [f"{engine}.py"] + (["_bend_tools.py"] if engine == "bend" else [])
        role["adapter"] = {name: hashlib.sha256((Path(__file__).parent / "engines" / name).read_bytes()).hexdigest()
                           for name in adapter_files}
    if engine == "bend":
        role["tools"] = {k: v for k, v in proof["toolchain"].items() if k.endswith("_sha256")}
        role["compiled_module"] = proof["bridge"]["module_sha256"]
    elif engine == "dafny":
        role["tools"] = {k: v["sha256"] for k, v in proof["tool_identities"].items()}
        role["distribution"] = proof["toolchain_package"]["sha256"]
        role["compiled_files"] = proof["build"]["artifact_hashes"]
    elif engine == "lean":
        role["compiled_files"] = proof["runtime_sha256"]
    else:
        role["sources"] = {"oracle.py": python_digest}
    return {**identity, "oracle": role}


def replay_trial(contract, oracle, case, original, variant, transitions):
    outputs, elapsed = predictions(contract, oracle, [case])
    new = trial(contract, [case], outputs, variant, transitions)
    actual = new["cases"][0] if new["cases"] else None
    return {"scenario_id": case["scenario_id"], "variant": variant,
            "reproduced": new["conformance"] == "FAIL" and original == actual,
            "oracle_seconds": elapsed, "trial": new}


def run_engine(store, engine, contract, cases, tools, golden_count, work):
    proof, oracle = prepare_engine(engine, work, tools)
    store.write(f"{engine}/proof.json", proof)
    summary = {"engine": engine, "proof": proof["status"], "method": proof["method"],
               "versions": proof.get("versions", {}), "checks": proof.get("checks", {}),
               "build_seconds": proof.get("build_seconds"), "effort": proof.get("effort", {}),
               "assumptions": proof.get("assumptions", []), "integration_notes": proof.get("integration_notes"),
               "limitations": proof.get("limitations"), "target": {}, "replays": {}, "passed": False,
               "integration": "NOT_RUN"}
    # Detailed process diagnostics belong to the proof artifact. Keep the scorecard compact.
    summary["checks"] = {name: {"status": check.get("status"), "seconds": check.get("seconds")}
                         for name, check in summary["checks"].items()}
    if not proof_satisfied(engine, proof) or oracle is None:
        summary["error"] = proof.get("error") or proof.get("reason") or proof.get("diagnostic") or "proof policy or build incomplete"
        return summary
    outputs, elapsed = predictions(contract, oracle, cases)
    agrees = [actual == case["expected_observations"] for case, actual in zip(cases, outputs, strict=True)]
    summary.update(oracle_seconds=elapsed, golden_agreement=sum(agrees[:golden_count]),
                   total_agreement=sum(agrees), observations=sum(map(len, outputs)))
    store.write(f"{engine}/oracle.json", {"scenario_sha256": store.hashes["scenarios.json"], "outputs": outputs})
    if not all(agrees):
        summary["error"] = "oracle disagrees with the independent workflow contract"
        return summary
    transitions = transition_table(contract)
    for variant in VARIANTS:
        result = trial(contract, cases, outputs, variant, transitions)
        result["scenario_sha256"] = store.hashes["scenarios.json"]
        result["proof_sha256"] = store.hashes[f"{engine}/proof.json"]
        result["identity"] = trial_identity(contract, variant, engine, proof)
        store.write(f"{engine}/{variant}.json", result)
        failures = [row for row in result["cases"] if row["status"] == "FAIL"]
        summary["target"][variant] = {
            "conformance": result["conformance"], "integration": result["integration"],
            "completed": sum(row["status"] in ("PASS", "FAIL") for row in result["cases"]),
            "mismatched_cases": len(failures), "target_seconds": result["target_seconds"],
        }
        if variant == "correct" or result["integration"] != "COMPLETE" or not failures:
            continue
        case_id, law = COUNTEREXAMPLES[variant]
        original = next((r for r in failures if r["scenario_id"] == case_id and
                         any(o["diff"] and law in o["diff"]["law_ids"] for o in r["observations"])), None)
        if original is None:
            continue
        case = next(c for c in cases if c["scenario_id"] == original["scenario_id"])
        reproduced = replay_trial(contract, oracle, case, original, variant, transitions)
        store.write(f"{engine}/replay-{variant}.json", reproduced)
        summary["replays"][variant] = {"case": case["scenario_id"], "reproduced": reproduced["reproduced"]}
    summary["integration"] = ("COMPLETE" if all(t["integration"] == "COMPLETE"
                                                for t in summary["target"].values()) else "ERROR")
    summary["passed"] = (
        summary["target"]["correct"]["conformance"] == "PASS"
        and all(summary["target"][v]["conformance"] == "FAIL" and
                summary["replays"].get(v, {}).get("reproduced") for v in VARIANTS if v != "correct")
    )
    return summary


def run_matrix(root, tools, selected=ENGINES, count=100, seed=20261127):
    if not selected or len(set(selected)) != len(selected) or any(e not in ENGINES for e in selected):
        raise ValueError("select at least one unique registered engine")
    contract = load_contract()
    scenarios = freeze_scenarios(contract, count, seed)
    store = MatrixStore(root)
    store.write("scenarios.json", scenarios)  # Freeze the exact ordered inputs before any engine/target starts.
    profile = project_identity(contract)
    store.write("profile.json", profile)
    card = {"format": "vah.scorecard/1", "run_id": store.run_id, "started_at": datetime.now(UTC).isoformat(),
            "profile": profile["profile"], "scenario_sha256": store.hashes["scenarios.json"],
            "scenarios": {k: v for k, v in scenarios.items() if k != "cases"}, "engines": {}}
    with tempfile.TemporaryDirectory(prefix="vah-matrix-") as tmp:
        for engine in selected:
            try:
                card["engines"][engine] = run_engine(store, engine, contract, scenarios["cases"], tools,
                                                    scenarios["golden"], Path(tmp) / engine)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                # Keep completed engines and fail closed for the affected adapter.
                proof_file = store.folder / engine / "proof.json"
                proof = json.loads(proof_file.read_bytes()) if proof_file.is_file() else {}
                card["engines"][engine] = {"engine": engine, "proof": proof.get("status", "ERROR"),
                                           "passed": False, "error": str(exc)[:1000]}
    card["selected_passed"] = all(row["passed"] for row in card["engines"].values())
    card["expanded_acceptance"] = card["selected_passed"] and count >= 100 and all(
        e in card["engines"] for e in ("bend", "dafny", "lean"))
    card["finished_at"] = datetime.now(UTC).isoformat()
    store.write("scorecard.json", card)
    from .scorecard import render
    store.write("scorecard.md", render(card))
    store.finish()
    return card, store.folder


def replay_matrix(root, run_id, engine, variant, case_id, tools):
    if engine not in ENGINES or variant not in VARIANTS or variant == "correct":
        raise ValueError("select a recorded engine and mutant")
    read, digests = read_matrix(root, run_id)
    contract = load_contract()
    identity = read("profile.json")
    current = project_identity(contract)
    migrated = identity == legacy_profile(current, contract, cancellation=True)
    prior = identity == prior_profile(current)
    if identity != current and not (migrated or prior):
        raise ValueError("contract identity differs from the retained profile")
    scenarios = read("scenarios.json")["cases"]
    original_run = read(f"{engine}/{variant}.json")
    recorded_proof = read(f"{engine}/proof.json")
    if (original_run["scenario_sha256"] != digests["scenarios.json"]
            or original_run["proof_sha256"] != digests[f"{engine}/proof.json"]
            or original_run["integration"] != "COMPLETE" or original_run["conformance"] != "FAIL"
            or not proof_satisfied(engine, recorded_proof)
            or (migrated and not legacy_proof_ok(engine, recorded_proof, archived=True))):
        raise ValueError("retained counterexample has inconsistent proof or scenario evidence")
    matches = [c for c in scenarios if c["scenario_id"] == case_id]
    observations = [r for r in original_run["cases"] if r["scenario_id"] == case_id and r["status"] == "FAIL"]
    if len(matches) != 1 or len(observations) != 1:
        raise ValueError("expected one retained counterexample with the requested ID")
    contract.validate_case(matches[0])
    retained = trial_identity(contract, variant, engine, recorded_proof)
    if migrated:
        retained = legacy_trial(retained, contract, engine, cancellation=True)
    elif prior:
        retained = prior_identity(retained)
    if original_run["identity"] != retained:
        raise ValueError("retained counterexample has inconsistent identity")
    with tempfile.TemporaryDirectory(prefix="vah-replay-") as tmp:
        proof, oracle = prepare_engine(engine, Path(tmp) / engine, tools)
        if not proof_satisfied(engine, proof) or oracle is None:
            raise ValueError("engine proof or model identity could not be reproduced")
        fresh = trial_identity(contract, variant, engine, proof)
        case, failure = matches[0], observations[0]
        if migrated:
            if not same_replay_tools(retained, fresh):
                raise ValueError("engine proof or model identity could not be reproduced")
            case, failure = canonical_case(case), canonical_failure(failure)
        elif retained != (prior_identity(fresh) if prior else fresh):
            raise ValueError("engine proof or model identity could not be reproduced")
        result = replay_trial(contract, oracle, case, failure, variant, transition_table(contract))
        if migrated:
            result["migration"] = "CANCELLED-to-CANCELED"
        return result
