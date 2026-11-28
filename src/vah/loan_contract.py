"""Versioned library rules, independent golden traces, and bounded scenario generation."""

import hashlib
import json
from importlib.metadata import version
from importlib.resources import files

from hypothesis import Phase, given, seed, settings, strategies as st
from jsonschema import Draft202012Validator

from .contracts import Contract, ContractError


def canonical(manifest, name, initial, operations, expected):
    return {"scenario_id": name, "contract_id": manifest["id"], "contract_version": manifest["version"],
            "initial_state": {"state": initial}, "steps": [{"operation": op, "input": {}} for op in operations],
            "expected_observations": [{"state": state} for state in expected]}


def expected_states(manifest, state, operations):
    observed = []
    for op in operations:
        state = manifest["operations"][op]["transitions"][state]
        observed.append(state)
    return observed


def load_library():
    root = files("vah").joinpath("data", "library_loan")
    sources = {name: root.joinpath(name).read_bytes() for name in ("contract.json", "examples.json", "scenario.schema.json")}
    rules, examples = (json.loads(sources[name]) for name in ("contract.json", "examples.json"))
    states = set(rules["states"])
    operations = rules["operations"]
    expected_laws = {"reserve": "LOAN-01", "checkout": "LOAN-02", "return": "LOAN-03"}
    if ({op: rule["law"] for op, rule in operations.items()} != expected_laws
            or states != {"AVAILABLE", "HELD", "CHECKED_OUT"}):
        raise ContractError("library contract has unregistered operations, laws or states")
    if any(set(op["transitions"]) != states or set(op["transitions"].values()) - states for op in operations.values()):
        raise ContractError("incomplete library transition table")
    observation = {"type": "object", "required": ["state"], "additionalProperties": False,
                   "properties": {"state": {"enum": rules["states"]}}}
    goldens = tuple(canonical(rules, g["id"], g["start"], g["operations"], g["expected"]) for g in examples)
    hashes = {name: hashlib.sha256(content).hexdigest() for name, content in sources.items()}
    contract = Contract(rules, goldens, hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest(),
                        hashes, Draft202012Validator(json.loads(sources["scenario.schema.json"])),
                        Draft202012Validator({"type": "object", "maxProperties": 0}), Draft202012Validator(observation))
    covered = set()
    for example, case in zip(examples, goldens, strict=True):
        contract.validate_case(case)
        if expected_states(rules, example["start"], example["operations"]) != example["expected"]:
            raise ContractError("library golden trace contradicts its transition table")
        before = [example["start"], *example["expected"][:-1]]
        covered.update(zip(before, example["operations"], strict=True))
    if covered != {(s, op) for s in states for op in operations} or len({g["id"] for g in examples}) != len(goldens):
        raise ContractError("library goldens must have unique IDs and cover all nine transitions")
    return contract


def freeze_library(contract, count, generation_seed):
    rules = contract.manifest
    if (type(count) is not int or type(generation_seed) is not int
            or not 1 <= count <= rules["limits"]["max_examples"] or not 0 <= generation_seed < 2**32):
        raise ValueError("invalid scenario generation budget or seed")
    cases = list(contract.examples)
    actions = st.lists(st.sampled_from(tuple(rules["operations"])), min_size=1,
                       max_size=rules["limits"]["max_sequence_length"])

    @seed(generation_seed)
    @settings(max_examples=count, database=None, deadline=None, phases=(Phase.generate,))
    @given(st.sampled_from(rules["states"]), actions)
    def collect(initial, operations):
        name = f"generated-{len(cases) - len(contract.examples) + 1:03}"
        case = canonical(rules, name, initial, operations, expected_states(rules, initial, operations))
        contract.validate_case(case)
        cases.append(case)

    collect()
    if len(cases) != count + len(contract.examples):
        raise ValueError("library generator did not complete its requested batch")
    signatures = [(c["initial_state"]["state"], tuple(step["operation"] for step in c["steps"])) for c in cases]
    return {"generator": "hypothesis", "version": version("hypothesis"), "seed": generation_seed,
            "golden": len(contract.examples), "generated": count, "unique_inputs": len(set(signatures)),
            "initial_states": sorted({s for s, _ in signatures}),
            "mixed_operation_cases": sum(len(set(ops)) > 1 for _, ops in signatures),
            "adjacent_operation_pairs": sorted({a + "/" + b for _, ops in signatures for a, b in zip(ops, ops[1:])}),
            "cases": cases}
