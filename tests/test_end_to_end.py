"""End-to-end tests through the command line using the demo wheels."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAKE_DEMO = ROOT / "examples" / "make_demo.py"


def run_process(args: list[str]) -> subprocess.CompletedProcess[str]:
    """Run a Python subprocess with the source tree importable."""
    env = os.environ.copy()
    existing_pythonpath = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(ROOT) if not existing_pythonpath else str(ROOT) + os.pathsep + existing_pythonpath
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        args,
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=False,
    )


def run_cli(args: list[object]) -> subprocess.CompletedProcess[str]:
    """Run the wheelchorus command as a module."""
    return run_process([sys.executable, "-B", "-m", "wheelchorus", *(str(arg) for arg in args)])


class EndToEndTests(unittest.TestCase):
    """Use real generated wheels without touching the network."""

    def make_demo(self, fixed: bool = False) -> Path:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        output_dir = Path(temporary.name) / "wheels"
        command = [sys.executable, "-B", str(MAKE_DEMO)]
        if fixed:
            command.append("--fixed")
        command.append(str(output_dir))
        result = run_process(command)
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertEqual(result.stderr, "")
        wheels = sorted(output_dir.glob("*.whl"))
        self.assertEqual(len(wheels), 3)
        return output_dir

    def test_divergent_demo_json_reports_witness(self) -> None:
        demo_dir = self.make_demo()
        result = run_cli([demo_dir, "--format", "json"])
        self.assertEqual(result.returncode, 1, msg=result.stderr)
        self.assertEqual(result.stderr, "")
        payload = json.loads(result.stdout)
        self.assertEqual(
            sorted(payload),
            ["consistent", "groups", "name", "schema_version", "version", "witnesses"],
        )
        self.assertIs(type(payload["schema_version"]), int)
        self.assertEqual(payload["schema_version"], 1)
        self.assertIs(payload["consistent"], False)
        self.assertEqual(payload["name"], "chorusdemo")
        self.assertEqual(payload["version"], "1.0")
        self.assertEqual(len(payload["groups"]), 2)
        self.assertEqual(sum(len(group["artifacts"]) for group in payload["groups"]), 3)
        for group in payload["groups"]:
            self.assertEqual(sorted(group), ["artifacts", "label", "profile"])
            self.assertEqual(sorted(group["profile"]), ["extras", "requirements", "requires_python"])
            for artifact in group["artifacts"]:
                self.assertEqual(sorted(artifact), ["filename", "metadata_sha256"])

        witnesses = payload["witnesses"]
        self.assertTrue(witnesses)
        witness = witnesses[0]
        self.assertEqual(sorted(witness), ["environment", "left", "left_only", "right", "right_only"])
        labels = {group["label"] for group in payload["groups"]}
        self.assertIn(witness["left"], labels)
        self.assertIn(witness["right"], labels)
        environment = witness["environment"]
        self.assertIn("extra", environment)
        self.assertEqual(environment.get("sys_platform"), "win32")

        left_only = witness["left_only"]
        right_only = witness["right_only"]
        self.assertIsInstance(left_only, list)
        self.assertIsInstance(right_only, list)
        self.assertTrue(all(";" not in requirement for requirement in left_only + right_only))
        left_has_colorama = any(requirement.lower().startswith("colorama") for requirement in left_only)
        right_has_colorama = any(requirement.lower().startswith("colorama") for requirement in right_only)
        self.assertNotEqual(left_has_colorama, right_has_colorama)

    def test_fixed_demo_json_is_consistent(self) -> None:
        demo_dir = self.make_demo(fixed=True)
        result = run_cli([demo_dir, "--format", "json"])
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertEqual(result.stderr, "")
        payload = json.loads(result.stdout)
        self.assertIs(type(payload["schema_version"]), int)
        self.assertEqual(payload["schema_version"], 1)
        self.assertIs(payload["consistent"], True)
        self.assertEqual(len(payload["groups"]), 1)
        self.assertEqual(payload["witnesses"], [])

    def test_divergent_demo_default_text_output(self) -> None:
        demo_dir = self.make_demo()
        result = run_cli([demo_dir])
        self.assertEqual(result.returncode, 1, msg=result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertTrue(result.stdout.strip())
        self.assertNotIn("Traceback", result.stdout)

    def test_incomplete_input_is_usage_error_without_traceback(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            missing = Path(temporary) / "missing"
            result = run_cli([missing])
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertTrue(result.stderr.strip())
        self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
