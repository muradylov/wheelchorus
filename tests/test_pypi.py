import hashlib
import json
import unittest
from unittest.mock import patch
from urllib.error import URLError

from wheelchorus.model import CheckError
from wheelchorus.pypi import fetch_release


METADATA = b"Metadata-Version: 2.3\nName: Demo-Lib\nVersion: 1.0\nRequires-Dist: example>=1\n\n"


def file_record(tag, data=METADATA):
    filename = f"demo_lib-1.0-cp311-cp311-{tag}.whl"
    return {
        "filename": filename,
        "url": f"https://files.pythonhosted.org/packages/{filename}",
        "core-metadata": {"sha256": hashlib.sha256(data).hexdigest()},
    }


class PyPITests(unittest.TestCase):
    def setUp(self):
        self.linux = file_record("manylinux_2_17_x86_64")
        self.windows = file_record("win_amd64")
        self.files = [self.windows, self.linux]
        # A missing mock must not turn a test into a network request.
        opener = patch("wheelchorus.pypi.build_opener")
        self.open = opener.start().return_value.open
        self.addCleanup(opener.stop)

    def responses(self, *sidecars):
        bodies = iter([json.dumps({"files": self.files}).encode(), *sidecars])
        response = self.open.return_value.__enter__.return_value
        response.status = 200
        response.read.side_effect = lambda limit: next(bodies)[:limit]

    def test_reuses_verified_bytes_and_keeps_yanked_files(self):
        self.files.extend([{"filename": "demo_lib-1.0.tar.gz"},
                           {"filename": "demo_lib-2.0-py3-none-any.whl"}])
        self.windows["dist-info-metadata"] = self.windows.pop("core-metadata")
        self.windows["yanked"] = True
        self.responses(METADATA)
        wheels = fetch_release("Demo_Lib==1.0")
        self.assertEqual({w.artifact.filename for w in wheels},
                         {self.windows["filename"], self.linux["filename"]})
        self.assertEqual([c.args[0].full_url for c in self.open.call_args_list], [
            "https://pypi.org/simple/demo-lib/", self.linux["url"] + ".metadata"
        ])

    def test_second_profile_is_not_silently_dropped(self):
        other = METADATA.replace(b">=1", b">=2")
        self.files[0] = file_record("win_amd64", other)
        self.responses(METADATA, other)
        wheels = fetch_release("demo-lib==1.0")
        self.assertEqual({w.profile.requirements for w in wheels},
                         {("example>=1",), ("example>=2",)})

    def test_invalid_pin_never_contacts_index(self):
        for spec in ("demo-lib", "demo>=1", "demo==*", "demo==1.*", "demo==1==1", "demo[x]==1"):
            with self.subTest(spec=spec), self.assertRaises(CheckError):
                fetch_release(spec)
        self.open.assert_not_called()

    def test_rejects_incomplete_or_ambiguous_index(self):
        for bad in ({"core-metadata": True}, {"url": "https://example.org/demo.whl"},
                    {"url": self.linux["url"]}, self.linux):
            self.files = [self.linux, {**self.windows, **bad}]
            self.responses()
            with self.subTest(bad=bad), self.assertRaises(CheckError):
                fetch_release("demo-lib==1.0")
        self.files = [self.linux]
        self.responses()
        with self.assertRaises(CheckError):
            fetch_release("demo-lib==1.0")

    def test_bad_digest_or_unavailable_service_cannot_pass(self):
        self.responses(b"not the advertised bytes")
        with self.assertRaisesRegex(CheckError, "SHA-256 mismatch"):
            fetch_release("demo-lib==1.0")
        self.open.side_effect = URLError("offline")
        with self.assertRaisesRegex(CheckError, "offline"):
            fetch_release("demo-lib==1.0")
