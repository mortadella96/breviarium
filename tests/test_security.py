import concurrent.futures
import http.client
import json
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import test_http as http_fixture
from breviarium.obsidian import atomic_write, export


class SecurityHTTPTests(unittest.TestCase):
    setUp = http_fixture.HTTPTests.setUp
    tearDown = http_fixture.HTTPTests.tearDown
    post = http_fixture.HTTPTests.post

    def test_cross_site_reads_and_same_site_other_ports_are_rejected(self):
        for headers in (
            {"Origin": "https://example.org"},
            {"Sec-Fetch-Site": "cross-site"},
            {"Sec-Fetch-Site": "same-site"},
        ):
            request = urllib.request.Request(self.base + "/api/state", headers=headers)
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(request)
            self.assertEqual(caught.exception.code, 403)
            caught.exception.close()

    def test_non_json_and_invalid_utf8_are_controlled_errors(self):
        for body, content_type in ((b"{}", "text/plain"), (b"\xff", "application/json")):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.post("/api/jobs", body, headers={"Content-Type": content_type}, raw=True)
            self.assertEqual(caught.exception.code, 400)
            caught.exception.close()
        self.assertFalse(
            self.post("/api/jobs", {"url": "https://www.tiktok.com/@a/video/123"})["duplicate"]
        )

    def test_ambiguous_body_length_and_duplicate_host_are_rejected(self):
        for headers in (
            [("Content-Length", "2"), ("Content-Length", "2")],
            [("Content-Length", "2"), ("Transfer-Encoding", "chunked")],
            [("Content-Length", "2"), ("Host", "external.example")],
        ):
            client = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
            client.putrequest("POST", "/api/jobs")
            client.putheader("X-Breviarium-Token", self.app.token)
            client.putheader("Content-Type", "application/json")
            for k, v in headers:
                client.putheader(k, v)
            client.endheaders(b"{}")
            response = client.getresponse()
            self.assertIn(response.status, (400, 403))
            response.read()
            client.close()
        self.assertEqual(self.enqueued, [])

    def test_images_cannot_escape_results_through_symlinks(self):
        private = self.app.data / "private.txt"
        private.write_text("not an image")
        results = self.app.data / "results"
        results.mkdir()
        try:
            (results / "image.jpg").symlink_to(private)
        except OSError as error:
            if getattr(error, "winerror", None) != 1314:
                raise
            self.skipTest("Windows non permette collegamenti simbolici a questo utente")
        for path in ("results/image.jpg", "results/../../private.txt"):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(self.base + "/assets/" + path)
            self.assertEqual(caught.exception.code, 404)
            caught.exception.close()

    def test_privacy_headers_do_not_allow_embedding_or_form_submission_elsewhere(self):
        with urllib.request.urlopen(self.base + "/") as response:
            self.assertEqual(response.headers["X-Frame-Options"], "DENY")
            self.assertEqual(response.headers["Cross-Origin-Resource-Policy"], "same-origin")
            self.assertIn("form-action 'self'", response.headers["Content-Security-Policy"])
            self.assertNotIn("Python", response.headers["Server"])


class SafeWriteTests(unittest.TestCase):
    def test_atomic_writes_refuse_symlinks_and_leave_no_shared_temporary_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / "original"
            original.write_text("preserve me")
            link = root / "link"
            try:
                link.symlink_to(original)
            except OSError as error:
                if getattr(error, "winerror", None) != 1314:
                    raise
                self.skipTest("Windows non permette collegamenti simbolici a questo utente")
            with self.assertRaises(ValueError):
                atomic_write(link, "replace")
            self.assertEqual(original.read_text(), "preserve me")
            target = root / "output"
            with concurrent.futures.ThreadPoolExecutor(6) as pool:
                list(pool.map(lambda i: atomic_write(target, str(i) * 1000), range(12)))
            self.assertIn(target.read_text(), [str(i) * 1000 for i in range(12)])
            self.assertEqual(list(root.glob("*.tmp")), [])
