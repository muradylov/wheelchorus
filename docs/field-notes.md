# Replaying a real dependency split

These observations are from the public PyPI index on 2026-12-17. They show
tool behavior, not adoption by or endorsement from the projects. No package
code needs to run.

## A Windows dependency in Linux metadata

```console
wheelchorus --pypi tensorflow-cpu==2.19.0
```

Expected exit: **1**. Eight wheels, two groups of four. The relevant part of
the report is:

```text
A vs B:
  requirements (- A only, + B only):
    - tensorflow-intel==2.19.0; platform_system == "Windows" [A only]
  witness A -> B on cpython 3.10.0, Windows AMD64, base:
    - tensorflow-intel==2.19.0 [A only]
```

In [uv #12588](https://github.com/astral-sh/uv/issues/12588), a user reported
that locking failed even though a platform-specific install worked.
The `-` here means "in A but not B". It does **not** mean "remove this
dependency". The Windows marker is false when installing the Linux wheel on
Linux. It becomes true when a universal locker reuses that metadata to plan
for Windows. The Windows wheel's own declarations give a different answer.
This is a comparison of input constraints, not a replay of the resolver.

Two representative filenames and their **metadata** SHA-256 digests:

```text
A  tensorflow_cpu-2.19.0-cp310-cp310-manylinux_2_17_x86_64.manylinux2014_x86_64.whl
   7ea1aef732ac634bc467be5a352182111b4781c8158d3f7d59d58ccb44e5ab6a
B  tensorflow_cpu-2.19.0-cp310-cp310-win_amd64.whl
   245c4965c1b54df163d8e7520eade8c297d64565fe36179b6de9ac6d28fe9629
```

The [index](https://pypi.org/simple/tensorflow-cpu/) advertised 2,510,321,456
bytes of wheels. The two distinct metadata documents totalled 8,154 bytes
**excluding the index and HTTP overhead**. WheelChorus fetches one sidecar
per SHA-256, verifies its bytes and checks each associated filename. It
relies on the index for the association; it does not verify wheel archives
or compare their embedded bytes with PyPI.

## A control: different documents, same dependency profile

```console
wheelchorus --pypi torch==2.9.0
```

Expected exit: **0**. All 28 wheels in this [PyPI release](https://pypi.org/project/torch/2.9.0/#files)
agreed on the fields checked, despite two distinct metadata digests.
This result does not apply to other versions, other indexes or the separate
test builds discussed in [PyTorch #207773](https://github.com/pytorch/pytorch/issues/207773).

## Local cross-checks

These checks used **pairs** of actual archives, not the full releases. From
the linked release pages, download the two named files into a fresh folder
and run `wheelchorus` on that folder. Do not install the wheels.

- [eccodes 2.50.1](https://pypi.org/project/eccodes/2.50.1/#files) (exit 1):
  `eccodes-2.50.1-py3-none-any.whl` and `eccodes-2.50.1-cp312-cp312-win_amd64.whl`.
  Only the universal wheel declares `eccodeslib; platform_system != "Windows"`.
  The difference shows up on a Linux target, not on Windows. See
  [eccodes-python #150](https://github.com/ecmwf/eccodes-python/issues/150#issuecomment-7566752209).
- [frozenlist 1.4.1](https://pypi.org/project/frozenlist/1.4.1/#files) (exit 0):
  `frozenlist-1.4.1-cp312-cp312-macosx_10_9_x86_64.whl` and
  `frozenlist-1.4.1-cp312-cp312-win_amd64.whl` have different native file
  names, but their checked dependency fields agree.

## Recheck the evidence

Use `--format json` for every filename, `metadata_sha256`, normalized
profile and the full marker environment. A difference still exits 1 in JSON
mode. If PyPI changes the set of artifacts the results can change. An
unavailable index, missing metadata digest or incomplete download is an
error (2), not a passing check. The online mode includes yanked wheels of
the requested release, ignores source distributions and never resolves a
version range.
