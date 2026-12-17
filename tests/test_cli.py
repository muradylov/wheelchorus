"""Tests for the WheelChorus command line interface and renderers."""

from __future__ import annotations

import io
import json
import sys
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from wheelchorus import cli
from wheelchorus.model import Artifact, CheckError, Group, Profile, Report, Witness
from wheelchorus.render import render_text


SHA256 = "0" * 64
COMMON_REQUIREMENT = "requests>=2"


def artifact(filename: str) -> Artifact:
    return Artifact(filename=filename, metadata_sha256=SHA256)


def environment(extra: str = "") -> dict[str, str]:
    return {
        "implementation_name": "cpython",
        "implementation_version": "3.12.0",
        "os_name": "nt",
        "platform_machine": "AMD64",
        "platform_release": "11",
        "platform_system": "Windows",
        "platform_version": "10.0.22631",
        "python_full_version": "3.12.0",
        "python_version": "3.12",
        "platform_python_implementation": "CPython",
        "extra": extra,
    }


def consistent_report() -> Report:
    profile = Profile(
        requires_python=">=3.8",
        extras=(),
        requirements=(COMMON_REQUIREMENT,),
    )
    group = Group(
        label="A",
        artifacts=(
            artifact("demo-1.0-py3-none-any.whl"),
            artifact("demo-1.0-py3-none-win_amd64.whl"),
        ),
        profile=profile,
    )
    return Report(name="demo", version="1.0", groups=(group,), witnesses=())


def inconsistent_report() -> Report:
    base_profile = Profile(
        requires_python=">=3.8",
        extras=(),
        requirements=(
            COMMON_REQUIREMENT,
            'legacy>=1; python_version < "3.12"',
        ),
    )
    other_profile = Profile(
        requires_python=">=3.9",
        extras=(),
        requirements=(
            COMMON_REQUIREMENT,
            'colorama>=0.4.6; sys_platform == "win32"',
        ),
    )
    base = Group(
        label="A",
        artifacts=(artifact("demo-1.0-py3-none-any.whl"),),
        profile=base_profile,
    )
    other = Group(
        label="B",
        artifacts=(artifact("demo-1.0-py3-none-win_amd64.whl"),),
        profile=other_profile,
    )
    witness = Witness(
        left="A",
        right="B",
        environment=environment(),
        left_only=("legacy>=1",),
        right_only=("colorama>=0.4.6",),
    )
    return Report(name="demo", version="1.0", groups=(base, other), witnesses=(witness,))


def run_cli(argv: list[str], report: Report, local_error: Exception | None = None):
    reader_module = types.ModuleType("wheelchorus.reader")
    pypi_module = types.ModuleType("wheelchorus.pypi")
    compare_module = types.ModuleType("wheelchorus.compare")
    wheels = [object()]

    if local_error is None:
        reader_module.read_local = mock.Mock(return_value=wheels)
    else:
        reader_module.read_local = mock.Mock(side_effect=local_error)
    pypi_module.fetch_release = mock.Mock(return_value=wheels)
    compare_module.compare = mock.Mock(return_value=report)

    modules = {
        "wheelchorus.reader": reader_module,
        "wheelchorus.pypi": pypi_module,
        "wheelchorus.compare": compare_module,
    }
    stdout = io.StringIO()
    stderr = io.StringIO()
    with mock.patch.dict(sys.modules, modules):
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = cli.main(argv)

    return {
        "code": code,
        "stdout": stdout.getvalue(),
        "stderr": stderr.getvalue(),
        "read_local": reader_module.read_local,
        "fetch_release": pypi_module.fetch_release,
        "compare": compare_module.compare,
    }


class CliWiringTests(unittest.TestCase):
    def test_local_paths_are_passed_to_reader_and_compare(self) -> None:
        result = run_cli(["dist", "one.whl"], consistent_report())

        self.assertEqual(0, result["code"])
        result["read_local"].assert_called_once_with(["dist", "one.whl"])
        result["fetch_release"].assert_not_called()
        result["compare"].assert_called_once()
        self.assertEqual("", result["stderr"])

    def test_pypi_mode_is_explicit_and_uses_exact_spec(self) -> None:
        result = run_cli(["--pypi", "demo==1.0", "--format", "json"], inconsistent_report())

        self.assertEqual(1, result["code"])
        result["fetch_release"].assert_called_once_with("demo==1.0")
        result["read_local"].assert_not_called()
        result["compare"].assert_called_once()

    def test_checkerror_is_a_clean_usage_error(self) -> None:
        error = CheckError("bad\ninput\x1b")
        result = run_cli(["dist"], inconsistent_report(), local_error=error)

        self.assertEqual(2, result["code"])
        self.assertEqual("", result["stdout"])
        self.assertIn("wheelchorus: error: bad\\ninput\\x1b", result["stderr"])
        self.assertNotIn("Traceback", result["stderr"])
        self.assertEqual(1, len(result["stderr"].strip().splitlines()))
        result["compare"].assert_not_called()

    def test_missing_mode_is_usage_error(self) -> None:
        result = run_cli([], consistent_report())

        self.assertEqual(2, result["code"])
        self.assertIn("usage: wheelchorus", result["stderr"])
        self.assertIn("provide at least one local path", result["stderr"])
        result["read_local"].assert_not_called()

    def test_cannot_combine_local_paths_and_pypi(self) -> None:
        result = run_cli(["--pypi", "demo==1.0", "dist"], consistent_report())

        self.assertEqual(2, result["code"])
        self.assertIn("not both", result["stderr"])
        result["read_local"].assert_not_called()
        result["fetch_release"].assert_not_called()

    def test_version_prints_short_version(self) -> None:
        result = run_cli(["--version"], consistent_report())

        self.assertEqual(0, result["code"])
        self.assertEqual("wheelchorus 0.1.0\n", result["stdout"])
        self.assertEqual("", result["stderr"])


class TextOutputTests(unittest.TestCase):
    def test_consistent_text_is_compact_and_exits_zero(self) -> None:
        result = run_cli(["dist"], consistent_report())

        self.assertEqual(0, result["code"])
        self.assertIn("WheelChorus: consistent", result["stdout"])
        self.assertIn("Wheels: 2 files, 1 metadata profile", result["stdout"])
        self.assertIn("A: 2 wheels; files", result["stdout"])
        self.assertIn("demo-1.0-py3-none-any.whl", result["stdout"])
        self.assertNotIn("Use --format json", result["stdout"])

    def test_inconsistent_text_shows_differences_and_witness(self) -> None:
        result = run_cli(["dist"], inconsistent_report())

        self.assertEqual(1, result["code"])
        output = result["stdout"]
        self.assertIn("WheelChorus: inconsistent", output)
        self.assertIn("A: 1 wheel; file demo-1.0-py3-none-any.whl", output)
        self.assertIn("B: 1 wheel; file demo-1.0-py3-none-win_amd64.whl", output)
        self.assertIn("requires_python: A = >=3.8; B = >=3.9", output)
        self.assertIn('- legacy>=1; python_version < "3.12" [A only]', output)
        self.assertIn('+ colorama>=0.4.6; sys_platform == "win32" [B only]', output)
        self.assertIn("witness A -> B on cpython 3.12.0, Windows AMD64, base", output)
        self.assertIn("- legacy>=1 [A only]", output)
        self.assertIn("+ colorama>=0.4.6 [B only]", output)
        self.assertNotIn(COMMON_REQUIREMENT, output)

    def test_large_deltas_are_capped_with_json_hint(self) -> None:
        base_profile = Profile(
            requires_python=">=3.8",
            extras=(),
            requirements=tuple(f"base-dep-{index}>=1" for index in range(8)),
        )
        other_profile = Profile(requires_python=">=3.8", extras=(), requirements=())
        base = Group("A", (artifact("a.whl"),), base_profile)
        other = Group("B", (artifact("b.whl"),), other_profile)
        report = Report("demo", "1.0", (base, other), ())

        output = render_text(report)

        self.assertIn("- base-dep-5>=1 [A only]", output)
        self.assertNotIn("base-dep-6>=1", output)
        self.assertIn("... 2 more A-only entries; use --format json for details", output)


class JsonOutputTests(unittest.TestCase):
    def test_json_shape_is_exact_public_contract(self) -> None:
        result = run_cli(["dist", "--format", "json"], inconsistent_report())

        self.assertEqual(1, result["code"])
        payload = json.loads(result["stdout"])
        self.assertEqual(
            {"schema_version", "consistent", "name", "version", "groups", "witnesses"},
            set(payload),
        )
        self.assertIs(type(payload["schema_version"]), int)
        self.assertEqual(1, payload["schema_version"])
        self.assertIs(False, payload["consistent"])
        self.assertEqual("demo", payload["name"])
        self.assertEqual(2, len(payload["groups"]))
        self.assertEqual("A", payload["groups"][0]["label"])
        self.assertEqual("", payload["witnesses"][0]["environment"]["extra"])

    def test_json_consistent_boolean_matches_exit_zero(self) -> None:
        result = run_cli(["dist", "--format", "json"], consistent_report())

        self.assertEqual(0, result["code"])
        payload = json.loads(result["stdout"])
        self.assertIs(True, payload["consistent"])
        self.assertEqual([], payload["witnesses"])


class MarkdownOutputTests(unittest.TestCase):
    def test_markdown_is_structured_and_escapes_control_text(self) -> None:
        base_profile = Profile(">=3.8", (), ())
        other_profile = Profile(">=3.8", (), ("evil`dep>=1",))
        base = Group(
            "A",
            (artifact("bad\nname\x1b[31m.whl"),),
            base_profile,
        )
        other = Group("B", (artifact("other.whl"),), other_profile)
        witness = Witness(
            left="A",
            right="B",
            environment=environment(),
            left_only=(),
            right_only=("evil`dep>=1",),
        )
        report = Report("demo", "1.0", (base, other), (witness,))

        result = run_cli(["dist", "--format", "markdown"], report)

        self.assertEqual(1, result["code"])
        output = result["stdout"]
        self.assertTrue(output.startswith("# WheelChorus report\n"))
        self.assertIn("## Differences", output)
        self.assertIn("~~~~text", output)
        self.assertIn("bad\\nname\\x1b[31m.whl", output)
        self.assertIn("evil'dep>=1", output)
        self.assertNotIn("evil`dep>=1", output)
        self.assertNotIn("\x1b", output)
        self.assertNotIn("bad\nname", output)


if __name__ == "__main__":
    unittest.main()
