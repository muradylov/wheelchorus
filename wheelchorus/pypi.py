"""Read one explicitly requested release using PyPI's JSON index and sidecars."""

import hashlib
import json
import re
from http.client import HTTPException
from urllib.parse import unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from packaging.utils import InvalidName, InvalidWheelFilename, canonicalize_name, parse_wheel_filename
from packaging.version import InvalidVersion, Version

from . import __version__
from .model import CheckError, Wheel
from .reader import parse_metadata

_MIB = 1024 * 1024


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise CheckError(f"PyPI returned an unexpected redirect ({code})")


def _get(url: str, limit: int, accept: str) -> bytes:
    request = Request(url, headers={"Accept": accept, "User-Agent": f"WheelChorus/{__version__}"})
    try:
        with build_opener(_NoRedirect).open(request, timeout=20) as response:
            if response.status != 200:
                raise CheckError(f"Unexpected HTTP status {response.status}")
            data = response.read(limit + 1)
    except CheckError:
        raise
    except (OSError, HTTPException, ValueError) as exc:
        raise CheckError(f"Could not read {url}: {exc}") from exc
    if len(data) > limit:
        raise CheckError(f"Response exceeds {limit} bytes: {url}")
    return data


def _sidecar(row: dict, filename: str) -> tuple[str, str]:
    hashes = row.get("core-metadata", row.get("dist-info-metadata"))
    digest = hashes.get("sha256") if isinstance(hashes, dict) else None
    if not isinstance(digest, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", digest):
        raise CheckError(f"{filename}: PyPI did not provide a metadata SHA-256")
    url = row.get("url")
    if not isinstance(url, str) or not url.startswith("https://files.pythonhosted.org/"):
        raise CheckError(f"{filename}: unexpected PyPI file URL")
    parts = urlsplit(url)
    if parts.query or parts.fragment or unquote(parts.path.rsplit("/", 1)[-1]) != filename:
        raise CheckError(f"{filename}: PyPI file URL does not match the filename")
    return url + ".metadata", digest.lower()


def _release_files(name: str, version: Version) -> dict[str, tuple[str, str]]:
    raw = _get(f"https://pypi.org/simple/{name}/", 32 * _MIB,
               "application/vnd.pypi.simple.v1+json")
    try:
        index = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise CheckError("Could not decode the PyPI JSON index") from exc
    if not isinstance(index, dict) or not isinstance(index.get("files"), list):
        raise CheckError("Missing files list in PyPI response")

    selected = {}
    for row in index["files"]:
        filename = row.get("filename") if isinstance(row, dict) else None
        if not isinstance(filename, str):
            raise CheckError("Invalid file record in PyPI response")
        if not filename.endswith(".whl"):
            continue
        # A project index can contain legacy filenames for unrelated releases.
        try:
            if Version(filename.split("-", 2)[1]) != version:
                continue
        except (InvalidVersion, IndexError):
            continue
        try:
            wheel_name, _, _, _ = parse_wheel_filename(filename)
        except InvalidWheelFilename as exc:
            raise CheckError(f"Invalid wheel filename: {filename}") from exc
        if wheel_name != name or filename in selected:
            raise CheckError(f"Unexpected or duplicate wheel in PyPI response: {filename}")
        selected[filename] = _sidecar(row, filename)

    if len(selected) < 2:
        raise CheckError(f"{name}=={version}: expected at least two wheels on PyPI")
    return selected


def fetch_release(spec: str) -> list[Wheel]:
    """Include every wheel of an exact release, even yanked files."""
    try:
        project, pin = spec.split("==")
        name = canonicalize_name(project, validate=True)
        version = Version(pin)
    except (InvalidName, ValueError) as exc:
        raise CheckError("Use an exact PyPI release, e.g. --pypi tensorflow-cpu==2.19.0") from exc

    # One sidecar per advertised digest. Still validate each filename separately.
    by_digest: dict[str, list[tuple[str, str]]] = {}
    for filename, (url, digest) in sorted(_release_files(name, version).items()):
        by_digest.setdefault(digest, []).append((filename, url))

    wheels = []
    for digest, files in by_digest.items():
        first, url = files[0]
        data = _get(url, 8 * _MIB, "application/octet-stream")
        if hashlib.sha256(data).hexdigest() != digest:
            raise CheckError(f"{first}: PyPI metadata SHA-256 mismatch")
        wheels.extend(parse_metadata(filename, data) for filename, _ in files)
    return wheels
