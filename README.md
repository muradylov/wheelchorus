# WheelChorus

**Would a lockfile see the same dependencies no matter which wheel it reads?**

Check all the wheels of **one Python release** before upload. WheelChorus groups
them by dependency metadata, then applies the different declarations to the
**same** target to show what changes. No wheel is installed or imported.

### A real split: 8 wheels, 2 answers

```console
wheelchorus --pypi tensorflow-cpu==2.19.0
```

| Which wheel supplied the metadata? | Target being locked | Does it request `tensorflow-intel==2.19.0`? |
| --- | --- | --- |
| Any of the 4 Linux wheels | Windows, CPython 3.10 | Yes |
| Any of the 4 Windows wheels | Windows, CPython 3.10 | No |

Those eight files total **2.51 GB** on PyPI. You can reproduce this difference
with the index and metadata alone. The Linux builds declare a Windows-only
dependency that the Windows builds don't. A universal locker may read just
one wheel, so the choice matters even if each build passes its own tests.
See [uv issue #12588](https://github.com/astral-sh/uv/issues/12588) and
[uv's metadata consistency assumption](https://docs.astral.sh/uv/reference/internals/resolver/#metadata-consistency).

## Try it locally

From a checkout, with Python 3.10+ in a virtual environment:

```console
python -m pip install .
python examples/make_demo.py demo-broken
wheelchorus demo-broken
```

The [synthetic demo](examples/make_demo.py) **should exit 1**. Only the
Windows build declares `colorama`. To fix this example, put the same marked
requirement in every wheel instead of adding it only while building on Windows:

```toml
[project]
dependencies = [
    "packaging>=24.0",
    "colorama>=0.4.6; sys_platform == 'win32'",
]
```

```console
python examples/make_demo.py demo-fixed --fixed
wheelchorus demo-fixed
```

The second check exits **0**. The marker still keeps `colorama` off Linux
and macOS. The declarations now agree regardless of which wheel is read.

## Check your release

```console
wheelchorus dist/
wheelchorus linux/ windows/ macos/ --format json > report.json
wheelchorus dist/ --format markdown
```

Pass individual wheels or directories containing wheels directly. Collect
the complete build matrix first. A single wheel is not a comparison.
Local checks are offline. `python -m wheelchorus` also works.

| Exit | Meaning |
| --- | --- |
| `0` | All supplied wheels agree on the fields checked. |
| `1` | Two or more distinct dependency profiles. Review the differences. |
| `2` | No complete comparison, e.g. unreadable metadata, mixed releases or too few wheels. |

For a published release, `--pypi NAME==VERSION` explicitly opts into network
access. It checks PyPI's advertised SHA-256 hashes for the metadata sidecars,
not the wheel archives. No fallback to downloading or building packages.
See the [reproducible PyPI examples](docs/field-notes.md).

## Use in GitHub Actions

After collecting your wheels into `wheelhouse/`, before the upload step,
with Python 3.10+ and pip on `PATH`:

```yaml
- name: Check release metadata
  uses: muradylov/wheelchorus@main
  with:
    path: wheelhouse
```

Pin the action to a reviewed commit for releases. It installs its own pinned
`packaging` dependency in a temporary directory, checks local wheels and
writes a report to the job summary. Differences or input errors fail the
step. It does not publish anything or need a
write token. Like JSON reports, summaries may include dependency URLs; review
what your builds put in metadata before sharing reports.

## What a result means

- Compares normalized `Requires-Python`, `Provides-Extra` and `Requires-Dist`.
  Ordering, repeated declarations and the long description do not count.
  Every group is compared with the largest group, **not** a known-good wheel.
- A target example shows different **active direct requirements**, not a
  simulated installation. The target need not be compatible with both wheel
  tags: the question is what a locker sees if it reuses either declaration.
- Probes use CPython 3.10.0 through 3.14.0 on Linux x86_64, Windows AMD64
  and macOS arm64, subject to both `Requires-Python` constraints. They start
  with the base install, then try each shared extra separately.
- A finite set of environments cannot prove two markers equivalent. Different
  declarations still exit 1 even when no example is found. Some differences
  are intentional; inspect them before changing a build.
- Not a dependency solver, a check for missing platforms, a comparison of
  two versions, or a validation of package code. Source distributions and
  indexes other than PyPI are outside the online check.

[Contributing and tests](CONTRIBUTING.md) | [MIT license](LICENSE)
