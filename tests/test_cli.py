import subprocess
import sys
import sysconfig
from importlib.metadata import version
from pathlib import Path
from unittest import TestCase


class BootstrapCliTests(TestCase):
    def test_installed_command_reports_distribution_version(self):
        executable = Path(sysconfig.get_path("scripts")) / "vah"
        result = subprocess.run([executable, "--version"], capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.strip(), f"vah {version('verified-application-harness')}")

    def test_module_displays_help(self):
        result = subprocess.run(
            [sys.executable, "-m", "vah", "--help"], capture_output=True, text=True, check=True
        )
        self.assertIn("--version", result.stdout)
        self.assertIn("Verified Application Harness", result.stdout)

    def test_undeclared_target_returns_usage_error(self):
        result = subprocess.run([sys.executable, "-m", "vah", "run", "--target", "external"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("run", result.stderr)
