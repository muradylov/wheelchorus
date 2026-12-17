"""Tests for metadata comparison across one release."""

from __future__ import annotations

import unittest

from wheelchorus.compare import compare
from wheelchorus.model import Artifact, CheckError, Profile, Wheel


HASH = "0123456789abcdef" * 4


def make_wheel(
    filename: str,
    requirements: tuple[str, ...] = (),
    extras: tuple[str, ...] = (),
    requires_python: str = "",
    name: str = "demo",
    version: str = "1.0",
) -> Wheel:
    return Wheel(
        name=name,
        version=version,
        artifact=Artifact(filename=filename, metadata_sha256=HASH),
        profile=Profile(
            requires_python=requires_python,
            extras=extras,
            requirements=requirements,
        ),
    )


class CompareTests(unittest.TestCase):
    def test_windows_only_missing_dependency_has_concrete_witness(self) -> None:
        linux = make_wheel("demo-1.0-cp310-cp310-manylinux_2_17_x86_64.whl")
        macos = make_wheel("demo-1.0-cp310-cp310-macosx_13_0_arm64.whl")
        windows = make_wheel(
            "demo-1.0-cp310-cp310-win_amd64.whl",
            ("colorama>=0.4.6; sys_platform == 'win32'",),
        )

        report = compare([windows, macos, linux])

        self.assertFalse(report.consistent)
        self.assertEqual(2, len(report.groups))
        self.assertEqual("A", report.groups[0].label)
        self.assertEqual(2, len(report.groups[0].artifacts))
        self.assertEqual(
            tuple(
                sorted(
                    (
                        "demo-1.0-cp310-cp310-macosx_13_0_arm64.whl",
                        "demo-1.0-cp310-cp310-manylinux_2_17_x86_64.whl",
                    )
                )
            ),
            tuple(artifact.filename for artifact in report.groups[0].artifacts),
        )
        self.assertEqual("B", report.groups[1].label)
        self.assertEqual(1, len(report.witnesses))

        witness = report.witnesses[0]
        self.assertEqual(("A", "B"), (witness.left, witness.right))
        self.assertEqual("win32", witness.environment["sys_platform"])
        self.assertEqual("Windows", witness.environment["platform_system"])
        self.assertEqual("AMD64", witness.environment["platform_machine"])
        self.assertEqual("3.10.0", witness.environment["python_full_version"])
        self.assertEqual("3.10", witness.environment["python_version"])
        self.assertEqual("", witness.environment["extra"])
        self.assertEqual(
            {
                "implementation_name",
                "implementation_version",
                "os_name",
                "platform_machine",
                "platform_python_implementation",
                "platform_release",
                "platform_system",
                "platform_version",
                "python_full_version",
                "python_version",
                "sys_platform",
                "extra",
            },
            set(witness.environment),
        )
        self.assertEqual((), witness.left_only)
        self.assertEqual(("colorama>=0.4.6",), witness.right_only)

    def test_grouping_normalizes_noise_without_erasing_markers(self) -> None:
        first = make_wheel(
            "demo-1.0-py3-none-any.whl",
            (
                "typing_extensions >= 4",
                "Foo[BAR,baz] >=1.0, <2 ; sys_platform == 'win32'",
            ),
            extras=("Test",),
        )
        second = make_wheel(
            "demo-1.0-pp310-pypy310_pp73-manylinux_2_17_x86_64.whl",
            (
                "foo[baz,bar] <2, >=1.0 ; sys_platform == 'win32'",
                "typing-extensions>=4",
            ),
            extras=("test",),
        )

        report = compare([first, second])

        self.assertTrue(report.consistent)
        self.assertEqual(1, len(report.groups))
        self.assertEqual((), report.witnesses)
        self.assertEqual(("test",), report.groups[0].profile.extras)
        self.assertEqual(
            (
                'foo[bar,baz]<2,>=1.0; sys_platform == "win32"',
                "typing-extensions>=4",
            ),
            report.groups[0].profile.requirements,
        )

    def test_shared_extra_is_probed_with_base_environment(self) -> None:
        with_extra = make_wheel(
            "demo-1.0-py3-none-any.whl",
            ("packaging>=25", "pytest>=7; extra == 'test'"),
            extras=("test",),
        )
        plain = make_wheel(
            "demo-1.0-cp310-cp310-win_amd64.whl",
            ("packaging>=25",),
            extras=("test",),
        )

        report = compare([with_extra, plain])

        self.assertEqual(1, len(report.witnesses))
        witness = report.witnesses[0]
        self.assertEqual("test", witness.environment["extra"])
        self.assertEqual("linux", witness.environment["sys_platform"])
        self.assertEqual("3.10.0", witness.environment["python_full_version"])
        self.assertEqual((), witness.left_only)
        self.assertEqual(("pytest>=7",), witness.right_only)

    def test_unshared_extra_is_not_used_as_a_witness_target(self) -> None:
        with_extra = make_wheel(
            "demo-1.0-py3-none-any.whl",
            ("pytest>=7; extra == 'test'",),
            extras=("test",),
        )
        plain = make_wheel("demo-1.0-cp310-cp310-win_amd64.whl")

        report = compare([with_extra, plain])

        self.assertFalse(report.consistent)
        self.assertEqual(2, len(report.groups))
        self.assertEqual((), report.witnesses)

    def test_requires_python_boundary_can_preclude_a_witness(self) -> None:
        new_python = make_wheel(
            "demo-1.0-py3-none-any.whl",
            requires_python=">=3.11",
        )
        old_python = make_wheel(
            "demo-1.0-cp310-cp310-win_amd64.whl",
            ("backport>=1; python_version < '3.11'",),
            requires_python=">=3.10",
        )

        report = compare([new_python, old_python])

        self.assertFalse(report.consistent)
        self.assertEqual(2, len(report.groups))
        self.assertEqual((), report.witnesses)

    def test_differing_text_without_active_delta_has_no_witness(self) -> None:
        plain = make_wheel(
            "demo-1.0-py3-none-any.whl",
            ("foo>=1",),
        )
        redundant_marker = make_wheel(
            "demo-1.0-cp310-cp310-win_amd64.whl",
            ("foo>=1", "foo>=1; sys_platform == 'win32'"),
        )

        report = compare([plain, redundant_marker])

        self.assertFalse(report.consistent)
        self.assertEqual(2, len(report.groups))
        self.assertEqual((), report.witnesses)

    def test_many_groups_use_extended_labels_and_input_order_does_not_matter(self) -> None:
        count = 28
        forward = [
            make_wheel(
                f"group{i:02d}-1-py3-none-any.whl",
                (f"dep{i:02d}>=1",),
            )
            for i in range(count)
        ]

        report = compare(list(reversed(forward)))

        expected_labels = [chr(ord("A") + index) for index in range(26)] + ["AA", "AB"]
        self.assertEqual(expected_labels, [group.label for group in report.groups])
        self.assertEqual(
            [f"group{i:02d}-1-py3-none-any.whl" for i in range(count)],
            [group.artifacts[0].filename for group in report.groups],
        )
        self.assertEqual(count - 1, len(report.witnesses))
        self.assertEqual(report, compare(forward))

    def test_largest_group_comes_first_even_with_later_filenames(self) -> None:
        small = make_wheel("demo-1.0-a.whl", ("small>=1",))
        large_one = make_wheel("demo-1.0-z1.whl", ("large>=1",))
        large_two = make_wheel("demo-1.0-z2.whl", ("large>=1",))

        report = compare([small, large_two, large_one])

        self.assertEqual("A", report.groups[0].label)
        self.assertEqual(2, len(report.groups[0].artifacts))
        self.assertEqual(
            ("demo-1.0-z1.whl", "demo-1.0-z2.whl"),
            tuple(artifact.filename for artifact in report.groups[0].artifacts),
        )
        self.assertEqual("B", report.groups[1].label)
        self.assertEqual("demo-1.0-a.whl", report.groups[1].artifacts[0].filename)

    def test_extras_or_requires_python_alone_do_not_create_a_witness(self) -> None:
        requirements = ("foo>=1",)
        extra_first = make_wheel(
            "demo-1.0-py3-none-any.whl", requirements, extras=("test",)
        )
        extra_second = make_wheel(
            "demo-1.0-cp310-cp310-win_amd64.whl", requirements
        )
        python_first = make_wheel(
            "demo-1.0-py3-none-any.whl", requirements, requires_python=">=3.10"
        )
        python_second = make_wheel(
            "demo-1.0-cp310-cp310-win_amd64.whl", requirements, requires_python=">=3.11"
        )

        for first, second in ((extra_first, extra_second), (python_first, python_second)):
            with self.subTest(first=first, second=second):
                report = compare([first, second])
                self.assertFalse(report.consistent)
                self.assertEqual((), report.witnesses)

    def test_disjoint_requires_python_means_no_common_supported_target(self) -> None:
        old_only = make_wheel(
            "demo-1.0-py3-none-any.whl",
            ("old-dependency>=1",),
            requires_python="<3.11",
        )
        new_only = make_wheel(
            "demo-1.0-cp312-cp312-win_amd64.whl",
            ("new-dependency>=1",),
            requires_python=">=3.11",
        )

        report = compare([old_only, new_only])

        self.assertFalse(report.consistent)
        self.assertEqual((), report.witnesses)

    def test_equivalent_versions_are_one_release(self) -> None:
        first = make_wheel("demo-1.0-py3-none-any.whl", version="1.0")
        second = make_wheel("demo-1.0-cp310-cp310-win_amd64.whl", version="1.0.0")

        report = compare([first, second])

        self.assertEqual("demo", report.name)
        self.assertIn(report.version, {"1.0", "1.0.0"})
        self.assertTrue(report.consistent)

    def test_invalid_or_incomplete_input_raises_check_error(self) -> None:
        one = make_wheel("demo-1.0-py3-none-any.whl")
        two = make_wheel("demo-1.0-cp310-cp310-win_amd64.whl")
        cases = [
            [],
            [one],
            [one, one],
            [one, make_wheel("other-1.0-py3-none-any.whl", name="other")],
            [one, make_wheel("demo-2.0-py3-none-any.whl", version="2.0")],
            [
                one,
                make_wheel("demo-1.0-cp310-cp310-win_amd64.whl", ("foo >=",)),
            ],
            [
                one,
                make_wheel(
                    "demo-1.0-cp310-cp310-win_amd64.whl",
                    requires_python=">>>3",
                ),
            ],
            [one, make_wheel("not-a-wheel.txt")],
            [one, two, make_wheel("demo-1.0-py3-none-any.whl")],
        ]
        for case in cases:
            with self.subTest(case=case):
                with self.assertRaises(CheckError):
                    compare(case)


if __name__ == "__main__":
    unittest.main()
