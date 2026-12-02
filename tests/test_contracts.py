import copy
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from vah.contracts import ContractError, load_contract
from vah.oracle import PythonOracle


class ContractTests(TestCase):
    def setUp(self):
        self.contract = load_contract()

    def load_manifest(self, manifest):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "contract.json"
            path.write_text(json.dumps(manifest))
            return load_contract(path)

    def test_golden_table_agrees_with_independent_stateful_oracle(self):
        states = {}
        for case in self.contract.examples:
            model = PythonOracle(case["initial_state"])
            observations = [model.step(step["operation"], step["input"]) for step in case["steps"]]
            self.assertEqual(observations, case["expected_observations"])
            states[case["initial_state"]["state"]] = [item["state"] for item in observations]
        self.assertEqual(states, {
            "QUEUED": ["CANCELED", "CANCELED"], "RUNNING": ["CANCELED", "CANCELED"],
            "CANCELED": ["CANCELED", "CANCELED"], "COMPLETED": ["COMPLETED", "COMPLETED"],
        })

    def test_manifest_rejects_scope_expansion_and_weakened_comparison(self):
        changes = [
            {"target_profile": "unregistered"},
            {"url": "unused"},
            {"operation": "delete"},
            {"input_schema": "../input.json"},
            {"laws": ["CANCEL-04"]},
            {"comparison": {"mode": "exact", "fields": []}},
            {"version": "2.0.0"},
        ]
        for change in changes:
            with self.subTest(change=change), self.assertRaises(ContractError):
                self.load_manifest(self.contract.manifest | change)

    def test_budget_must_allow_safe_execution_and_all_golden_cases(self):
        for key, value in [
            ("timeout_ms", 0), ("max_response_bytes", 65537), ("max_examples", 3),
            ("max_sequence_length", 1), ("concurrency", True), ("max_examples", 4.0),
        ]:
            limits = self.contract.manifest["limits"] | {key: value}
            with self.subTest(key=key, value=value), self.assertRaises(ContractError):
                self.load_manifest(self.contract.manifest | {"limits": limits})

    def test_explicit_proof_policy_is_bound_by_digest(self):
        manifest = copy.deepcopy(self.contract.manifest)
        original = self.load_manifest(manifest)
        manifest["reference_model"]["proof_policy"] = "verdict_required"
        required = self.load_manifest(manifest)
        self.assertNotEqual(required.digest, original.digest)
        self.assertEqual(required.artifact_hashes["examples.json"], original.artifact_hashes["examples.json"])
        self.assertEqual(
            required.artifact_hashes["contract.json"], hashlib.sha256(json.dumps(manifest).encode()).hexdigest()
        )

    def test_duplicate_keys_and_large_or_missing_manifest_fail_closed(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "contract.json"
            with self.assertRaises(ContractError):
                load_contract(path)
            text = json.dumps(self.contract.manifest)
            for invalid in [text.replace('"id":', '"id":"ignored","id":'), " " * 65537]:
                path.write_text(invalid)
                with self.assertRaises(ContractError):
                    load_contract(path)

    def test_case_and_observation_validation_preserve_declared_fields(self):
        example = self.contract.examples[0]
        for change in [
            {"scenario_id": "../outside"}, {"scenario_id": "name\n"},
            {"contract_version": "wrong"}, {"initial_state": {"state": "NEW"}},
            {"steps": []}, {"steps": example["steps"] * 6},
            {"steps": [{"operation": "cancel", "input": {"id": 12}}]},
            {"expected_observations": [{"state": "CANCELED"}]}, {"unknown": True},
        ]:
            with self.subTest(change=change), self.assertRaises(ContractError):
                self.contract.validate_case(example | change)
        for invalid in [None, {}, {"state": 1}, {"state": "COMPLETED", "secret": "hidden-value"}]:
            with self.subTest(value=invalid), self.assertRaises(ContractError) as caught:
                self.contract.validate_observation(invalid)
            self.assertNotIn("hidden-value", str(caught.exception))

    def test_missing_or_duplicate_required_golden_state_rejected_at_load(self):
        from importlib.resources import files

        with TemporaryDirectory() as directory:
            root = Path(directory)
            resources = root / "data" / "workflow_cancel"
            resources.mkdir(parents=True)
            for source in files("vah").joinpath("data", "workflow_cancel").iterdir():
                (resources / source.name).write_bytes(source.read_bytes())
            examples = list(self.contract.examples)
            invalid_groups = [[], examples[:-1], examples[:3] + [examples[0]]]
            for group in invalid_groups:
                (resources / "examples.json").write_text(json.dumps(group))
                with self.subTest(group=len(group)), patch("vah.contracts.files", return_value=root):
                    with self.assertRaises(ContractError):
                        load_contract()

    def test_oracle_instances_maintain_independent_state(self):
        one = PythonOracle({"state": "QUEUED"})
        other = PythonOracle({"state": "COMPLETED"})
        previous = one.step("cancel", {})
        previous["state"] = "RUNNING"
        self.assertEqual(other.step("cancel", {}), {"state": "COMPLETED"})
        self.assertEqual(one.step("cancel", {}), {"state": "CANCELED"})
        with self.assertRaises(ValueError):
            one.step("resume", {})

    def test_legacy_state_is_accepted_by_the_contract_and_oracle(self):
        legacy = {"state": "CANCELLED"}
        self.contract.validate_observation(legacy)
        oracle = PythonOracle(legacy)
        self.assertEqual(oracle.step("cancel", {}), {"state": "CANCELED"})
        self.assertEqual(legacy, {"state": "CANCELLED"})
