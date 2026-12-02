from unittest import TestCase
from unittest.mock import patch

from vah.target import TargetError, local_target


class LocalTargetTests(TestCase):
    def test_correct_service_cancels_twice_from_each_initial_state(self):
        with local_target() as target:
            for state, expected in (
                ("QUEUED", "CANCELED"), ("RUNNING", "CANCELED"),
                ("CANCELED", "CANCELED"), ("CANCELLED", "CANCELED"), ("COMPLETED", "COMPLETED"),
            ):
                with self.subTest(state=state):
                    target.reset(state)
                    self.assertEqual(target.execute("cancel", {}), {"state": expected})
                    self.assertEqual(target.execute("cancel", {}), {"state": expected})

    def test_mutant_services_exhibit_independent_repeatable_faults(self):
        for variant, initial, expected in (
            ("M1", "QUEUED", ["QUEUED"]),
            ("M2", "COMPLETED", ["CANCELED"]),
            ("M3", "RUNNING", ["CANCELED", "RUNNING"]),
        ):
            with self.subTest(variant=variant), local_target(variant) as target:
                for _ in range(2):
                    target.reset(initial)
                    observed = [target.execute("cancel", {}) for _ in expected]
                    self.assertEqual(observed, [{"state": state} for state in expected])

    def test_runs_use_independent_state_and_end_with_a_closed_adapter(self):
        with local_target() as left, local_target() as right:
            left.reset("COMPLETED")
            with self.assertRaisesRegex(TargetError, "HTTP 409"):
                right.execute("cancel", {})
            right.reset("RUNNING")
            self.assertEqual(right.execute("cancel", {}), {"state": "CANCELED"})
            self.assertEqual(left.execute("cancel", {}), {"state": "COMPLETED"})
        with self.assertRaisesRegex(TargetError, "closed"):
            left.execute("cancel", {})

    def test_invalid_profiles_and_limits_are_rejected_before_starting_fixture(self):
        with patch("vah.target.WorkflowFixture") as fixture:
            for invalid in (
                {"profile": "other"}, {"variant": "other"}, {"timeout_ms": False},
                {"timeout_ms": 0}, {"timeout_ms": 10001}, {"max_response_bytes": 65537},
            ):
                with self.subTest(invalid=invalid), self.assertRaises(TargetError), local_target(**invalid):
                    self.fail("invalid target profile started")
            fixture.assert_not_called()

    def test_only_enrolled_inputs_are_sent_over_the_wire(self):
        with local_target() as target, patch("vah.target.HTTPConnection") as connection:
            with self.assertRaises(TargetError):
                target.execute("/reset", {})
            with self.assertRaises(TargetError):
                target.execute("cancel", {"url": "arbitrary destination"})
            with self.assertRaises(TargetError):
                target.reset("UNKNOWN")
            connection.assert_not_called()

    def test_real_response_is_bounded(self):
        with local_target(max_response_bytes=4) as target:
            with self.assertRaisesRegex(TargetError, "response exceeds"):
                target.reset("RUNNING")

    def test_redirect_and_timeout_stop_without_reading_or_disclosing_target_data(self):
        with local_target() as target, patch("vah.target.HTTPConnection") as connection:
            client = connection.return_value
            response = client.getresponse.return_value
            response.status = 302
            with self.assertRaisesRegex(TargetError, "^Fixture returned HTTP 302$"):
                target.execute("cancel", {})
            client.request.assert_called_once()
            response.read.assert_not_called()
            client.getresponse.side_effect = TimeoutError("untrusted response data")
            with self.assertRaisesRegex(TargetError, "^Fixture request timed out$"):
                target.execute("cancel", {})
