import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from packaging.requirements import Requirement

from wheelchorus.cli import main
from wheelchorus.compare import compare
from wheelchorus.reader import parse_metadata


class DirectReferenceTests(unittest.TestCase):
    def pair(self, url):
        headers = "Metadata-Version: 2.3\nName: demo\nVersion: 1.0\n"
        dependency = f"Requires-Dist: Foo @ {url} ; sys_platform == 'win32'\n"
        return [
            parse_metadata("demo-1.0-py3-none-any.whl", headers.encode()),
            parse_metadata("demo-1.0-cp310-cp310-win_amd64.whl", (headers + dependency).encode()),
        ]

    def test_url_and_marker_survive_both_normalization_steps(self):
        url = "https://example.org/build;v=1/archive.tar.gz"
        report = compare(self.pair(url))
        requirement = Requirement(report.groups[0].profile.requirements[0])
        self.assertEqual(requirement.url, url)
        self.assertIsNotNone(requirement.marker)
        witness, = report.witnesses
        self.assertEqual(witness.environment["sys_platform"], "win32")
        self.assertEqual(witness.left_only, ("foo @ " + url,))

    def test_legacy_console_can_display_a_unicode_url(self):
        stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1251", errors="strict")
        pair = self.pair("https://example.org/\u00fc.tar.gz")
        with stream, patch("wheelchorus.reader.read_local", return_value=pair), redirect_stdout(stream):
            self.assertEqual(main(["dist"]), 1)
            stream.flush()
            self.assertIn(b"example.org", stream.buffer.getvalue())
