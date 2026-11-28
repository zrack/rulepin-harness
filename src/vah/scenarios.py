"""Generate once, then persist the concrete cases for every engine and replay."""

from importlib.metadata import version

from hypothesis import Phase, given, seed, settings, strategies as st


def freeze_scenarios(contract, count: int, generation_seed: int):
    if not 1 <= count <= contract.manifest["limits"]["max_examples"]:
        raise ValueError("generated count exceeds the registered generation budget")
    if not 0 <= generation_seed < 2**32:
        raise ValueError("seed must be a 32-bit unsigned integer")
    transitions = {row["initial_state"]["state"]: row["expected_observations"][0]["state"]
                   for row in contract.examples}
    states = sorted(transitions)
    length_limit = contract.manifest["limits"]["max_sequence_length"]
    cases = list(contract.examples)

    @seed(generation_seed)
    @settings(max_examples=count, database=None, deadline=None, phases=(Phase.generate,))
    @given(st.integers(min_value=0, max_value=2**32 - 1))
    def collect(draw):
        # Many draws map to the same finite workflow. Report unique inputs separately.
        initial = states[draw % len(states)]
        length = 1 + (draw // len(states)) % length_limit
        state = initial
        observations = []
        for _ in range(length):
            state = transitions[state]
            observations.append({"state": state})
        case = {
            "scenario_id": f"generated-{len(cases) - len(contract.examples) + 1:03}",
            "contract_id": contract.manifest["id"], "contract_version": contract.manifest["version"],
            "initial_state": {"state": initial}, "steps": [{"operation": "cancel", "input": {}} for _ in range(length)],
            "expected_observations": observations,
        }
        contract.validate_case(case)
        cases.append(case)

    collect()
    if len(cases) != len(contract.examples) + count:
        raise ValueError("scenario generator returned fewer attempts than required")
    return {"generator": "hypothesis", "version": version("hypothesis"), "seed": generation_seed,
            "golden": len(contract.examples), "generated": count,
            "unique_inputs": len({(c["initial_state"]["state"], len(c["steps"])) for c in cases}),
            "initial_states": sorted({c["initial_state"]["state"] for c in cases}), "cases": cases}
