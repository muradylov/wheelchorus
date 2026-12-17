"""Render comparison reports as stable human- or machine-readable text."""

from __future__ import annotations

import json
from dataclasses import asdict

from .model import Group, Report, Witness

MAX_ITEMS_PER_SIDE = 6

_SIMPLE_ESCAPES = {
    "\n": "\\n",
    "\r": "\\r",
    "\t": "\\t",
    "\b": "\\b",
    "\f": "\\f",
    "\v": "\\v",
}


def safe_text(value: object) -> str:
    """Return one printable line with control characters made visible."""
    result: list[str] = []
    for char in str(value):
        codepoint = ord(char)
        if char in _SIMPLE_ESCAPES:
            result.append(_SIMPLE_ESCAPES[char])
        elif codepoint < 32 or codepoint == 127:
            result.append(f"\\x{codepoint:02x}")
        elif char in {"\u2028", "\u2029"}:
            result.append(f"\\u{codepoint:04x}")
        else:
            result.append(char)
    return "".join(result)


def render_json(report: Report) -> str:
    """Render the exact public JSON contract."""
    payload = asdict(report)
    payload["schema_version"] = 1
    payload["consistent"] = report.consistent
    return json.dumps(payload, ensure_ascii=True, indent=2, sort_keys=True)


def render_text(report: Report) -> str:
    """Render a compact plain-text report without color or markup."""
    status = "consistent" if report.consistent else "inconsistent"
    wheel_count = sum(len(group.artifacts) for group in report.groups)
    profile_count = len(report.groups)
    lines = [
        f"WheelChorus: {status}",
        f"Release: {safe_text(report.name)} {safe_text(report.version)}",
        (
            f"Wheels: {wheel_count} {_plural(wheel_count, 'file')}, "
            f"{profile_count} metadata {_plural(profile_count, 'profile')}"
        ),
    ]

    if report.consistent:
        lines.append("All wheel metadata declarations agree.")
    else:
        lines.append("Wheel metadata declarations differ.")

    lines.extend(["", "Groups:"])
    if report.groups:
        for group in report.groups:
            lines.append(f"  {_plain_group_summary(group)}")
    else:
        lines.append("  (no groups)")

    if len(report.groups) > 1:
        base = report.groups[0]
        for other in report.groups[1:]:
            lines.append("")
            lines.extend(_text_comparison(report, base, other))
        lines.extend(["", "Use --format json for complete machine-readable declarations."])

    return "\n".join(lines)


def render_markdown(report: Report) -> str:
    """Render Markdown suitable for a GitHub step summary."""
    status = "consistent" if report.consistent else "inconsistent"
    wheel_count = sum(len(group.artifacts) for group in report.groups)
    profile_count = len(report.groups)
    lines = [
        "# WheelChorus report",
        "",
        f"**Result:** {status}",
        "",
        f"- Release: {_md_inline(report.name)} version {_md_inline(report.version)}",
        (
            f"- Wheels: {wheel_count} {_plural(wheel_count, 'file')} in "
            f"{profile_count} metadata {_plural(profile_count, 'profile')}"
        ),
        "",
        "## Groups",
        "",
    ]

    if report.groups:
        for group in report.groups:
            lines.append(f"- {_markdown_group_summary(group)}")
    else:
        lines.append("- No groups.")

    if len(report.groups) > 1:
        base = report.groups[0]
        lines.extend(["", "## Differences"])
        for other in report.groups[1:]:
            lines.extend(["", f"### {_md_inline(base.label)} vs {_md_inline(other.label)}", ""])
            lines.extend(_markdown_comparison(report, base, other))
        lines.extend(["", "Use `--format json` for complete machine-readable declarations."])

    return "\n".join(lines)


def render_report(report: Report, output_format: str) -> str:
    """Render one of the supported human-readable formats."""
    if output_format == "text":
        return render_text(report)
    if output_format == "markdown":
        return render_markdown(report)
    raise ValueError(f"unsupported output format: {output_format}")


def _plural(count: int, singular: str, plural: str | None = None) -> str:
    if count == 1:
        return singular
    return plural if plural is not None else singular + "s"


def _plain_group_summary(group: Group) -> str:
    count = len(group.artifacts)
    filenames = [safe_text(artifact.filename) for artifact in group.artifacts]
    label = safe_text(group.label)
    noun = _plural(count, "wheel")
    if count == 0:
        return f"{label}: 0 wheels; no files"
    if count == 1:
        detail = f"file {filenames[0]}"
    elif count <= 3:
        detail = "files " + ", ".join(filenames)
    else:
        detail = f"first file {filenames[0]} (+{count - 1} more)"
    return f"{label}: {count} {noun}; {detail}"


def _markdown_group_summary(group: Group) -> str:
    count = len(group.artifacts)
    filenames = [artifact.filename for artifact in group.artifacts]
    label = _md_inline(group.label)
    noun = _plural(count, "wheel")
    if count == 0:
        return f"{label}: 0 wheels; no files"
    if count == 1:
        detail = f"file {_md_inline(filenames[0])}"
    elif count <= 3:
        detail = "files " + ", ".join(_md_inline(filename) for filename in filenames)
    else:
        detail = f"first file {_md_inline(filenames[0])} (+{count - 1} more)"
    return f"{label}: {count} {noun}; {detail}"


def _text_comparison(report: Report, base: Group, other: Group) -> list[str]:
    lines = [f"{safe_text(base.label)} vs {safe_text(other.label)}:"]
    lines.extend(_plain_field_differences(base, other))

    witness = _witness_for(report, base.label, other.label)
    if witness is None:
        lines.append("  witness: none found on the fixed probe targets")
    else:
        environment = format_environment(witness.environment)
        lines.append(
            f"  witness {safe_text(witness.left)} -> {safe_text(witness.right)} "
            f"on {environment}:"
        )
        witness_lines = _signed_delta_lines(
            witness.left,
            witness.left_only,
            witness.right,
            witness.right_only,
        )
        if witness_lines:
            lines.extend(f"    {line}" for line in witness_lines)
        else:
            lines.append("    no active dependency delta")
    return lines


def _plain_field_differences(base: Group, other: Group) -> list[str]:
    lines: list[str] = []
    base_label = safe_text(base.label)
    other_label = safe_text(other.label)

    if base.profile.requires_python != other.profile.requires_python:
        lines.append(
            "  requires_python: "
            f"{base_label} = {safe_text(base.profile.requires_python) or '(none)'}; "
            f"{other_label} = {safe_text(other.profile.requires_python) or '(none)'}"
        )

    if base.profile.extras != other.profile.extras:
        lines.append(
            "  extras: "
            f"{base_label} = {_plain_extras(base.profile.extras)}; "
            f"{other_label} = {_plain_extras(other.profile.extras)}"
        )

    base_only, other_only = _requirement_delta(base, other)
    if base_only or other_only:
        lines.append(f"  requirements (- {base_label} only, + {other_label} only):")
        lines.extend(
            f"    {line}"
            for line in _signed_delta_lines(base.label, base_only, other.label, other_only)
        )

    if not lines:
        lines.append("  field differences: none")
    return lines


def _markdown_comparison(report: Report, base: Group, other: Group) -> list[str]:
    lines: list[str] = []
    base_label = _md_inline(base.label)
    other_label = _md_inline(other.label)
    wrote_field = False

    if base.profile.requires_python != other.profile.requires_python:
        lines.append(
            "- `requires_python`: "
            f"{base_label} = {_md_inline(base.profile.requires_python or '(none)')}; "
            f"{other_label} = {_md_inline(other.profile.requires_python or '(none)')}"
        )
        wrote_field = True

    if base.profile.extras != other.profile.extras:
        lines.append(
            "- `extras`: "
            f"{base_label} = {_md_inline(_plain_extras(base.profile.extras))}; "
            f"{other_label} = {_md_inline(_plain_extras(other.profile.extras))}"
        )
        wrote_field = True

    base_only, other_only = _requirement_delta(base, other)
    if base_only or other_only:
        wrote_field = True
        lines.extend(
            [
                f"- `requirements` differ (`-` is {base_label} only, `+` is {other_label} only):",
                "",
                "~~~~text",
            ]
        )
        lines.extend(
            _markdown_code_lines(
                _signed_delta_lines(base.label, base_only, other.label, other_only)
            )
        )
        lines.extend(["~~~~", ""])

    if not wrote_field:
        lines.extend(["- No field differences.", ""])

    witness = _witness_for(report, base.label, other.label)
    if witness is None:
        lines.append("- Witness: none found on the fixed probe targets.")
    else:
        lines.extend(
            [
                (
                    f"- Witness {_md_inline(witness.left)} -> {_md_inline(witness.right)} "
                    f"on {_md_inline(format_environment(witness.environment))}:"
                ),
                "",
                "~~~~text",
            ]
        )
        witness_lines = _signed_delta_lines(
            witness.left,
            witness.left_only,
            witness.right,
            witness.right_only,
        )
        if witness_lines:
            lines.extend(_markdown_code_lines(witness_lines))
        else:
            lines.append("no active dependency delta")
        lines.append("~~~~")

    while lines and lines[-1] == "":
        lines.pop()
    return lines


def _witness_for(report: Report, left: str, right: str) -> Witness | None:
    for witness in report.witnesses:
        if witness.left == left and witness.right == right:
            return witness
    for witness in report.witnesses:
        if {witness.left, witness.right} == {left, right}:
            return witness
    return None


def _requirement_delta(base: Group, other: Group) -> tuple[list[str], list[str]]:
    base_requirements = list(base.profile.requirements)
    other_requirements = list(other.profile.requirements)
    other_set = set(other_requirements)
    base_set = set(base_requirements)
    base_only = [item for item in base_requirements if item not in other_set]
    other_only = [item for item in other_requirements if item not in base_set]
    return base_only, other_only


def _signed_delta_lines(
    left_label: str,
    left_items: tuple[str, ...] | list[str],
    right_label: str,
    right_items: tuple[str, ...] | list[str],
) -> list[str]:
    lines: list[str] = []
    left_label = safe_text(left_label)
    right_label = safe_text(right_label)

    for item in left_items[:MAX_ITEMS_PER_SIDE]:
        lines.append(f"- {safe_text(item)} [{left_label} only]")
    hidden_left = len(left_items) - min(len(left_items), MAX_ITEMS_PER_SIDE)
    if hidden_left:
        lines.append(
            f"... {hidden_left} more {left_label}-only "
            f"{_plural(hidden_left, 'entry', 'entries')}; use --format json for details"
        )

    for item in right_items[:MAX_ITEMS_PER_SIDE]:
        lines.append(f"+ {safe_text(item)} [{right_label} only]")
    hidden_right = len(right_items) - min(len(right_items), MAX_ITEMS_PER_SIDE)
    if hidden_right:
        lines.append(
            f"... {hidden_right} more {right_label}-only "
            f"{_plural(hidden_right, 'entry', 'entries')}; use --format json for details"
        )
    return lines


def format_environment(environment: dict[str, str]) -> str:
    """Summarize the witness target dimensions that explain a resolution."""
    if not environment:
        return "target environment unavailable"

    python = (
        environment.get("python_full_version")
        or environment.get("python_version")
        or "unknown Python"
    )
    implementation = (
        environment.get("implementation_name")
        or environment.get("platform_python_implementation")
        or ""
    )
    system = environment.get("platform_system") or environment.get("os_name") or "unknown OS"
    machine = environment.get("platform_machine") or "unknown architecture"
    extra = environment.get("extra", "")

    python_part = f"{implementation} {python}" if implementation else f"Python {python}"
    target = f"{python_part}, {system} {machine}"
    if extra:
        target += f", extra {extra}"
    else:
        target += ", base"
    return safe_text(target)


def _plain_extras(extras: tuple[str, ...]) -> str:
    if not extras:
        return "(none)"
    return ", ".join(safe_text(extra) for extra in extras)


def _md_inline(value: object) -> str:
    text = safe_text(value).replace("`", "'")
    if not text:
        text = "(empty)"
    return f"`{text}`"


def _markdown_code_lines(lines: list[str]) -> list[str]:
    return [line.replace("`", "'") for line in lines]
