"""The boundary between reading artifacts, comparing declarations and reporting."""

from dataclasses import dataclass


class CheckError(ValueError):
    """The input could not be checked completely."""


@dataclass(frozen=True)
class Artifact:
    filename: str
    metadata_sha256: str


@dataclass(frozen=True)
class Profile:
    requires_python: str
    extras: tuple[str, ...]
    requirements: tuple[str, ...]


@dataclass(frozen=True)
class Wheel:
    name: str
    version: str
    artifact: Artifact
    profile: Profile


@dataclass(frozen=True)
class Group:
    label: str
    artifacts: tuple[Artifact, ...]
    profile: Profile


@dataclass(frozen=True)
class Witness:
    """The same target, given two different wheels' declarations."""

    left: str
    right: str
    environment: dict[str, str]
    left_only: tuple[str, ...]
    right_only: tuple[str, ...]


@dataclass(frozen=True)
class Report:
    name: str
    version: str
    groups: tuple[Group, ...]
    witnesses: tuple[Witness, ...]

    @property
    def consistent(self) -> bool:
        return len(self.groups) == 1
