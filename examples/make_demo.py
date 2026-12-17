#!/usr/bin/env python3
"""Create small original demonstration wheels for WheelChorus.

The default set demonstrates one metadata failure: two Windows-compatible
universal wheels omit a Windows-only dependency which the Windows wheel
declares.  With --fixed all three wheels carry the same marked dependency,
so the set is consistent.
"""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import io
import sys
import zipfile
from pathlib import Path

NAME = "chorusdemo"
VERSION = "1.0"
FIXED_ZIP_DATE = (2026, 1, 1, 0, 0, 0)
COMMON_REQUIREMENT = "packaging>=24.0"
WINDOWS_REQUIREMENT = 'colorama>=0.4.6; sys_platform == "win32"'

# The universal artifact is a fallback which supports the same Windows target
# as the Windows-specific artifact.  The Linux artifact rounds out a familiar
# small release matrix while sharing the first metadata profile.
WHEEL_SPECS = (
    (
        "chorusdemo-1.0-py3-none-any.whl",
        "py3-none-any",
        None,
        False,
    ),
    (
        "chorusdemo-1.0-cp310-cp310-manylinux_2_17_x86_64.whl",
        "cp310-cp310-manylinux_2_17_x86_64",
        None,
        False,
    ),
    (
        "chorusdemo-1.0-cp310-cp310-win_amd64.whl",
        "cp310-cp310-win_amd64",
        None,
        True,
    ),
)

PACKAGE_SOURCE = '''"""Tiny demonstration package used by WheelChorus examples."""

__version__ = "1.0"


def demo_message() -> str:
    """Return a deterministic message."""
    return "chorusdemo 1.0"
'''


def metadata_text(include_windows_requirement: bool) -> str:
    """Return METADATA for one synthetic wheel."""
    lines = [
        "Metadata-Version: 2.1",
        f"Name: {NAME}",
        f"Version: {VERSION}",
        "Summary: Tiny fixture package for WheelChorus demonstrations",
        "Requires-Python: >=3.10",
        f"Requires-Dist: {COMMON_REQUIREMENT}",
    ]
    if include_windows_requirement:
        lines.append(f"Requires-Dist: {WINDOWS_REQUIREMENT}")
    return "\n".join(lines) + "\n"


def wheel_text(tag: str, build: str | None) -> str:
    """Return WHEEL metadata for one synthetic wheel."""
    lines = [
        "Wheel-Version: 1.0",
        "Generator: wheelchorus-make-demo 0.1",
        "Root-Is-Purelib: true",
    ]
    if build is not None:
        lines.append(f"Build: {build}")
    lines.append(f"Tag: {tag}")
    return "\n".join(lines) + "\n"


def record_hash(data: bytes) -> str:
    """Return the wheel RECORD representation of a SHA-256 digest."""
    digest = hashlib.sha256(data).digest()
    encoded = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return f"sha256={encoded}"


def wheel_files(tag: str, build: str | None, include_windows_requirement: bool) -> dict[str, bytes]:
    """Return all files belonging in one synthetic wheel archive."""
    dist_info = f"{NAME}-{VERSION}.dist-info"
    files = {
        f"{NAME}/__init__.py": PACKAGE_SOURCE.encode("utf-8"),
        f"{dist_info}/METADATA": metadata_text(include_windows_requirement).encode("utf-8"),
        f"{dist_info}/WHEEL": wheel_text(tag, build).encode("utf-8"),
    }

    record_name = f"{dist_info}/RECORD"
    rows = [
        (filename, record_hash(data), str(len(data)))
        for filename, data in files.items()
    ]
    rows.append((record_name, "", ""))
    record_text = io.StringIO()
    csv.writer(record_text, lineterminator="\n").writerows(rows)
    files[record_name] = record_text.getvalue().encode("utf-8")
    return files


def write_wheel(path: Path, files: dict[str, bytes]) -> None:
    """Write one deterministic zip archive in wheel layout."""
    with zipfile.ZipFile(path, "w") as archive:
        for filename in sorted(files):
            info = zipfile.ZipInfo(filename, FIXED_ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, files[filename])


def prepare_output_dir(output_dir: Path) -> None:
    """Create a new directory or verify that an existing one is empty."""
    if output_dir.exists():
        if not output_dir.is_dir():
            raise ValueError("output path exists and is not a directory")
        if any(output_dir.iterdir()):
            raise ValueError("output directory is not empty")
    else:
        output_dir.mkdir(parents=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="create three tiny demonstration wheels in an empty or new directory"
    )
    parser.add_argument(
        "output_dir",
        type=Path,
        help="empty or new directory for the generated wheels",
    )
    parser.add_argument(
        "--fixed",
        action="store_true",
        help="put the same Windows-marked dependency in every wheel",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        prepare_output_dir(args.output_dir)
    except ValueError as exc:
        parser.error(str(exc))

    for filename, tag, build, declares_windows_requirement in WHEEL_SPECS:
        include_windows_requirement = args.fixed or declares_windows_requirement
        files = wheel_files(tag, build, include_windows_requirement)
        write_wheel(args.output_dir / filename, files)
        print(f"created {filename}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
