"""Compare resolver metadata across the wheels of one release."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from .model import Artifact, CheckError, Group, Profile, Report, Wheel, Witness


_NAME_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?\Z")
_PYTHON_FULL_VERSIONS = tuple(f"3.{minor}.0" for minor in range(10, 15))

# Fully specified, reproducible platform values.  The release and version
# strings are fixed examples rather than properties of the host machine.
_PLATFORM_MARKERS = (
    {
        "os_name": "posix",
        "platform_machine": "x86_64",
        "platform_release": "5.15.0",
        "platform_system": "Linux",
        "platform_version": "#1 SMP x86_64",
        "sys_platform": "linux",
    },
    {
        "os_name": "nt",
        "platform_machine": "AMD64",
        "platform_release": "10",
        "platform_system": "Windows",
        "platform_version": "10.0.19044",
        "sys_platform": "win32",
    },
    {
        "os_name": "posix",
        "platform_machine": "arm64",
        "platform_release": "22.0.0",
        "platform_system": "Darwin",
        "platform_version": "Darwin Kernel Version 22.0.0",
        "sys_platform": "darwin",
    },
)


@dataclass(frozen=True)
class _ProfileData:
    profile: Profile
    requires_python: SpecifierSet
    requirements: tuple[Requirement, ...]


@dataclass(frozen=True)
class _ValidatedWheel:
    wheel: Wheel
    filename: str
    canonical_name: str
    version: Version


@dataclass(frozen=True)
class _GroupData:
    group: Group
    requires_python: SpecifierSet
    requirements: tuple[Requirement, ...]


def _label(index: int) -> str:
    """Return spreadsheet-style group labels: A..Z, AA, AB, ..."""
    letters: list[str] = []
    while True:
        index, remainder = divmod(index, 26)
        letters.append(chr(ord("A") + remainder))
        if index == 0:
            return "".join(reversed(letters))
        index -= 1


def _as_tuple(value: object, field: str, filename: str) -> tuple[object, ...]:
    if isinstance(value, (str, bytes)) or not isinstance(value, Iterable):
        raise CheckError(f"{filename}: profile field {field} must be a sequence")
    return tuple(value)


def _canonical_name_part(value: object, field: str, filename: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CheckError(f"{filename}: {field} must be a non-empty string")
    text = value.strip()
    if not _NAME_RE.fullmatch(text):
        raise CheckError(f"{filename}: invalid {field} {value!r}")
    return canonicalize_name(text)


def _format_requirement(requirement: Requirement, *, include_marker: bool) -> str:
    name = canonicalize_name(requirement.name)
    extras = sorted(canonicalize_name(extra) for extra in requirement.extras)
    text = name
    if extras:
        text += "[" + ",".join(extras) + "]"
    if requirement.url is not None:
        text += " @ " + requirement.url
    else:
        text += str(requirement.specifier)
    if include_marker and requirement.marker is not None:
        text += (" ; " if requirement.url else "; ") + str(requirement.marker)
    return text


def _parse_requirement(
    value: object,
    filename: str,
    raw_cache: dict[str, tuple[str, Requirement]],
    canonical_cache: dict[str, Requirement],
) -> tuple[str, Requirement]:
    if not isinstance(value, str) or not value.strip():
        raise CheckError(f"{filename}: requirement must be a non-empty string")
    if value in raw_cache:
        return raw_cache[value]
    try:
        parsed = Requirement(value)
    except InvalidRequirement as exc:
        raise CheckError(f"{filename}: invalid requirement {value!r}: {exc}") from exc
    canonical = _format_requirement(parsed, include_marker=True)
    parsed = canonical_cache.setdefault(canonical, parsed)
    result = (canonical, parsed)
    raw_cache[value] = result
    return result


def _normalize_profile(
    profile: object,
    filename: str,
    raw_cache: dict[str, tuple[str, Requirement]],
    canonical_cache: dict[str, Requirement],
) -> _ProfileData:
    if not isinstance(profile, Profile):
        raise CheckError(f"{filename}: profile is not a model.Profile")

    if not isinstance(profile.requires_python, str):
        raise CheckError(f"{filename}: requires_python must be a string")
    try:
        requires_python = SpecifierSet(profile.requires_python)
    except InvalidSpecifier as exc:
        raise CheckError(
            f"{filename}: invalid requires_python {profile.requires_python!r}: {exc}"
        ) from exc

    extras = tuple(
        sorted(
            {
                _canonical_name_part(extra, "extra", filename)
                for extra in _as_tuple(profile.extras, "extras", filename)
            }
        )
    )

    by_canonical: dict[str, Requirement] = {}
    for requirement in _as_tuple(profile.requirements, "requirements", filename):
        canonical, parsed = _parse_requirement(
            requirement, filename, raw_cache, canonical_cache
        )
        by_canonical.setdefault(canonical, parsed)

    canonical_requirements = tuple(sorted(by_canonical))
    parsed_requirements = tuple(by_canonical[item] for item in canonical_requirements)
    normalized = Profile(
        requires_python=str(requires_python),
        extras=extras,
        requirements=canonical_requirements,
    )
    return _ProfileData(normalized, requires_python, parsed_requirements)


def _input_list(wheels: object) -> list[object]:
    if isinstance(wheels, (str, bytes)):
        raise CheckError("compare: wheels must be a sequence of model.Wheel objects")
    try:
        items = list(wheels)  # type: ignore[arg-type]
    except TypeError as exc:
        raise CheckError("compare: wheels must be a sequence of model.Wheel objects") from exc
    if not items:
        raise CheckError("compare: no wheels supplied")
    if len(items) < 2:
        raise CheckError("compare: at least two different wheel filenames are required")
    return items


def _validate_release(items: list[object]) -> list[_ValidatedWheel]:
    validated: list[_ValidatedWheel] = []
    seen_filenames: dict[str, int] = {}
    names: set[str] = set()
    versions: set[Version] = set()

    for index, item in enumerate(items):
        context = f"wheels[{index}]"
        if not isinstance(item, Wheel):
            raise CheckError(f"compare: {context} is not a model.Wheel")
        if not isinstance(item.artifact, Artifact):
            raise CheckError(f"compare: {context} artifact is not a model.Artifact")

        filename = item.artifact.filename
        if (
            not isinstance(filename, str)
            or not filename
            or "/" in filename
            or "\\" in filename
            or not filename.endswith(".whl")
        ):
            raise CheckError(
                f"compare: {context} artifact filename must be a .whl basename"
            )
        if filename in seen_filenames:
            first = seen_filenames[filename]
            raise CheckError(
                f"compare: duplicate wheel filename {filename!r} "
                f"at wheels[{first}] and {context}"
            )
        seen_filenames[filename] = index

        if not isinstance(item.artifact.metadata_sha256, str) or not item.artifact.metadata_sha256.strip():
            raise CheckError(f"compare: {filename} has no metadata SHA256")

        canonical_name = _canonical_name_part(item.name, "project name", filename)
        if not isinstance(item.version, str) or not item.version:
            raise CheckError(f"compare: {filename} version must be a non-empty string")
        try:
            version = Version(item.version)
        except InvalidVersion as exc:
            raise CheckError(
                f"compare: {filename} has invalid version {item.version!r}: {exc}"
            ) from exc

        names.add(canonical_name)
        versions.add(version)
        validated.append(_ValidatedWheel(item, filename, canonical_name, version))

    if len(names) != 1:
        raise CheckError(
            "compare: wheels are not one release; project names differ: "
            + ", ".join(sorted(names))
        )
    if len(versions) != 1:
        rendered = sorted(str(version) for version in versions)
        raise CheckError(
            "compare: wheels are not one release; versions differ: " + ", ".join(rendered)
        )
    return validated


def _fixed_environment(
    python_full_version: str, platform: dict[str, str], extra: str
) -> dict[str, str]:
    python_version = ".".join(python_full_version.split(".")[:2])
    environment = {
        "implementation_name": "cpython",
        "implementation_version": python_full_version,
        "os_name": platform["os_name"],
        "platform_machine": platform["platform_machine"],
        "platform_python_implementation": "CPython",
        "platform_release": platform["platform_release"],
        "platform_system": platform["platform_system"],
        "platform_version": platform["platform_version"],
        "python_full_version": python_full_version,
        "python_version": python_version,
        "sys_platform": platform["sys_platform"],
    }
    environment["extra"] = extra
    return environment


def _active_requirements(
    requirements: tuple[Requirement, ...], environment: dict[str, str], label: str
) -> set[str]:
    active: set[str] = set()
    for requirement in requirements:
        try:
            applies = requirement.marker is None or requirement.marker.evaluate(environment)
        except Exception as exc:
            raise CheckError(
                f"compare: group {label} marker cannot be evaluated for "
                f"{requirement!s}: {exc}"
            ) from exc
        if applies:
            active.add(_format_requirement(requirement, include_marker=False))
    return active


def _find_witness(left: _GroupData, right: _GroupData) -> Witness | None:
    shared_extras = tuple(
        sorted(set(left.group.profile.extras) & set(right.group.profile.extras))
    )
    for python_full_version in _PYTHON_FULL_VERSIONS:
        if not (
            left.requires_python.contains(python_full_version, prereleases=True)
            and right.requires_python.contains(python_full_version, prereleases=True)
        ):
            continue
        for platform in _PLATFORM_MARKERS:
            for extra in ("", *shared_extras):
                environment = _fixed_environment(python_full_version, platform, extra)
                left_active = _active_requirements(
                    left.requirements, environment, left.group.label
                )
                right_active = _active_requirements(
                    right.requirements, environment, right.group.label
                )
                if left_active != right_active:
                    return Witness(
                        left=left.group.label,
                        right=right.group.label,
                        environment=environment,
                        left_only=tuple(sorted(left_active - right_active)),
                        right_only=tuple(sorted(right_active - left_active)),
                    )
    return None


def compare(wheels: list[Wheel]) -> Report:
    """Group one release's wheels by normalized resolver metadata.

    Profiles with different declarations are always reported as different
    groups.  For group A and each later group, one concrete witness is added
    when the active dependency declarations differ on a fixed target supported
    by both wheels.
    """
    validated = _validate_release(_input_list(wheels))

    raw_cache: dict[str, tuple[str, Requirement]] = {}
    canonical_cache: dict[str, Requirement] = {}
    profile_cache: dict[Profile, _ProfileData] = {}
    grouped: dict[Profile, list[_ValidatedWheel]] = {}

    for item in validated:
        normalized = _normalize_profile(
            item.wheel.profile, item.filename, raw_cache, canonical_cache
        )
        data = profile_cache.setdefault(normalized.profile, normalized)
        grouped.setdefault(data.profile, []).append(item)

    seeds: list[tuple[Profile, tuple[Artifact, ...]]] = []
    for profile, members in grouped.items():
        artifacts = tuple(
            sorted((item.wheel.artifact for item in members), key=lambda artifact: artifact.filename)
        )
        seeds.append((profile, artifacts))
    seeds.sort(key=lambda seed: (-len(seed[1]), seed[1][0].filename))

    group_data: list[_GroupData] = []
    groups: list[Group] = []
    for index, (profile, artifacts) in enumerate(seeds):
        group = Group(label=_label(index), artifacts=artifacts, profile=profile)
        data = profile_cache[profile]
        groups.append(group)
        group_data.append(
            _GroupData(
                group=group,
                requires_python=data.requires_python,
                requirements=data.requirements,
            )
        )

    witnesses: list[Witness] = []
    for other in group_data[1:]:
        witness = _find_witness(group_data[0], other)
        if witness is not None:
            witnesses.append(witness)

    first = min(validated, key=lambda item: item.filename)
    return Report(
        name=first.canonical_name,
        version=str(first.version),
        groups=tuple(groups),
        witnesses=tuple(witnesses),
    )
