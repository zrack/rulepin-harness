import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from vah.engines import lean


SOURCE = Path(__file__).resolve().parents[1] / "contracts/workflow-cancel/lean"
EXECUTABLE = os.environ.get("VAH_LEAN")


class LeanProfileTests(TestCase):
    def test_unavailable_tool_cannot_supply_a_proof_or_oracle(self):
        with TemporaryDirectory() as temp:
            result, oracle = lean.prepare(SOURCE, Path(temp), {})
        self.assertEqual(result["status"], "UNAVAILABLE")
        self.assertIsNone(oracle)

    def test_checked_profile_files_match_reviewed_sources(self):
        self.assertEqual({name: lean._digest(SOURCE / name) for name in lean.MODULES}, lean.SOURCE_PINS)

    @skipUnless(EXECUTABLE, "Set VAH_LEAN to the pinned Darwin arm64 executable")
    def test_actual_kernel_and_bridge_detect_changed_runtime(self):
        with TemporaryDirectory() as temp:
            work = Path(temp)
            result, oracle = lean.prepare(SOURCE, work, {"lean": Path(EXECUTABLE)})
            self.assertEqual(result["status"], "VERIFIED", result)
            self.assertEqual(result["checks"]["negative"]["status"], "REJECTED")
            self.assertTrue(result["bridge_golden"]["passed"])
            data = [{"initial_state": {"state": "COMPLETED"}, "steps": [{"operation": "cancel", "input": {}}]}]
            self.assertEqual(oracle(data), [[{"state": "COMPLETED"}]])
            (work / "restored" / "Bridge.lean").write_text("changed")
            with self.assertRaisesRegex(ValueError, "changed"):
                oracle(data)

    @skipUnless(EXECUTABLE, "Set VAH_LEAN to the pinned Darwin arm64 executable")
    def test_real_theorem_audit_rejects_new_axiom_and_warning_as_error_rejects_sorry(self):
        modules = {name: (SOURCE / name).read_text() for name in lean.MODULES}
        original = "theorem cancel_03 : cancel .completed = .completed := rfl"
        for proof, marker in (
            ("axiom ownAssumption : cancel .completed = .completed\n"
             "theorem cancel_03 : cancel .completed = .completed := ownAssumption", "ownAssumption"),
            ("theorem cancel_03 : cancel .completed = .completed := by sorry", "sorry"),
        ):
            with self.subTest(marker=marker), TemporaryDirectory() as temp:
                changed = {**modules, "Laws.lean": modules["Laws.lean"].replace(original, proof)}
                # Exercise the kernel-facing checks independently of the earlier source-pin rejection.
                result = lean._check(Path(EXECUTABLE).resolve(), Path(temp) / "probe", changed)
                self.assertEqual(result["status"], "FAIL", result)
                last = result["commands"][-1]
                self.assertIn(marker, last["stdout"] + last["stderr"])
