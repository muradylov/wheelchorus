# Contributing to WheelChorus

## Reproduce a difference

For public PyPI releases, include the exact `name==version`, command,
WheelChorus version and the two filenames. For unpublished packages, prefer
a tiny synthetic fixture based on [the demo](examples/make_demo.py). Do not
attach private wheels or unredacted private URLs.

Describe what you expected a locker to see on one target, and what the
report showed instead. A difference between groups is not by itself a bug
in WheelChorus or in the package.

## Work locally

Use a fresh virtual environment with Python 3.10 or newer from the checkout:

```console
python -m pip install -e .
python -m unittest discover -v
```

The tests run without network access. Use small in-memory wheels or mocked
index responses rather than checked-in archives or live PyPI tests. If you
change comparison behavior, include a pair that must differ and one that
must still compare equal. If you change output, preserve the documented
exit statuses and cover the JSON contract.

## Review checklist

- Does shuffling the same inputs give the same groups and examples?
- Can an incomplete comparison be mistaken for a pass?
- Does an example use the same marker environment for both declarations?
- Does the explanation distinguish a declared requirement from an actual
  installation failure?

Keep PRs focused. Explain the user-visible behavior and how you tested it.
