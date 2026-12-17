"""Offline tests for wheel metadata reading."""

from __future__ import annotations

import hashlib
import re
import tempfile
import unittest
import zipfile
from pathlib import Path

from wheelchorus.model import CheckError
from wheelchorus.reader import parse_metadata, read_local


def escaped_component(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9.]+", "_", value)


def metadata_text(
    name: str = "Example-Pkg",
    version: str = "1.0",
    extra_lines: list[str] | None = None,
) -> bytes:
    lines = [
        "Metadata-Version: 2.1",
        f"Name: {name}",
        f"Version: {version}",
    ]
    if extra_lines:
        lines.extend(extra_lines)
    return ("\n".join(lines) + "\n\n").encode("utf-8")


def wheel_filename(name: str = "example-pkg", version: str = "1.0") -> str:
    return f"{escaped_component(name)}-{escaped_component(version)}-py3-none-any.whl"


def write_wheel(
    path: Path,
    metadata: bytes,
    name: str = "example-pkg",
    version: str = "1.0",
    dist_name: str | None = None,
    dist_version: str | None = None,
    extra_metadata_entries: int = 0,
) -> None:
    dist_name = escaped_component(dist_name if dist_name is not None else name)
    dist_version = escaped_component(dist_version if dist_version is not None else version)
    dist_info = f"{dist_name}-{dist_version}.dist-info"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f"{dist_info}/METADATA", metadata)
        archive.writestr(f"{dist_info}/WHEEL", "Wheel-Version: 1.0\nTag: py3-none-any\n")
        archive.writestr(f"{dist_info}/RECORD", "")
        archive.writestr("example_pkg/__init__.py", "# test fixture\n")
        for number in range(extra_metadata_entries):
            archive.writestr(f"other{number}-1.0.dist-info/METADATA", metadata)


class ParseMetadataTests(unittest.TestCase):
    def test_parse_normalizes_folds_dedupes_and_hashes_raw_bytes(self) -> None:
        metadata = metadata_text(
            name="Example-Pkg",
            version="1.0.0",
            extra_lines=[
                "Requires-Python: >= 3.8, <4",
                "Provides-Extra: Test_Extra",
                "Provides-Extra: test-extra",
                "Requires-Dist: Alpha_Pkg[Extra_B,extra-a,extra_B] >= 1.0, <2",
                "Requires-Dist: alpha-pkg[extra-a,extra-b]<2,>=1.0",
                "Requires-Dist: direct @ https://example.com/Direct-1.0.whl",
                'Requires-Dist: Zed == 2.0 ; python_version >= "3.10"',
                '    and os_name == "posix"',
                "",
                "Description body is ignored.",
            ],
        )
        filename = wheel_filename(version="1.0")

        wheel = parse_metadata(filename, metadata)

        self.assertEqual(wheel.name, "example-pkg")
        self.assertEqual(wheel.version, "1.0.0")
        self.assertEqual(wheel.artifact.filename, filename)
        self.assertEqual(wheel.artifact.metadata_sha256, hashlib.sha256(metadata).hexdigest())
        self.assertEqual(wheel.profile.requires_python, "<4,>=3.8")
        self.assertEqual(wheel.profile.extras, ("test-extra",))
        self.assertEqual(
            wheel.profile.requirements,
            (
                "alpha-pkg[extra-a,extra-b]<2,>=1.0",
                "direct @ https://example.com/Direct-1.0.whl",
                'zed==2.0; python_version >= "3.10" and os_name == "posix"',
            ),
        )

    def test_parse_rejects_invalid_or_incomplete_scalar_fields(self) -> None:
        filename = wheel_filename()
        cases = {
            "missing name": b"Metadata-Version: 2.1\nVersion: 1.0\n\n",
            "duplicate name": metadata_text(extra_lines=["Name: Other"]),
            "invalid name": metadata_text(name="bad$"),
            "invalid version": metadata_text(version="not-a-version"),
            "filename name mismatch": metadata_text(name="other"),
            "filename version mismatch": metadata_text(version="1.0.1"),
            "duplicate requires python": metadata_text(
                extra_lines=["Requires-Python: >=3.8", "Requires-Python: <4"]
            ),
            "invalid requires python": metadata_text(extra_lines=["Requires-Python: ~=x"]),
            "empty requires python": metadata_text(extra_lines=["Requires-Python:  "]),
            "invalid requirement": metadata_text(extra_lines=["Requires-Dist: bad$"]),
            "empty requirement": metadata_text(extra_lines=["Requires-Dist:  "]),
            "invalid extra": metadata_text(extra_lines=["Provides-Extra: bad$"]),
        }
        for label, metadata in cases.items():
            with self.subTest(label=label):
                with self.assertRaises(CheckError):
                    parse_metadata(filename, metadata)

    def test_parse_rejects_bad_filename_utf8_headers_and_size(self) -> None:
        valid = metadata_text()
        bad_inputs = [
            ("not a wheel", "bad.whl", valid),
            ("path is not basename", "dist/example_pkg-1.0-py3-none-any.whl", valid),
            ("uppercase extension", wheel_filename().upper(), valid),
            ("invalid utf8", wheel_filename(), b"Name: \xff\n"),
            ("malformed header", wheel_filename(), b"Name example\nVersion: 1.0\n\n"),
            ("leading continuation", wheel_filename(), b" folded\nName: example-pkg\nVersion: 1.0\n\n"),
            ("too large", wheel_filename(), b"x" * (8 * 1024 * 1024 + 1)),
        ]
        for label, filename, data in bad_inputs:
            with self.subTest(label=label):
                with self.assertRaises(CheckError):
                    parse_metadata(filename, data)


class ReadLocalTests(unittest.TestCase):
    def test_read_file_and_directory_top_level_only(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = root / wheel_filename("aaa", "1.0")
            second = root / wheel_filename("zzz", "1.0")
            write_wheel(first, metadata_text("aaa", "1.0"), "aaa", "1.0")
            write_wheel(second, metadata_text("zzz", "1.0"), "zzz", "1.0")
            (root / "not-a-wheel.txt").write_text("ignored", encoding="utf-8")
            nested = root / "nested"
            nested.mkdir()
            write_wheel(
                nested / wheel_filename("nested", "1.0"),
                metadata_text("nested", "1.0"),
                "nested",
                "1.0",
            )

            from_directory = read_local([str(root)])
            self.assertEqual(
                [wheel.artifact.filename for wheel in from_directory],
                [first.name, second.name],
            )
            from_file = read_local([str(second)])
            self.assertEqual(len(from_file), 1)
            self.assertEqual(from_file[0].name, "zzz")

    def test_read_rejects_missing_nonwheel_empty_and_nonzip_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            nonwheel = root / "input.txt"
            nonwheel.write_text("not a wheel", encoding="utf-8")
            empty = root / wheel_filename()
            empty.write_bytes(b"")
            nonzip = root / wheel_filename()
            nonzip.write_bytes(b"not a zip")
            empty_directory = root / "empty"
            empty_directory.mkdir()

            cases = [
                ("missing", [str(root / "missing")]),
                ("nonwheel explicit", [str(nonwheel)]),
                ("empty file", [str(empty)]),
                ("empty directory", [str(empty_directory)]),
                ("nonzip", [str(nonzip)]),
                ("no paths", []),
            ]
            for label, paths in cases:
                with self.subTest(label=label):
                    with self.assertRaises(CheckError):
                        read_local(paths)

    def test_read_rejects_missing_ambiguous_mismatched_and_large_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)

            missing = root / "missing.whl"
            missing.write_bytes(b"")
            with zipfile.ZipFile(missing, "w") as archive:
                archive.writestr("module.py", "")

            ambiguous = root / wheel_filename()
            write_wheel(ambiguous, metadata_text(), extra_metadata_entries=1)

            mismatched_name = root / "mismatched_name.whl"
            write_wheel(
                mismatched_name,
                metadata_text(),
                dist_name="other",
            )

            large = root / "large.whl"
            write_wheel(large, b"x" * (8 * 1024 * 1024 + 1))

            cases = [missing, ambiguous, mismatched_name, large]
            for path in cases:
                with self.subTest(label=path.name):
                    with self.assertRaises(CheckError):
                        read_local([str(path)])

    def test_read_rejects_dist_info_version_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / wheel_filename(version="1.0")
            write_wheel(path, metadata_text(version="1.0"), dist_version="1.0.1")
            with self.assertRaises(CheckError):
                read_local([str(path)])


if __name__ == "__main__":
    unittest.main()
