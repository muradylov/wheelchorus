"""Command line interface for WheelChorus."""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .model import CheckError
from .render import render_json, render_report, safe_text


def main(argv: list[str] | None = None) -> int:
    """Run the command line interface and return a process exit code."""
    parser = _make_parser()
    try:
        args = parser.parse_args(argv)
        if args.pypi is not None and args.paths:
            parser.error("provide either local paths or --pypi NAME==VERSION, not both")
        if args.pypi is None and not args.paths:
            parser.error("provide at least one local path or --pypi NAME==VERSION")
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2

    try:
        if args.pypi is not None:
            from .pypi import fetch_release

            wheels = fetch_release(args.pypi)
        else:
            from .reader import read_local

            wheels = read_local(args.paths)

        from .compare import compare

        report = compare(wheels)
    except (CheckError, OSError) as exc:
        message = safe_text(str(exc) or exc.__class__.__name__)
        print(f"wheelchorus: error: {message}", file=sys.stderr)
        return 2

    if args.format == "json":
        output = render_json(report)
    else:
        output = render_report(report, args.format)
    try:
        print(output)
    except UnicodeEncodeError:
        # A redirected Windows console may not represent every URL in a report.
        print(output.encode("ascii", "backslashreplace").decode("ascii"))
    return 0 if report.consistent else 1


def _make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="wheelchorus",
        description=(
            "Compare resolver metadata across the wheels of one Python release. "
            "Use local wheel files/directories or explicitly opt in to PyPI metadata."
        ),
    )
    parser.add_argument(
        "paths",
        nargs="*",
        metavar="PATH",
        help="wheel files or directories containing top-level .whl files",
    )
    parser.add_argument(
        "--pypi",
        metavar="NAME==VERSION",
        help="fetch metadata sidecars for one exact PyPI release",
    )
    parser.add_argument(
        "--format",
        choices=("text", "json", "markdown"),
        default="text",
        help="output format (default: text)",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser
