import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

from vah.engines import dafny


SOURCE = Path(__file__).resolve().parents[1] / "contracts" / "workflow-cancel" / "dafny"


class DafnyAdapterTests(unittest.TestCase):
    def test_missing_verifier_produces_no_executable(self):
        with tempfile.TemporaryDirectory() as directory:
            report, oracle = dafny.prepare(SOURCE, Path(directory), {})
        self.assertEqual(report["status"], "UNAVAILABLE")
        self.assertIn("dafny", report["reason"])
        self.assertIsNone(oracle)

    def test_unapproved_assumption_or_changed_law_is_rejected_before_tools_run(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            shutil.copytree(SOURCE, source)
            law = source / "Laws.dfy"
            law.write_text(law.read_text().replace("lemma Cancel03()", "lemma {:axiom} Cancel03()"))
            report, oracle = dafny.prepare(source, root / "work", {})
        self.assertEqual(report["status"], "ERROR")
        self.assertIn("Laws.dfy", report["reason"])
        self.assertFalse(report["checks"])
        self.assertIsNone(oracle)

    def test_exit_zero_and_nonzero_unrelated_to_the_law_cannot_satisfy_the_checker(self):
        fake = {"timed_out": False, "truncated": False, "exit": 0,
                "output": "Dafny program verifier finished with 0 verified, 0 errors\n"}
        self.assertEqual(dafny._proof_status(fake, False), "ERROR")
        self.assertEqual(dafny._proof_status(dict(fake, exit=4, output="bad input"), True), "ERROR")

    @unittest.skipUnless(os.environ.get("VAH_TEST_DAFNY") and os.environ.get("VAH_TEST_Z3"),
                         "requires explicitly configured Dafny 4.11.0 and Z3 4.12.1")
    def test_actual_checker_rejects_only_cancel03_and_compiled_executable_matches_examples(self):
        tools = {"dafny": Path(os.environ["VAH_TEST_DAFNY"]), "z3": Path(os.environ["VAH_TEST_Z3"]),
                 "python": Path(os.environ.get("VAH_TEST_DAFNY_PYTHON", sys.executable))}
        with tempfile.TemporaryDirectory() as directory:
            report, oracle = dafny.prepare(SOURCE, Path(directory), tools)
            self.assertEqual(report["status"], "VERIFIED", report.get("reason"))
            self.assertEqual({k: v["status"] for k, v in report["checks"].items()},
                             {"valid": "PASS", "negative": "REJECTED", "restored": "PASS", "refactor": "PASS"})
            self.assertEqual(len({v["laws_sha256"] for v in report["checks"].values()}), 1)
            self.assertEqual(report["checks"]["valid"]["source_sha256"],
                             report["checks"]["restored"]["source_sha256"])
            states = ("QUEUED", "RUNNING", "CANCELLED", "COMPLETED")
            cases = [{"initial_state": {"state": state}, "steps": [{"operation": "cancel", "input": {}}] * 3}
                     for state in states]
            self.assertEqual(oracle(cases), [[{"state": answer}] * 3 for answer in
                                              ("CANCELLED", "CANCELLED", "CANCELLED", "COMPLETED")])
            program = Path(directory) / "Workflow-py" / "module_.py"
            program.write_text(program.read_text() + "\n# unexpected change\n")
            with self.assertRaisesRegex(ValueError, "differs from its verified build"):
                oracle(cases)
