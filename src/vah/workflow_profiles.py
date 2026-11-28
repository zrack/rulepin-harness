"""Bind each enrolled workflow to its independent contract, target, oracles and proof policy."""

import hashlib
import sys
import sysconfig
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from importlib import import_module
from pathlib import Path

from . import matrix as cancellation
from .contracts import Contract
from .engine_registry import METHODS, prepare_engine, proof_satisfied
from .engines import bend, dafny, lean, loan_bend, loan_dafny, loan_lean
from .loan_contract import freeze_library, load_library
from .loan_oracle import python_batch
from .loan_target import compare_loan, library_target

NAMES = ("cancellation", "library-loan")
PACKAGE = Path(__file__).parent
LOAN_COUNTEREXAMPLES = {"M1": ("reserve-then-checkout", "LOAN-01"),
                        "M2": ("checkout-then-reserve", "LOAN-02"),
                        "M3": ("loan-cycle", "LOAN-03")}


def source_hashes(names):
    return {name: hashlib.sha256((PACKAGE / name).read_bytes()).hexdigest() for name in names}


def prepare_loan(engine, work, tools):
    if engine == "python":
        return {"status": "NOT_CONFIGURED", "method": METHODS["python"], "versions": {"python": sys.version.split()[0]},
                "checks": {}, "build_seconds": 0, "source_hashes": source_hashes(["loan_oracle.py"]),
                "assumptions": ["Independent in-process Python transition function."],
                "limitations": ["Conventional reference without formal proof."]}, python_batch
    if engine not in ("bend", "dafny", "lean"):
        raise ValueError("unregistered library engine")
    source = PACKAGE.parents[1] / "contracts" / "library-loan" / engine
    if not source.is_dir():
        source = Path(sysconfig.get_path("data")) / "share/verified-application-harness/library-loan" / engine
    adapter = import_module(f".engines.loan_{engine}", __package__)
    return adapter.prepare(source, work, tools)


def prepare_cancel(engine, work, tools):
    report, oracle = prepare_engine(engine, work, tools)
    if engine == "python":
        report["source_hashes"] = source_hashes(["oracle.py"])
    return report, oracle


def workflow_proof_ok(workflow, engine, report):
    if not proof_satisfied(engine, report):
        return False
    library = workflow == "library-loan"
    if engine == "python":
        expected = source_hashes(["loan_oracle.py" if library else "oracle.py"])
    elif library:
        if report.get("law_ids") != ["LOAN-01", "LOAN-02", "LOAN-03"]:
            return False
        expected = {"bend": loan_bend.SOURCE_PINS, "dafny": loan_dafny.PINS, "lean": loan_lean.SOURCE_PINS}[engine]
    else:
        expected = {"bend": bend.INPUT_PINS, "dafny": dafny.PINS, "lean": lean.SOURCE_PINS}[engine]
    observed = report.get("source_hashes", {})
    return all(observed.get(name) == digest for name, digest in expected.items())


def loan_identity(contract, variant, engine, proof):
    identity = cancellation.trial_identity(contract, variant, engine, proof)
    components = source_hashes(["loan_target.py", "target.py", "fixture.py", "workflow_matrix.py"])
    identity.update(target_sha256=components["loan_target.py"], adapter_sha256=components["target.py"],
                    runner_sha256=components["workflow_matrix.py"], components=components)
    if engine == "python":
        identity["oracle"]["sources"] = source_hashes(["loan_oracle.py"])
    else:
        name = f"engines/loan_{engine}.py"
        identity["oracle"]["adapter"].update(source_hashes([name]))
    return identity


@dataclass(frozen=True)
class WorkflowProfile:
    name: str
    contract: Contract
    freeze: Callable
    prepare: Callable
    proof_ok: Callable
    transitions: Callable
    counterexamples: dict
    target: Callable
    compare: Callable
    trial_identity: Callable

    def project_identity(self, contract):
        identity = cancellation.project_identity(contract)
        name = {"cancellation": "workflow-cancel", "library-loan": "library-loan"}[self.name]
        identity.update(format="vah.workflow-profile/2", workflow=self.name, profile=name + "-engine-comparison/2")
        files = ["workflow_profiles.py", "workflow_matrix.py", "matrix_store.py"]
        files += (["loan_contract.py", "loan_target.py", "loan_oracle.py"] if self.name == "library-loan"
                  else ["scenarios.py"])
        identity["implementation"].update(source_hashes(files))
        return identity


def get_profile(workflow):
    if workflow == "cancellation":
        return WorkflowProfile(workflow, cancellation.load_contract(), cancellation.freeze_scenarios, prepare_cancel,
                               partial(workflow_proof_ok, workflow), cancellation.transition_table, cancellation.COUNTEREXAMPLES,
                               cancellation.local_target, cancellation.compare_case, cancellation.trial_identity)
    if workflow == "library-loan":
        return WorkflowProfile(workflow, load_library(), freeze_library, prepare_loan, partial(workflow_proof_ok, workflow),
                               lambda c: c.manifest["operations"], LOAN_COUNTEREXAMPLES,
                               library_target, compare_loan, loan_identity)
    raise ValueError("unregistered matrix workflow")
