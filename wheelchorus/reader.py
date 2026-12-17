"""Read wheel metadata without extracting or executing package contents."""

from __future__ import annotations

import hashlib
import os
import re
import zipfile
from email import policy
from email.parser import Parser
from pathlib import Path

from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import (
    InvalidName,
    InvalidWheelFilename,
    canonicalize_name,
    parse_wheel_filename,
)
from packaging.version import InvalidVersion, Version

from .model import Artifact, CheckError, Profile, Wheel

_MAX_METADATA_BYTES = 8 * 1024 * 1024
_DIST_INFO_SUFFIX = ".dist-info"
_METADATA_NAME = "METADATA"
_HEADER_START_RE = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+:")


def parse_metadata(filename: str, data: bytes) -> Wheel:
    """Parse raw METADATA bytes belonging to the wheel named *filename*.

    The filename must be a wheel basename, not a path.  The project name and
    version in the metadata must describe the same release as the filename.
    """

    wheel_name, wheel_version = _checked_wheel_filename(filename)
    if not isinstance(data, bytes):
        raise CheckError(f"{filename}: metadata must be bytes")
    if len(data) > _MAX_METADATA_BYTES:
        raise CheckError(
            f"{filename}: METADATA exceeds the {_MAX_METADATA_BYTES} byte limit"
        )

    message = _parse_email_metadata(filename, data)

    metadata_name_text = _single_header(message, "Name", filename).strip()
    metadata_version_text = _single_header(message, "Version", filename).strip()
    if not metadata_name_text:
        raise CheckError(f"{filename}: Name header is empty")
    if not metadata_version_text:
        raise CheckError(f"{filename}: Version header is empty")

    try:
        metadata_name = canonicalize_name(metadata_name_text, validate=True)
    except InvalidName as exc:
        raise CheckError(
            f"{filename}: invalid Name header {metadata_name_text!r}"
        ) from exc
    try:
        metadata_version = Version(metadata_version_text)
    except InvalidVersion as exc:
        raise CheckError(
            f"{filename}: invalid Version header {metadata_version_text!r}"
        ) from exc

    if metadata_name != wheel_name:
        raise CheckError(
            f"{filename}: Name header {metadata_name_text!r} does not match the wheel filename"
        )
    if metadata_version != wheel_version:
        raise CheckError(
            f"{filename}: Version header {metadata_version_text!r} does not match the wheel filename"
        )

    requires_python = ""
    requires_python_values = message.get_all("Requires-Python", [])
    if len(requires_python_values) > 1:
        raise CheckError(f"{filename}: multiple Requires-Python headers")
    if requires_python_values:
        requires_python_text = str(requires_python_values[0]).strip()
        if not requires_python_text:
            raise CheckError(f"{filename}: Requires-Python header is empty")
        try:
            requires_python = str(SpecifierSet(requires_python_text))
        except InvalidSpecifier as exc:
            raise CheckError(
                f"{filename}: invalid Requires-Python header {requires_python_text!r}"
            ) from exc

    extras: set[str] = set()
    for value in message.get_all("Provides-Extra", []):
        extra_text = str(value).strip()
        try:
            extra = canonicalize_name(extra_text, validate=True)
        except InvalidName as exc:
            raise CheckError(
                f"{filename}: invalid Provides-Extra header {extra_text!r}"
            ) from exc
        extras.add(extra)

    requirements: set[str] = set()
    for value in message.get_all("Requires-Dist", []):
        requirement_text = str(value).strip()
        if not requirement_text:
            raise CheckError(f"{filename}: empty Requires-Dist header")
        requirements.add(_canonical_requirement(filename, requirement_text))

    profile = Profile(
        requires_python=requires_python,
        extras=tuple(sorted(extras)),
        requirements=tuple(sorted(requirements)),
    )
    artifact = Artifact(
        filename=filename,
        metadata_sha256=hashlib.sha256(data).hexdigest(),
    )
    return Wheel(
        name=metadata_name,
        version=str(metadata_version),
        artifact=artifact,
        profile=profile,
    )


def read_local(paths: list[str]) -> list[Wheel]:
    """Read every explicitly named wheel file and top-level wheel in directories.

    Inputs are all validated before a result is returned.  A directory contributes
    only its immediate ``*.whl`` files; other entries and subdirectories are not
    inspected as wheels.
    """

    if not paths:
        raise CheckError("no input paths")

    wheel_paths: list[Path] = []
    for raw_path in paths:
        path_text = _path_text(raw_path)
        try:
            path = Path(path_text)
            is_file = path.is_file()
            is_dir = path.is_dir()
        except (OSError, ValueError) as exc:
            raise CheckError(f"input path {path_text!r} is not accessible") from exc

        if is_file:
            if not path.name.endswith(".whl"):
                raise CheckError(f"explicit input file {path_text!r} is not a .whl file")
            try:
                file_size = path.stat().st_size
            except (OSError, ValueError) as exc:
                raise CheckError(f"wheel file {path_text!r} is not accessible") from exc
            if file_size == 0:
                raise CheckError(f"wheel file {path_text!r} is empty")
            wheel_paths.append(path)
        elif is_dir:
            try:
                children = sorted(path.iterdir(), key=lambda child: child.name)
            except (OSError, ValueError) as exc:
                raise CheckError(f"directory {path_text!r} is not accessible") from exc
            directory_wheels = []
            for child in children:
                try:
                    child_is_file = child.is_file()
                except (OSError, ValueError) as exc:
                    raise CheckError(f"directory entry {str(child)!r} is not accessible") from exc
                if child_is_file and child.name.endswith(".whl"):
                    directory_wheels.append(child)
            if not directory_wheels:
                raise CheckError(f"directory {path_text!r} contains no top-level .whl files")
            for child in directory_wheels:
                try:
                    child_size = child.stat().st_size
                except (OSError, ValueError) as exc:
                    raise CheckError(f"wheel file {str(child)!r} is not accessible") from exc
                if child_size == 0:
                    raise CheckError(f"wheel file {str(child)!r} is empty")
            wheel_paths.extend(directory_wheels)
        else:
            raise CheckError(f"input path {path_text!r} is missing or is not a file or directory")

    return [_read_wheel_file(path) for path in wheel_paths]


def _path_text(raw_path: object) -> str:
    try:
        path_text = os.fspath(raw_path)
    except TypeError as exc:
        raise CheckError(f"input path must be a string, got {type(raw_path).__name__}") from exc
    if not isinstance(path_text, str) or not path_text:
        raise CheckError("input path must be a non-empty string")
    return path_text


def _checked_wheel_filename(filename: str):
    if not isinstance(filename, str) or not filename:
        raise CheckError("wheel filename must be a non-empty string")
    if "/" in filename or "\\" in filename or filename in {".", ".."}:
        raise CheckError(f"wheel filename {filename!r} must be a basename")
    try:
        name, version, _build, _tags = parse_wheel_filename(filename)
    except InvalidWheelFilename as exc:
        raise CheckError(f"invalid wheel filename {filename!r}") from exc
    return name, version


def _parse_email_metadata(filename: str, data: bytes):
    try:
        text = data.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise CheckError(f"{filename}: METADATA is not valid UTF-8") from exc

    _validate_header_block(filename, text)
    message = Parser(policy=policy.default).parsestr(text)
    if message.defects:
        raise CheckError(f"{filename}: malformed METADATA email headers")
    return message


def _validate_header_block(filename: str, text: str) -> None:
    seen_header = False
    for raw_line in text.split("\n"):
        line = raw_line[:-1] if raw_line.endswith("\r") else raw_line
        if line == "":
            break
        if line.startswith((" ", "\t")):
            if not seen_header:
                raise CheckError(f"{filename}: METADATA starts with a folded header line")
            continue
        if not _HEADER_START_RE.match(line):
            raise CheckError(f"{filename}: malformed METADATA header line")
        seen_header = True


def _single_header(message, header: str, filename: str) -> str:
    values = message.get_all(header, [])
    if not values:
        raise CheckError(f"{filename}: missing required {header} header")
    if len(values) != 1:
        raise CheckError(f"{filename}: multiple {header} headers")
    return str(values[0])


def _canonical_requirement(filename: str, requirement_text: str) -> str:
    try:
        requirement = Requirement(requirement_text)
    except InvalidRequirement as exc:
        raise CheckError(
            f"{filename}: invalid Requires-Dist header {requirement_text!r}"
        ) from exc

    try:
        name = canonicalize_name(requirement.name, validate=True)
        extras = sorted(
            {canonicalize_name(extra, validate=True) for extra in requirement.extras}
        )
    except InvalidName as exc:
        raise CheckError(
            f"{filename}: invalid package or extra name in Requires-Dist {requirement_text!r}"
        ) from exc

    canonical = name
    if extras:
        canonical += "[" + ",".join(extras) + "]"
    if requirement.url is not None:
        canonical += " @ " + requirement.url
    else:
        canonical += str(requirement.specifier)
    if requirement.marker is not None:
        canonical += (" ; " if requirement.url else "; ") + str(requirement.marker)
    return canonical


def _read_wheel_file(path: Path) -> Wheel:
    filename = path.name
    try:
        archive = zipfile.ZipFile(path)
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, NotImplementedError) as exc:
        raise CheckError(f"wheel file {str(path)!r} is not a readable zip archive") from exc

    with archive:
        metadata_infos = []
        for info in archive.infolist():
            parts = info.filename.split("/")
            if (
                len(parts) == 2
                and parts[0].endswith(_DIST_INFO_SUFFIX)
                and parts[1] == _METADATA_NAME
                and not info.is_dir()
            ):
                metadata_infos.append(info)

        if not metadata_infos:
            raise CheckError(f"{filename}: no top-level .dist-info/METADATA member")
        if len(metadata_infos) != 1:
            raise CheckError(f"{filename}: ambiguous multiple .dist-info/METADATA members")

        info = metadata_infos[0]
        dist_info_name = info.filename.split("/", 1)[0]
        _validate_dist_info_name(filename, dist_info_name)
        if info.file_size > _MAX_METADATA_BYTES:
            raise CheckError(
                f"{filename}: METADATA exceeds the {_MAX_METADATA_BYTES} byte limit"
            )
        try:
            data = archive.read(info)
        except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, NotImplementedError) as exc:
            raise CheckError(f"{filename}: METADATA member is not readable") from exc
        if len(data) > _MAX_METADATA_BYTES:
            raise CheckError(
                f"{filename}: METADATA exceeds the {_MAX_METADATA_BYTES} byte limit"
            )

    return parse_metadata(filename, data)


def _validate_dist_info_name(filename: str, dist_info_name: str) -> None:
    if not dist_info_name.endswith(_DIST_INFO_SUFFIX):
        raise CheckError(f"{filename}: invalid dist-info directory {dist_info_name!r}")
    stem = dist_info_name[: -len(_DIST_INFO_SUFFIX)]
    parts = stem.split("-")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise CheckError(f"{filename}: malformed dist-info directory {dist_info_name!r}")

    try:
        dist_name = canonicalize_name(parts[0], validate=True)
    except InvalidName as exc:
        raise CheckError(f"{filename}: invalid dist-info name {parts[0]!r}") from exc
    try:
        dist_version = Version(parts[1])
    except InvalidVersion as exc:
        raise CheckError(f"{filename}: invalid dist-info version {parts[1]!r}") from exc

    wheel_name, wheel_version = _checked_wheel_filename(filename)
    if dist_name != wheel_name:
        raise CheckError(
            f"{filename}: dist-info directory name does not match the wheel filename"
        )
    if dist_version != wheel_version:
        raise CheckError(
            f"{filename}: dist-info directory version does not match the wheel filename"
        )
