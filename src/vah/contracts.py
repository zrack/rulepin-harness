"""Load the registered synthetic workflow contract and validate its wire shapes."""

import hashlib
import json
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator


class ContractError(ValueError):
    """The manifest or a canonical value falls outside its contract."""


def canonical_state(state: str) -> str:
    return "CANCELED" if state == "CANCELLED" else state


def canonical_observation(observation: dict) -> dict:
    return {**observation, "state": canonical_state(observation["state"])}


def canonical_case(case: dict) -> dict:
    normalized = {**case, "initial_state": canonical_observation(case["initial_state"])}
    if "expected_observations" in case:
        normalized["expected_observations"] = [
            canonical_observation(row) for row in case["expected_observations"]
        ]
    return normalized


def bundle_digest(hashes: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(hashes, sort_keys=True).encode("utf-8")).hexdigest()


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ContractError("duplicate JSON object key")
        result[key] = value
    return result


def _invalid_constant(_: str) -> None:
    raise ContractError("non-finite JSON number")


def _parse(data: bytes, label: str) -> Any:
    try:
        return json.loads(
            data.decode("utf-8"), object_pairs_hook=_unique_keys, parse_constant=_invalid_constant
        )
    except (ValueError, RecursionError) as error:
        raise ContractError(f"{label}: invalid JSON ({type(error).__name__})") from error


def _validate(validator: Draft202012Validator, value: Any, label: str) -> None:
    error = next(validator.iter_errors(value), None)
    if error is not None:
        # Echo only schema paths and keywords. An instance may contain unexpected data.
        scope = "/".join(str(part) for part in error.absolute_schema_path)
        raise ContractError(f"{label}: violates {scope}")


@dataclass(frozen=True)
class Contract:
    manifest: dict
    examples: tuple[dict, ...]
    digest: str
    artifact_hashes: dict[str, str]
    _scenario: Draft202012Validator
    _input: Draft202012Validator
    _observation: Draft202012Validator

    def validate_input(self, payload: Any) -> None:
        _validate(self._input, payload, "cancel input")

    def validate_observation(self, observation: Any) -> None:
        _validate(self._observation, observation, "workflow observation")

    def validate_case(self, case: Any) -> None:
        _validate(self._scenario, case, "scenario")
        steps = case["steps"]
        if len(steps) > self.manifest["limits"]["max_sequence_length"]:
            raise ContractError("scenario exceeds the contract sequence budget")
        self.validate_observation(case["initial_state"])
        for step in steps:
            self.validate_input(step["input"])
        if "expected_observations" in case:
            observations = case["expected_observations"]
            if len(observations) != len(steps):
                raise ContractError("scenario needs one expected observation per step")
            for observation in observations:
                self.validate_observation(observation)


def _check_goldens(contract: Contract) -> None:
    if len(contract.examples) > contract.manifest["limits"]["max_examples"]:
        raise ContractError("case budget cannot cover the required golden examples")
    ids = set()
    states = []
    for example in contract.examples:
        contract.validate_case(example)
        if "expected_observations" not in example or len(example["steps"]) < 2:
            raise ContractError("golden examples must declare results for repeated cancellation")
        ids.add(example["scenario_id"])
        states.append(canonical_state(example["initial_state"]["state"]))
    if len(ids) != 4 or sorted(states) != ["CANCELED", "COMPLETED", "QUEUED", "RUNNING"]:
        raise ContractError("four unique golden scenarios must cover the four starting states")


def _manifest_bytes(path: Path) -> bytes:
    try:
        if not path.is_file():
            raise ContractError("contract must be a readable file")
        with path.open("rb") as stream:
            data = stream.read(65537)
    except OSError as error:
        raise ContractError("cannot read contract file") from error
    if len(data) > 65536:
        raise ContractError("contract exceeds the 64 KiB manifest limit")
    return data


def load_contract(path: str | Path | None = None) -> Contract:
    """Use a supplied manifest or the built-in one with the registered schemas and goldens.

    Resource names are fixed by the profile. External manifests cannot inject paths,
    schemas, destinations, or checker commands.
    """
    root = files("vah").joinpath("data", "workflow_cancel")
    names = (
        "contract.schema.json", "input.schema.json", "observation.schema.json",
        "scenario.schema.json", "examples.json",
    )
    try:
        sources = {name: root.joinpath(name).read_bytes() for name in names}
        sources["contract.json"] = (
            root.joinpath("contract.json").read_bytes() if path is None else _manifest_bytes(Path(path))
        )
    except OSError as error:
        raise ContractError("cannot read registered contract resources") from error
    parts = {name: _parse(data, name) for name, data in sources.items()}
    manifest = parts["contract.json"]
    _validate(Draft202012Validator(parts["contract.schema.json"]), manifest, "manifest")
    # JSON Schema's integer type also permits 2.0. Budgets are used as Python counts.
    if any(type(value) is not int for value in manifest["limits"].values()):
        raise ContractError("execution budgets must be integer counts")
    if not isinstance(parts["examples.json"], list):
        raise ContractError("golden examples must be a JSON array")
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in sources.items()}
    digest = bundle_digest(hashes)
    contract = Contract(
        manifest=manifest, examples=tuple(parts["examples.json"]), digest=digest, artifact_hashes=hashes,
        _scenario=Draft202012Validator(parts["scenario.schema.json"]),
        _input=Draft202012Validator(parts["input.schema.json"]),
        _observation=Draft202012Validator(parts["observation.schema.json"]),
    )
    _check_goldens(contract)
    return contract
