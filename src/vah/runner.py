"""Compare golden-checked Python oracle results with the synthetic HTTP fixture."""

import hashlib
from datetime import UTC, datetime
from importlib.metadata import version
from importlib.resources import files
from pathlib import Path
from uuid import uuid4

from .contracts import ContractError, bundle_digest, canonical_case, canonical_observation, canonical_state
from .evidence import EvidenceError, load_run, save_run
from .oracle import PythonOracle
from .replay_compat import PRIOR, RC1, legacy_run_identity
from .target import VARIANTS, TargetError, local_target


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def identities(contract, variant: str) -> dict:
    package = files("vah")
    def source_digest(name):
        return hashlib.sha256(package.joinpath(name).read_bytes()).hexdigest()
    return {
        "contract_id": contract.manifest["id"],
        "contract_version": contract.manifest["version"],
        "contract_sha256": contract.digest,
        "target_profile": contract.manifest["target_profile"],
        "variant": variant,
        "target_sha256": source_digest("fixture.py"),
        "adapter_sha256": source_digest("target.py"),
        "oracle": contract.manifest["reference_model"]["profile"],
        "oracle_sha256": source_digest("oracle.py"),
        "harness_version": version("verified-application-harness"),
        "runner_sha256": source_digest("runner.py"),
    }


def expected_steps(contract, scenario: dict) -> list[dict]:
    contract.validate_case(scenario)
    if "expected_observations" not in scenario:
        raise ContractError("golden evidence needs expected observations")
    try:
        oracle = PythonOracle(scenario["initial_state"])
        expected = [oracle.step(step["operation"], step["input"]) for step in scenario["steps"]]
    except ValueError as exc:
        raise ContractError("the Python oracle rejected a validated scenario") from exc
    if expected != [canonical_observation(row) for row in scenario["expected_observations"]]:
        raise ContractError("the Python oracle disagrees with the golden observations")
    return expected


def compare_case(contract, target, scenario, expected, transitions, result) -> None:
    observed_state = canonical_state(scenario["initial_state"]["state"])
    result["pending"] = {"phase": "reset"}
    target.reset(observed_state)
    previous = None
    for number, (step, wanted) in enumerate(zip(scenario["steps"], expected, strict=True), start=1):
        wanted = canonical_observation(wanted)
        result["pending"] = {"phase": "execute", "step": number,
                             "operation": step["operation"], "expected": wanted}
        actual = target.execute(step["operation"], step["input"])
        try:
            contract.validate_observation(actual)
        except ContractError as exc:
            # An invalid response may contain unexpected, sensitive data.
            result["pending"]["phase"] = "validate_observation"
            raise TargetError("target observation failed its declared schema") from exc
        actual = canonical_observation(actual)
        # Use observed before/after states to attribute a law. Once the target
        # diverges, subsequent wire mismatches need not violate a fresh law.
        legal_next = transitions[observed_state]
        laws = []
        if actual["state"] != legal_next:
            laws.append({"QUEUED": "CANCEL-01", "RUNNING": "CANCEL-01",
                         "CANCELED": "CANCEL-02", "COMPLETED": "CANCEL-03"}[observed_state])
        if previous is not None and actual != previous:
            laws.append("CANCEL-04")
        diff = None
        if actual != wanted or laws:
            expected_value = wanted["state"]
            if actual == wanted:
                expected_value = legal_next if actual["state"] != legal_next else previous["state"]
            diff = {"field": "state", "law_ids": laws, "expected": expected_value,
                    "actual": actual["state"]}
        result["observations"].append({"step": number, "expected": wanted, "actual": actual, "diff": diff})
        observed_state, previous = actual["state"], actual
    del result["pending"]
    result["status"] = "FAIL" if any(row["diff"] for row in result["observations"]) else "PASS"


def execute(contract, variant: str, root: Path, *, saved_case=None, parent=None):
    if variant not in VARIANTS:
        raise EvidenceError("unknown synthetic target variant")
    scenarios = contract.examples if saved_case is None else [saved_case]
    manifest = contract.manifest
    limits = manifest["limits"]
    report = {
        "format": 1, "run_id": str(uuid4()), "started_at": utc_now(), "replay_of": parent,
        "identity": identities(contract, variant), "limits": limits,
        "source": "golden" if parent is None else "retained-case",
        "proof": {"status": "NOT_CONFIGURED", "policy": manifest["reference_model"]["proof_policy"]},
        "conformance": "INCONCLUSIVE", "integration": "NOT_RUN", "cases": [],
    }
    try:
        if not scenarios or len(scenarios) > limits["max_examples"]:
            raise ContractError("required examples are empty or exceed the case budget")
        predictions = [expected_steps(contract, case) for case in scenarios]
        transitions = {canonical_state(case["initial_state"]["state"]):
                       canonical_state(case["expected_observations"][0]["state"])
                       for case in contract.examples}
        with local_target(variant, profile=manifest["target_profile"], timeout_ms=limits["timeout_ms"],
                          max_response_bytes=limits["max_response_bytes"]) as target:
            for case, expected in zip(scenarios, predictions, strict=True):
                case = canonical_case(case)
                result = {"scenario": case, "status": "INCONCLUSIVE", "observations": []}
                report["cases"].append(result)
                compare_case(contract, target, case, expected, transitions, result)
        report["integration"] = "COMPLETE"
        report["conformance"] = "FAIL" if any(c["status"] == "FAIL" for c in report["cases"]) else "PASS"
    except ContractError:
        report["error"] = "Invalid scenario, case budget, or oracle disagreement with the golden contract"
    except (TargetError, OSError) as exc:
        report["integration"] = "ERROR"
        report["error"] = str(exc) if isinstance(exc, TargetError) else "Local fixture unavailable"
    report["counts"] = {
        "required": len(scenarios), "started": len(report["cases"]),
        "completed": sum(case["status"] in ("PASS", "FAIL") for case in report["cases"]),
        "mismatched_cases": sum(any(row["diff"] for row in case["observations"]) for case in report["cases"]),
        "observations": sum(len(case["observations"]) for case in report["cases"]),
    }
    if report["integration"] != "COMPLETE":
        code = 2
    elif report["proof"]["policy"] == "verdict_required":
        code = 3
    else:
        code = int(report["conformance"] == "FAIL")
    report.update(finished_at=utc_now(), exit_code=code)
    return report, save_run(root, report)


def replay(contract, root: Path, run_id: str, case_id: str):
    record = load_run(root, run_id)
    if record.get("kind") == "rulepin.external-run/1":
        raise EvidenceError("use replay --project rulepin.json with the original trusted --registry")
    try:
        variant = record["identity"]["variant"]
        current = identities(contract, variant)
        legacy = (record["identity"] != current and contract.digest == bundle_digest(contract.artifact_hashes)
                  and record["identity"] == legacy_run_identity(current, contract))
        known = record["identity"] in (current, PRIOR.identity(current), RC1.identity(current))
        if variant not in VARIANTS or not (known or legacy):
            raise EvidenceError("contract or implementation identity differs from the retained run")
        matches = [entry["scenario"] for entry in record["cases"]
                   if entry["scenario"]["scenario_id"] == case_id]
        if len(matches) != 1:
            raise EvidenceError("expected one saved scenario with the requested case ID")
        # Validate before recording anything from the untrusted evidence file.
        contract.validate_case(matches[0])
    except (KeyError, TypeError) as exc:
        raise EvidenceError("invalid saved run contents") from exc
    parent = {"run_id": run_id, "case": case_id}
    if legacy:
        parent["migration"] = "CANCELLED-to-CANCELED"
    return execute(contract, variant, root, saved_case=matches[0], parent=parent)
